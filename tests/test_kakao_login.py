"""카카오 로그인 (#182): state 확인, 취소·실패, 연결된 계정 로그인, 첫 로그인 대기, 동의 뒤 가입, 계정 연결, 탈퇴 해제."""
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api import kakao
from backend.api.auth import POLICIES, POLICY_VERSION
from backend.services import auth

ENV = {'KAKAO_REST_API_KEY': 'rest', 'KAKAO_REDIRECT_URI': 'https://web.example/api/auth/kakao/callback',
       'APP_COOKIE_SECURE': 'false', 'APP_ALLOWED_ORIGINS': 'https://web.example'}


class FakeDB:
    """쿼리 문장으로 응답을 고르는 최소 커서"""

    def __init__(self, identity_user=None, pending=None, member_kakao=None):
        self.identity_user = identity_user      # 이 카카오 회원번호에 연결된 user_id
        self.pending = pending                  # oauth_pending 행
        self.member_kakao = member_kakao        # 로그인한 회원에게 이미 연결된 카카오 회원번호
        self.sql = []
        self._last = None

    def execute(self, sql, params=()):
        self.sql.append((' '.join(sql.split()), params))
        s = sql
        if 'FROM app.user_identities i JOIN app.users u' in s:
            self._last = {'id': self.identity_user} if self.identity_user else None
        elif 'SELECT user_id FROM app.user_identities' in s:
            self._last = {'user_id': self.identity_user} if self.identity_user else None
        elif 'SELECT 1 FROM app.user_identities' in s:
            self._last = {'?column?': 1} if self.member_kakao else None
        elif 'FROM app.oauth_pending' in s and ('SELECT' in s or 'RETURNING' in s):
            assert 'FOR UPDATE' not in s, '앱 계정은 oauth_pending UPDATE 권한이 없다'
            self._last = self.pending
        elif 'FROM app.users u LEFT JOIN' in s:
            self._last = {'email': None, 'display_name': '홍길동', 'has_password': False, 'providers': ['kakao']}
        else:
            self._last = None

    def fetchone(self):
        return self._last

    def ran(self, fragment):
        return any(fragment in q for q, _ in self.sql)


def make_client(db):
    @contextmanager
    def tx():
        yield db

    app = FastAPI()
    app.include_router(kakao.router)
    patches = [patch('backend.api.kakao.transaction', tx), patch('backend.db.transaction', tx),
               patch.dict('os.environ', ENV)]
    for p in patches:
        p.start()
    return TestClient(app, base_url='https://web.example'), patches


