"""상담 부하 테스트 (#196). 약 확인·추천·응급을 섞어 동시 사용자 1·2·4명에서 턴 시간과 실패율을 잰다.

실행 (사용자 PC, requirements 밖: pip install locust):
  export LOAD_EMAIL=<테스트 계정> LOAD_PASSWORD=<비밀번호>
  export LOAD_ORIGIN=https://pillmate-rho.vercel.app        # 백엔드 APP_ALLOWED_ORIGINS에 있는 주소
  locust -f evaluation/load/locustfile.py --host https://pillmate-rho.vercel.app \
         --headless -u 2 -r 2 -t 5m --csv evaluation/load/results/<날짜>-u2 --only-summary
- 한 사용자 = 한 시나리오씩: 새 상담 → 턴 → 상담 삭제. 턴 사이 1~3초
- 요청 이름: turn:check(약 확인)·turn:recommend(추천까지의 턴)·turn:emergency. 503 '사용 중'은 실패로 세고 이름을 turn:<종류>:busy로 따로 모은다
  (같은 이름이면 수십 ms 만에 오는 503이 중앙값·p95를 끌어내린다)
- 테스트 계정 건강설정에서 복용약·알레르기·기저질환을 '없음'으로 저장해 두면 추천이 한 턴에 끝난다
- LLM 호출이 턴마다 있어 OpenAI 비용이 든다. 5분 × 동시 4명 ≈ 턴 수십~백여 개
"""
import os
import random
import uuid

from locust import HttpUser, between, events, task

EMAIL = os.environ.get("LOAD_EMAIL", "")
PASSWORD = os.environ.get("LOAD_PASSWORD", "")
ORIGIN = os.environ.get("LOAD_ORIGIN", "")
TURN_TIMEOUT = 150

CHECKS = ["타이레놀이랑 게보린 같이 먹어도 돼?", "이부프로펜이랑 와파린 같이 먹어도 되나요?", "판콜에이 먹어도 돼?"]
RECOMMENDS = ["35살인데 머리가 아파요", "30살이고 콧물이 나고 목이 아파요", "40살인데 소화가 안 되고 속이 더부룩해요"]
FOLLOW = "없어요"
EMERGENCIES = ["가슴이 쥐어짜듯 아프고 숨이 차요", "갑자기 한쪽 팔다리에 힘이 빠지고 말이 어눌해요"]


@events.init_command_line_parser.add_listener
def _check_env(parser):
    if not EMAIL or not PASSWORD or not ORIGIN:
        raise SystemExit("LOAD_EMAIL·LOAD_PASSWORD·LOAD_ORIGIN 환경변수가 필요합니다")


class Patient(HttpUser):
    wait_time = between(1, 3)

    def on_start(self):
        self.headers = {"Origin": ORIGIN, "Content-Type": "application/json"}
        with self.client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD},
                              headers=self.headers, name="login", catch_response=True) as r:
            if r.status_code != 200:
                r.failure(f"login {r.status_code}: {r.text[:200]}")
                self.environment.runner.quit()
                return
            # Secure 쿠키는 http 주소에서 requests가 보내지 않으므로 직접 붙인다
            token = r.cookies.get("member_session")
            self.headers.update({"X-CSRF-Token": r.json()["csrf_token"], "Cookie": f"member_session={token}"})

    def _chat(self):
        r = self.client.post("/api/chats", json={"title": "부하 테스트"}, headers=self.headers, name="chat:create")
        return r.json()["id"] if r.status_code == 201 else None

    def _turn(self, chat_id, content, kind):
        body = {"chat_id": chat_id, "content": content, "client_request_id": str(uuid.uuid4()), "confirm_profile": True}
        with self.client.post("/api/diagnosis", json=body, headers=self.headers, timeout=TURN_TIMEOUT,
                              name=f"turn:{kind}", catch_response=True) as r:
            if r.status_code == 503:
                r.request_meta["name"] = f"turn:{kind}:busy"   # 바로 돌아오는 503이 턴 시간 분포를 끌어내리지 않게
                r.failure("busy")
                return None
            if r.status_code != 200:
                r.failure(f"{r.status_code}: {r.text[:200]}")
                return None
            return (r.json().get("data_sources") or {})

    def _delete(self, chat_id):
        self.client.delete(f"/api/diagnosis/{chat_id}", headers=self.headers, name="chat:delete")

    def _scenario(self, kind, first, follow=()):
        chat_id = self._chat()
        if not chat_id:
            return
        try:
            sources = self._turn(chat_id, first, kind)
            for text in follow:
                if sources is None or sources.get("recommendation") or sources.get("emergency"):
                    break
                sources = self._turn(chat_id, text, kind)
        finally:
            self._delete(chat_id)

    @task(4)
    def drug_check(self):
        self._scenario("check", random.choice(CHECKS))

    @task(4)
    def recommend(self):
        self._scenario("recommend", random.choice(RECOMMENDS), [FOLLOW] * 3)

    @task(2)
    def emergency(self):
        self._scenario("emergency", random.choice(EMERGENCIES))
