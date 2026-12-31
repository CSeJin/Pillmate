"""카카오 로그인 (#182). 세션·CSRF는 이메일 로그인과 같다(auth.create_session). 카카오 토큰은 저장하지 않는다.

흐름
- GET  /api/auth/kakao/start?next=/chat[&link=1] → state를 짧은 HttpOnly 쿠키에 두고 카카오 인가 화면으로
- GET  /api/auth/kakao/callback → state 확인 → code로 토큰 → 회원번호·닉네임
    · 연결된 계정: 세션 발급 → next
    · 처음: 계정을 만들지 않고 대기 행(10분) → /signup/kakao (동의 3종)
    · link=1: 로그인한 계정에 연결 → /profile?kakao=…  (같은 이메일 계정에 자동으로 붙이지 않음)
- GET  /api/auth/kakao/pending · POST /api/auth/kakao/signup  → 동의 뒤 계정 생성 + 세션
"""
import logging
import os
import secrets
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from backend.db import transaction
from backend.services import auth

router = APIRouter(prefix='/api/auth/kakao')
log = logging.getLogger(__name__)

STATE_COOKIE = 'kakao_state'
PENDING_COOKIE = 'kakao_pending'
COOKIE_PATH = '/api/auth/kakao'
AUTHORIZE_URL = 'https://kauth.kakao.com/oauth/authorize'
TOKEN_URL = 'https://kauth.kakao.com/oauth/token'
USER_URL = 'https://kapi.kakao.com/v2/user/me'
UNLINK_URL = 'https://kapi.kakao.com/v1/user/unlink'
TIMEOUT = 8.0


class KakaoError(Exception):
    pass


def settings():
    key = os.getenv('KAKAO_REST_API_KEY', '').strip()
    redirect = os.getenv('KAKAO_REDIRECT_URI', '').strip()
    if not key or not redirect:
        raise HTTPException(503, '카카오 로그인이 아직 설정되지 않았습니다.')
    return key, redirect, os.getenv('KAKAO_CLIENT_SECRET', '').strip()


def safe_next(value):
    """같은 사이트 경로만 (열린 리디렉션 방지)"""
    value = (value or '').strip()
    if not value.startswith('/') or value.startswith('//') or '\\' in value or len(value) > 300:
        return '/chat'
    return value


def _secure():
    return os.getenv('APP_COOKIE_SECURE', 'true').lower() == 'true'


def _set_short_cookie(response, name, value):
    response.set_cookie(name, value, max_age=600, httponly=True, secure=_secure(), samesite='lax', path=COOKIE_PATH)


def _clear(response, name):
    response.delete_cookie(name, path=COOKIE_PATH, httponly=True, secure=_secure(), samesite='lax')


def kakao_profile(code):
    """code → (회원번호, 닉네임). 토큰은 이 함수 밖으로 내보내지 않는다."""
    key, redirect, secret = settings()
    form = {'grant_type': 'authorization_code', 'client_id': key, 'redirect_uri': redirect, 'code': code}
    if secret:
        form['client_secret'] = secret
    try:
        with httpx.Client(timeout=TIMEOUT) as client:
            token = client.post(TOKEN_URL, data=form)
            token.raise_for_status()
            access = token.json().get('access_token')
            if not access:
                raise KakaoError('no access token')
            me = client.get(USER_URL, headers={'Authorization': f'Bearer {access}'})
            me.raise_for_status()
            data = me.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise KakaoError(type(exc).__name__) from None
    kakao_id = str(data.get('id') or '').strip()
    if not kakao_id.isdigit():
        raise KakaoError('no user id')
    profile = (data.get('kakao_account') or {}).get('profile') or {}
    nickname = (profile.get('nickname') or (data.get('properties') or {}).get('nickname') or '').strip()[:100]
    return kakao_id, nickname or None