class KakaoLoginTests(unittest.TestCase):
    def setUp(self):
        self.db = FakeDB()
        self.client, self.patches = make_client(self.db)

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def start(self, **params):
        r = self.client.get('/api/auth/kakao/start', params=params, follow_redirects=False)
        state = r.cookies.get(kakao.STATE_COOKIE).strip('"')
        return r, state

    def callback(self, state, **params):
        return self.client.get('/api/auth/kakao/callback', params={'state': state, **params}, follow_redirects=False)

    def test_safe_next(self):
        self.assertEqual(kakao.safe_next('/chat?id=1'), '/chat?id=1')
        for bad in ('https://evil.example', '//evil.example', '/\\evil', '', 'chat'):
            self.assertEqual(kakao.safe_next(bad), '/chat')

    def test_start_redirects_with_state_cookie(self):
        r, cookie = self.start(next='/graph')
        self.assertEqual(r.status_code, 302)
        self.assertIn('kauth.kakao.com/oauth/authorize', r.headers['location'])
        state = cookie.split('|')[0]
        self.assertIn(f'state={state}', r.headers['location'])
        self.assertTrue(cookie.endswith('|login|/graph'))

    def test_state_mismatch(self):
        self.start()
        r = self.callback('other', code='c')
        self.assertEqual(r.headers['location'], '/login?kakao=state')

    def test_cancelled_and_failed(self):
        _, cookie = self.start()
        state = cookie.split('|')[0]
        self.assertEqual(self.callback(state, error='access_denied').headers['location'], '/login?kakao=cancelled')
        _, cookie = self.start()
        with patch('backend.api.kakao.kakao_profile', side_effect=kakao.KakaoError('x')):
            r = self.callback(cookie.split('|')[0], code='c')
        self.assertEqual(r.headers['location'], '/login?kakao=failed')

    def test_linked_account_logs_in(self):
        self.db.identity_user = 'u-1'
        _, cookie = self.start(next='/chat?id=9')
        with patch('backend.api.kakao.kakao_profile', return_value=('123', '홍길동')):
            r = self.callback(cookie.split('|')[0], code='c')
        self.assertEqual(r.headers['location'], '/chat?id=9')
        self.assertIn(auth.COOKIE, r.cookies)
        self.assertTrue(self.db.ran('INSERT INTO app.auth_sessions'))
        self.assertFalse(self.db.ran('INSERT INTO app.oauth_pending'))

    def test_first_login_waits_for_consent(self):
        _, cookie = self.start()
        with patch('backend.api.kakao.kakao_profile', return_value=('123', '홍길동')):
            r = self.callback(cookie.split('|')[0], code='c')
        self.assertTrue(r.headers['location'].startswith('/signup/kakao?next='))
        self.assertIn(kakao.PENDING_COOKIE, r.cookies)
        self.assertNotIn(auth.COOKIE, r.cookies)
        self.assertFalse(self.db.ran('INSERT INTO app.users'))

    def test_signup_after_consent(self):
        self.db.pending = {'token_hash': 'h' * 64, 'provider_user_id': '123', 'display_name': '홍길동'}
        self.client.cookies.set(kakao.PENDING_COOKIE, 'tok', path=kakao.COOKIE_PATH)
        consents = {k: POLICY_VERSION for k in POLICIES}
        r = self.client.post('/api/auth/kakao/signup', json={'consents': consents},
                             headers={'origin': 'https://web.example'})
        self.assertEqual(r.status_code, 201, r.text)
        self.assertIsNone(r.json()['email'])
        self.assertEqual(r.json()['display_name'], '홍길동')
        self.assertTrue(self.db.ran("INSERT INTO app.user_identities(provider,provider_user_id,user_id) VALUES ('kakao'"))
        self.assertTrue(self.db.ran('DELETE FROM app.oauth_pending WHERE token_hash=%s AND expires_at > now() RETURNING'))

    def test_pending_shows_nickname(self):
        self.db.pending = {'provider_user_id': '123', 'display_name': '홍길동'}
        self.client.cookies.set(kakao.PENDING_COOKIE, 'tok', path=kakao.COOKIE_PATH)
        r = self.client.get('/api/auth/kakao/pending')
        self.assertEqual(r.json(), {'display_name': '홍길동'})

    def test_signup_without_pending_or_consent(self):
        consents = {k: POLICY_VERSION for k in POLICIES}
        r = self.client.post('/api/auth/kakao/signup', json={'consents': consents}, headers={'origin': 'https://web.example'})
        self.assertEqual(r.status_code, 404)
        r = self.client.post('/api/auth/kakao/signup', json={'consents': {}}, headers={'origin': 'https://web.example'})
        self.assertEqual(r.status_code, 422)

    def _link(self, member='u-me'):
        _, cookie = self.start(link=1)
        ident = auth.Identity(member, 's', 'h', 'a@b.c')

        @contextmanager
        def mtx(_m):
            yield self.db
        with patch('backend.api.kakao.kakao_profile', return_value=('123', None)), \
                patch('backend.services.auth.current_member', return_value=ident), \
                patch('backend.services.auth.member_transaction', mtx):
            return self.callback(cookie.split('|')[0], code='c')

    def test_link_new(self):
        r = self._link()
        self.assertEqual(r.headers['location'], '/profile?kakao=linked')
        self.assertTrue(self.db.ran('INSERT INTO app.user_identities'))

    def test_link_taken_by_other_account(self):
        self.db.identity_user = 'u-other'
        self.assertEqual(self._link().headers['location'], '/profile?kakao=taken')
        self.assertFalse(self.db.ran('INSERT INTO app.user_identities'))

    def test_unlink_without_admin_key_is_skipped(self):
        with patch.dict('os.environ', {'KAKAO_ADMIN_KEY': ''}):
            self.assertFalse(kakao.unlink('123'))

    def test_not_configured(self):
        with patch.dict('os.environ', {'KAKAO_REST_API_KEY': ''}):
            r = self.client.get('/api/auth/kakao/start', follow_redirects=False)
        self.assertEqual(r.status_code, 503)


if __name__ == '__main__':
    unittest.main()
