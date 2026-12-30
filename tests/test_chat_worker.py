import multiprocessing
from fastapi import HTTPException
import pytest
from agents.core.models import ConversationSession
from agents.core.persistence import session_to_dict
from backend.services.chat_worker import run_turn, shutdown


@pytest.fixture(autouse=True)
def fresh_pool():
    """엔진 프로세스는 띄울 때의 환경변수를 쓴다: 테스트마다 새로 띄우고 끝나면 정리"""
    shutdown()
    yield
    shutdown()


def test_real_spawned_worker_and_hard_deadline(monkeypatch):
    for key in ['USE_LLM', 'USE_DE_GRAPH', 'USE_DE_VECTOR', 'SHOW_REASONING', 'WARMUP_ON_START']:
        monkeypatch.setenv(key, 'false')
    before = {p.pid for p in multiprocessing.active_children()}
    state = session_to_dict(ConversationSession())
    result = run_turn(state, '안녕하세요', timeout=30)
    assert result['content'] and result['state']['turns']
    shutdown()
    assert {p.pid for p in multiprocessing.active_children()} == before
    with pytest.raises(HTTPException) as error:
        run_turn(state, '안녕하세요', timeout=0)
    assert error.value.status_code == 504
    assert {p.pid for p in multiprocessing.active_children()} == before


def test_recommendation_survives_a_new_worker(monkeypatch):
    import json
    from agents.core.models import ConversationPhase, UserInput
    for key in ['USE_LLM', 'USE_DE_GRAPH', 'USE_DE_VECTOR', 'SHOW_REASONING', 'WARMUP_ON_START']:
        monkeypatch.setenv(key, 'false')
    session = ConversationSession(phase=ConversationPhase.COLLECTING,
        user_input=UserInput(symptoms=['두통'], age=35),
        confirmed_slots={'symptoms', 'current_meds', 'allergies', 'conditions'})
    result = run_turn(session_to_dict(session), '약 추천해주세요', timeout=30)
    assert result['state']['_pipeline_result'] is not None
    assert result['state']['has_recommendation']
    from backend.repositories.chats import display_metadata, validate_output
    display = display_metadata(result['metadata'])
    validate_output(result['content'], display)
    assert len(json.dumps(display, ensure_ascii=False, separators=(',', ':'))) <= 16000
    followup = run_turn(result['state'], '왜 이 약인가요?', timeout=30)
    assert followup['state']['_pipeline_result'] is not None
    assert '아직 추천 결과가 없습니다' not in followup['content']
    reset = run_turn(followup['state'], 'reset', timeout=30)
    assert reset['state']['_pipeline_result'] is None
    assert len(reset['state']['turns']) == 1


def test_worker_is_reused_and_replaced_after_timeout(monkeypatch):
    """예열한 엔진 프로세스를 다음 턴에 다시 쓰고, 시간 초과난 프로세스는 버린다 (#168)"""
    from backend.services import chat_worker as W
    for key in ['USE_LLM', 'USE_DE_GRAPH', 'USE_DE_VECTOR', 'SHOW_REASONING', 'WARMUP_ON_START']:
        monkeypatch.setenv(key, 'false')
    state = session_to_dict(ConversationSession())
    run_turn(state, '안녕하세요', timeout=60)
    [worker] = W._idle
    pid = worker.process.pid
    run_turn(state, '안녕하세요', timeout=60)
    assert [w.process.pid for w in W._idle] == [pid]
    with pytest.raises(HTTPException) as error:
        run_turn(state, '안녕하세요', timeout=0)
    assert error.value.status_code == 504
    assert W._idle == []
    assert pid not in {p.pid for p in multiprocessing.active_children()}
    run_turn(state, '안녕하세요', timeout=60)        # 다음 턴은 새 프로세스로
    assert len(W._idle) == 1 and W._idle[0].process.pid != pid