def unlink(kakao_id):
    """탈퇴 때 카카오 연결 해제. Admin 키가 없거나 실패해도 탈퇴는 진행한다 (회원번호는 DB에서 지워짐)."""
    admin = os.getenv('KAKAO_ADMIN_KEY', '').strip()
    if not admin:
        log.warning('KAKAO_ADMIN_KEY 없음: 카카오 연결 해제를 건너뜀')
        return False
    try:
        with httpx.Client(timeout=TIMEOUT) as client:
            r = client.post(UNLINK_URL, headers={'Authorization': f'KakaoAK {admin}'},
                            data={'target_id_type': 'user_id', 'target_id': kakao_id})
            r.raise_for_status()
        return True
    except httpx.HTTPError as exc:
        log.warning('카카오 연결 해제 실패: %s', type(exc).__name__)
        return False


@router.get('/start')
def start(next: str = '/chat', link: int = 0):
    key, redirect, _ = settings()
    state = secrets.token_urlsafe(24)
    mode = 'link' if link else 'login'
    response = RedirectResponse(AUTHORIZE_URL + '?' + urlencode(
        {'response_type': 'code', 'client_id': key, 'redirect_uri': redirect, 'state': state}), status_code=302)
    _set_short_cookie(response, STATE_COOKIE, f'{state}|{mode}|{safe_next(next)}')
    return response


def _parse_state(raw):
    parts = (raw or '').split('|', 2)
    if len(parts) != 3 or parts[1] not in ('login', 'link'):
        return None, 'login', '/chat'
    return parts[0], parts[1], safe_next(parts[2])


def _back(mode, reason):
    target = '/profile' if mode == 'link' else '/login'
    response = RedirectResponse(f'{target}?kakao={reason}', status_code=302)
    _clear(response, STATE_COOKIE)
    return response


@router.get('/callback')
def callback(request: Request, code: str = '', state: str = '', error: str = ''):
    expected, mode, next_path = _parse_state(request.cookies.get(STATE_COOKIE))
    if not expected or not state or not secrets.compare_digest(expected, state):
        return _back(mode, 'state')
    if error or not code:
        return _back(mode, 'cancelled')
    try:
        kakao_id, nickname = kakao_profile(code)
    except KakaoError as exc:
        log.warning('카카오 로그인 실패: %s', exc)
        return _back(mode, 'failed')

    if mode == 'link':
        return _link(request, kakao_id)

    with transaction() as cursor:
        cursor.execute('''SELECT u.id FROM app.user_identities i JOIN app.users u ON u.id=i.user_id
            WHERE i.provider='kakao' AND i.provider_user_id=%s AND u.status='active' FOR UPDATE OF u''', (kakao_id,))
        row = cursor.fetchone()
        if row:
            token, _csrf = auth.create_session(cursor, row['id'], request.cookies.get(auth.COOKIE))
        else:
            pending = secrets.token_urlsafe(32)
            cursor.execute('DELETE FROM app.oauth_pending WHERE expires_at < now()')
            cursor.execute('''INSERT INTO app.oauth_pending(token_hash,provider,provider_user_id,display_name,expires_at)
                VALUES (%s,'kakao',%s,%s,now()+interval '10 minutes')''', (auth.digest(pending), kakao_id, nickname))
    if row:
        response = RedirectResponse(next_path, status_code=302)
        auth.set_cookie(response, token)
    else:
        response = RedirectResponse('/signup/kakao?' + urlencode({'next': next_path}), status_code=302)
        _set_short_cookie(response, PENDING_COOKIE, pending)
    _clear(response, STATE_COOKIE)
    return response


