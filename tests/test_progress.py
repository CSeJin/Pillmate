"""답변 진행 이벤트 (#168): 엔진 프로세스 → run_turn on_progress → 저장소 → GET /api/diagnosis/progress."""
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from agents.core import progress as P
from agents.core.reasoning_trace import ReasoningTraceCollector
from backend.services import progress as store


def test_no_sink_is_noop():
    P.stage("retrieval")          # 오류 없이 지나간다
    ReasoningTraceCollector().add_step(step_id="x", agent="X", status="success", summary="s")


def test_sink_gets_stage_and_step():
    got = []
    with P.use_sink(got.append):
        P.stage("interaction")
        ReasoningTraceCollector().add_step(step_id="safety_agent", agent="Safety", status="warning",
                                           summary="요약" * 200, duration_ms=12)
    P.stage("retrieval")          # sink 밖
    assert got[0] == {"type": "stage", "stage": "interaction", "label": P.STAGE_LABELS["interaction"]}
    assert got[1]["type"] == "step" and got[1]["step_id"] == "safety_agent" and got[1]["duration_ms"] == 12
    assert len(got[1]["summary"]) == 200 and len(got) == 2


def test_sink_error_does_not_raise():
    def bad(_):
        raise RuntimeError("x")
    with P.use_sink(bad):
        P.stage("start")


def test_store_and_endpoint():
    from backend.api import diagnosis
    from backend.services.auth import current_member

    class M:
        user_id = "u1"
    rid = str(uuid4())
    store.start(("u1", rid))
    store.add(("u1", rid), {"type": "stage", "stage": "start", "label": "질문을 이해하는 중"})
    store.add(("u1", rid), {"type": "step", "step_id": "query_agent"})
    app = FastAPI()
    app.include_router(diagnosis.router)
    app.dependency_overrides[current_member] = lambda: M()
    client = TestClient(app)
    body = client.get(f"/api/diagnosis/progress/{rid}").json()
    assert body["known"] and not body["done"] and [e["seq"] for e in body["events"]] == [1, 2]
    assert [e["seq"] for e in client.get(f"/api/diagnosis/progress/{rid}?after=1").json()["events"]] == [2]
    store.finish(("u1", rid))
    assert client.get(f"/api/diagnosis/progress/{rid}").json()["done"] is True
    other = client.get(f"/api/diagnosis/progress/{uuid4()}").json()
    assert other == {"known": False, "done": False, "events": []}


def test_worker_streams_progress(monkeypatch):
    from agents.core.models import ConversationSession
    from agents.core.persistence import session_to_dict
    from backend.services.chat_worker import run_turn, shutdown
    for key in ['USE_LLM', 'USE_DE_GRAPH', 'USE_DE_VECTOR', 'SHOW_REASONING', 'WARMUP_ON_START']:
        monkeypatch.setenv(key, 'false')
    shutdown()
    events = []
    result = run_turn(session_to_dict(ConversationSession()), '안녕하세요', timeout=60, on_progress=events.append)
    assert result['content'] and 'progress' not in result
    assert events and events[0]["stage"] == "start"
    shutdown()


def test_unhandled_error_is_json():
    from backend.main import unhandled_error
    app = FastAPI()
    app.add_exception_handler(Exception, unhandled_error)

    @app.get("/boom")
    def boom():
        raise RuntimeError("boom")
    res = TestClient(app, raise_server_exceptions=False).get("/boom")
    assert res.status_code == 500 and res.json()["detail"]["code"] == "server_error"