def _link(request, kakao_id):
    try:
        member = auth.current_member(request)
    except HTTPException:
        return _back('login', 'login_required')
    reason = 'linked'
    with auth.member_transaction(member) as cursor:
        cursor.execute("SELECT user_id FROM app.user_identities WHERE provider='kakao' AND provider_user_id=%s", (kakao_id,))
        owner = cursor.fetchone()
        cursor.execute("SELECT 1 FROM app.user_identities WHERE provider='kakao' AND user_id=%s", (member.user_id,))
        has_kakao = cursor.fetchone()
        if owner and str(owner['user_id']) != member.user_id:
            reason = 'taken'
        elif has_kakao and not owner:
            reason = 'exists'
        elif not owner:
            cursor.execute('''INSERT INTO app.user_identities(provider,provider_user_id,user_id)
                VALUES ('kakao',%s,%s)''', (kakao_id, member.user_id))
    return _back('link', reason)


def _pending_token(request):
    token = request.cookies.get(PENDING_COOKIE, '')
    return token if token and len(token) <= 256 else None


def _pending_row(cursor, request):
    """동의 화면 표시용 조회 (잠그지 않음: 앱 계정은 oauth_pending에 UPDATE 권한이 없다)"""
    token = _pending_token(request)
    if not token:
        return None
    cursor.execute('''SELECT provider_user_id, display_name FROM app.oauth_pending
        WHERE token_hash=%s AND expires_at > now()''', (auth.digest(token),))
    return cursor.fetchone()


def _claim_pending(cursor, request):
    """가입할 때 대기 행을 지우면서 가져온다. 같은 토큰으로 두 번 가입되지 않는다 (DELETE … RETURNING)"""
    token = _pending_token(request)
    if not token:
        return None
    cursor.execute('''DELETE FROM app.oauth_pending WHERE token_hash=%s AND expires_at > now()
        RETURNING provider_user_id, display_name''', (auth.digest(token),))
    return cursor.fetchone()


@router.get('/pending')
def pending(request: Request):
    with transaction() as cursor:
        row = _pending_row(cursor, request)
    if not row:
        raise HTTPException(404, '카카오 로그인 정보가 만료되었습니다. 다시 시작해 주세요.')
    return {'display_name': row['display_name']}


class KakaoSignup(BaseModel):
    consents: dict[str, str]


@router.post('/signup', status_code=201)
def signup(body: KakaoSignup, request: Request, response: Response):
    from uuid import uuid4
    from backend.api.auth import POLICIES, POLICY_VERSION, account_info
    auth.origin_check(request)
    auth.rate_limit(request, request.cookies.get(PENDING_COOKIE, '')[:64], 'kakao_signup')
    if body.consents != {key: POLICY_VERSION for key in POLICIES}:
        raise HTTPException(422, '현재 버전의 이용약관·개인정보·건강정보 처리 동의가 필요합니다.')
    user_id = str(uuid4())
    try:
        with transaction() as cursor:
            row = _claim_pending(cursor, request)
            if not row:
                raise HTTPException(404, '카카오 로그인 정보가 만료되었습니다. 다시 시작해 주세요.')
            cursor.execute('INSERT INTO app.users(id,display_name) VALUES (%s,%s)', (user_id, row['display_name']))
            cursor.execute('INSERT INTO app.user_profiles(user_id) VALUES (%s)', (user_id,))
            for kind, version in body.consents.items():
                cursor.execute('''INSERT INTO app.user_consents(id,user_id,consent_type,policy_version,accepted_at)
                    VALUES (%s,%s,%s,%s,now())''', (str(uuid4()), user_id, kind, version))
            cursor.execute('''INSERT INTO app.user_identities(provider,provider_user_id,user_id)
                VALUES ('kakao',%s,%s)''', (row['provider_user_id'], user_id))
            token, csrf = auth.create_session(cursor, user_id, request.cookies.get(auth.COOKIE))
            info = account_info(cursor, user_id)
    except HTTPException as exc:
        if exc.status_code == 409:      # transaction()이 중복(UniqueViolation)을 409로 바꾼다
            raise HTTPException(409, '이미 가입된 카카오 계정입니다. 카카오로 로그인해 주세요.') from None
        raise
    auth.set_cookie(response, token)
    _clear(response, PENDING_COOKIE)
    return {'id': user_id, **info, 'csrf_token': csrf}
