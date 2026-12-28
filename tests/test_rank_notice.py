"""#109에서 발견한 추천 순위·안내 문장 4건 (#120). DB 미접속."""
import os
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import agents.safety.contraindication as C
from agents.core.config import load_config
from agents.safety.contraindication import check_drug_contraindication
from agents.conversation.conversation_agent import ConversationalAgent
from agents.conversation.conversation_formatter import SLOT_QUESTIONS, SLOT_RETRY_QUESTIONS, caution_notice
from agents.pipeline.efficacy_filter import allowed_atc
from agents.integrations.types import AssessOutcome, DataBackend
from agents.core.loader import load_symptoms
from agents.core.models import Drug, RetrievalResult, UserInput
from agents.pipeline.recommendation_agent import decide_recommendations
from agents.pipeline.reranker import RerankedResult
from agents.conversation.slot_extractor import canonical_symptom

SYMPTOMS = load_symptoms(load_config().data_dir / "symptoms.json")
NAMES = [s.name for s in SYMPTOMS]
OFF = {"USE_LLM": "false", "OPENAI_API_KEY": "", "USE_LLM_ORCHESTRATOR": "false",
       "USE_DE_VECTOR": "false", "USE_DE_GRAPH": "false", "SERVICE_VECTOR_SEARCH": "false"}


def drug(seq, name, ingredients):
    return Drug(drug_id=seq, name_ko=name, name_en=None, ingredient=list(ingredients), indications="두통",
                dosage="1회 1정", warnings="", category=None, updated_date=None,
                combination_contraindication=[], parent_text="")


IBU = drug("2", "이부프로펜정", ["이부프로펜"])


def ranked(name, score, *, herbal=False, overlap=()):
    r = RetrievalResult(drug=drug(name, name, ["x"]), score=score)
    r.deprioritized = herbal
    return RerankedResult(retrieval=r, final_score=score, discussed_overlap=list(overlap))


# ① 추천 결정이 재정렬 순서를 지킨다
def test_herbal_stays_behind_in_decision():
    herbal = ranked("갈근탕", 9.0, herbal=True)
    single = ranked("이부프로펜정", 3.0)
    names = [r.retrieval.drug.name_ko for r in decide_recommendations([herbal, single]).recommended]
    assert names == ["이부프로펜정", "갈근탕"]


def test_overlap_goes_behind_herbal():
    herbal = ranked("갈근탕", 9.0, herbal=True)
    overlap = ranked("펜잘큐정", 8.0, overlap=[("게보린", ["카페인"])])
    single = ranked("이부프로펜정", 3.0)
    names = [r.retrieval.drug.name_ko for r in decide_recommendations([overlap, herbal, single]).recommended]
    assert names == ["이부프로펜정", "갈근탕", "펜잘큐정"]


# ② 안내 문장을 원인별로
def _check(monkeypatch, findings, ui):
    out = AssessOutcome(ok=True, attempted_neo4j=True, backend=DataBackend.NEO4J,
                        payload={"verdict": "CAUTION", "findings": findings})
    monkeypatch.setattr(C, "run_neo4j_assess", lambda *a, **k: out)
    return check_drug_contraindication(ui, IBU, [IBU], graph_client=SimpleNamespace(backend=DataBackend.NEO4J))


def test_caution_with_current_drug_names_the_drug(monkeypatch):
    ui = UserInput(symptoms=["두통"], current_drug_names=["테스트정"])
    check = _check(monkeypatch, [{"type": "interaction", "level": "caution"}], ui)
    assert check.caution_causes == ["current_drug"] and check.risk_level == "medium"
    lines = caution_notice(SimpleNamespace(caution_causes=check.caution_causes), ui)
    assert lines == ["**안내** 드시는 약(테스트정)과(와) 함께 드실 때 주의가 필요해요(병용 주의). 복용 전 약사에게 확인해 주세요."]
    assert "음주" not in lines[0]


def test_caution_from_restriction_is_condition(monkeypatch):
    ui = UserInput(symptoms=["두통"], age=70)
    check = _check(monkeypatch, [{"type": "restriction", "level": "caution"}], ui)
    assert check.caution_causes == ["condition"]
    assert "기저질환" in caution_notice(SimpleNamespace(caution_causes=["condition"]), ui)[0]


def test_caution_notice_discussed_and_fallback():
    ui = UserInput(symptoms=["두통"], current_drug_names=["타이레놀", "판콜"], discussed_drug_names=["판콜"])
    line = caution_notice(SimpleNamespace(caution_causes=["current_drug"]), ui)[0]
    assert "드시는 약(타이레놀)·물어보신 약(판콜)" in line
    assert caution_notice(SimpleNamespace(caution_causes=[]), ui) == [
        "**안내** 주의가 필요한 성분이 있어 복용 전 약사 상담을 권해드려요."]


# ③ 슬롯 답을 못 알아들으면 한 번 더 묻는다
def _result(names):
    recs = [SimpleNamespace(retrieval=SimpleNamespace(drug=SimpleNamespace(name_ko=n))) for n in names]
    return SimpleNamespace(is_emergency=False, decision=SimpleNamespace(recommended=recs), trace_steps=[],
                           data_provenance=None, reasoning_trace=None)


@pytest.fixture
def chat():
    calls: list = []
    with patch.dict(os.environ, OFF), \
            patch("agents.conversation.conversation_agent.run_enhanced_pipeline_core",
                  side_effect=lambda ui, *a, **k: calls.append(1) or _result(["타이레놀정"])), \
            patch("agents.conversation.conversation_agent.format_recommendation_message",
                  side_effect=lambda r, topic_ack="": "추천: 타이레놀정"), \
            patch("agents.conversation.conversation_agent.provenance_to_dict", return_value={}):
        yield ConversationalAgent([], SYMPTOMS, config=load_config()), calls


def test_unclear_allergy_answer_is_asked_again(chat):
    agent, calls = chat
    s = agent.create_session()
    agent.process_message(s, "머리가 아파요")
    assert agent.process_message(s, "없어요").message.endswith(SLOT_QUESTIONS["allergies"])
    assert agent.process_message(s, "zzqq").message == SLOT_RETRY_QUESTIONS["allergies"]
    assert calls == []
    assert agent.process_message(s, "없음").message.startswith("추천: 타이레놀정")
    assert s.user_input.allergies == ["없음"]


def test_unclear_meds_answer_is_asked_again_once(chat):
    agent, calls = chat
    s = agent.create_session()
    agent.process_message(s, "머리가 아파요")
    assert agent.process_message(s, "qwer").message == SLOT_RETRY_QUESTIONS["current_meds"]
    assert agent.process_message(s, "asdf").message.endswith("\"넘어가기\"라고 말씀해 주세요.")   # 두 번째부터 넘어가는 방법 (#122)


# ④ LLM이 풀어 쓴 증상어를 증상 DB 이름으로
@pytest.mark.parametrize("term,expected", [
    ("발목 삔 증상", "염좌"), ("삔 발목", "염좌"), ("손목 시큰거림", "관절통: 단일 관절"), ("두통", "두통"),
    ("코가 막힘", "코가 막힘"), ("잠이 잘 안 와요", "잠이 잘 안 와요"),   # 묶음에 걸리는 말은 검색어로 그대로 둔다
])
def test_llm_symptom_terms_map_to_db_names(term, expected):
    assert canonical_symptom(term, NAMES) == expected


def test_sprain_term_keeps_efficacy_filter_on():
    assert allowed_atc([canonical_symptom("발목 삔 증상", NAMES)])
    assert canonical_symptom("머리 삔", NAMES) == "머리 삔"      # 머리핀은 증상이 아니다


# #122 넘어가겠다고 할 때까지 다시 묻고, 넘어가면 확인 못 했다는 안내
def test_unclear_allergy_is_asked_until_skipped(chat):
    from agents.conversation.conversation_formatter import SKIP_HINT
    agent, calls = chat
    s = agent.create_session()
    agent.process_message(s, "머리가 아파요")
    agent.process_message(s, "없어요")
    assert agent.process_message(s, "zzqq").message == SLOT_RETRY_QUESTIONS["allergies"]
    for t in ("qwer", "asdf", "zxcv", "ㅁㄴㅇㄹ"):          # 질문 횟수 한도로 추천에 넘어가지 않는다
        assert agent.process_message(s, t).message == f"{SLOT_RETRY_QUESTIONS['allergies']} {SKIP_HINT}"
    assert calls == []
    msg = agent.process_message(s, "그냥 넘어가").message
    assert calls and msg.startswith("※ 알레르기를 확인하지 못한 채")
    assert s.user_input.allergies == []


@pytest.mark.parametrize("skip", [
    "넘어가기", "그냥 넘어가", "건너뛰기", "모르겠어요", "잘 모르겠어요", "sjadjrkrl", "skip",
    "몰라", "모른다고", "알아서 뭐하게", "알려주기 싫은데", "모르는데", "몰라요", "모르겠습니다", "안알려줄거임",
    "안알려줘", "안알려줌", "기억안남", "기억 안나는데", "기억이 안나요",
])
def test_skip_words(skip):
    from agents.conversation.slot_extractor import is_skip_answer
    assert is_skip_answer(skip)


@pytest.mark.parametrize("text", ["없음", "타이레놀", "아스피린 알레르기", "qwer", "djqtdma", "모르핀",
                                  "타이레놀 먹었는지 기억이 잘 모르겠어요"])
def test_not_skip_words(text):
    from agents.conversation.slot_extractor import is_skip_answer
    assert not is_skip_answer(text)


def test_dont_know_is_skip_not_none(chat):
    agent, calls = chat
    s = agent.create_session()
    agent.process_message(s, "머리가 아파요")
    agent.process_message(s, "없어요")
    msg = agent.process_message(s, "모르겠어요").message
    assert calls and msg.startswith("※ 알레르기를 확인하지 못한 채") and s.user_input.allergies == []


def test_skipped_meds_then_allergy_question(chat):
    from agents.conversation.conversation_formatter import SKIP_ACK
    agent, calls = chat
    s = agent.create_session()
    agent.process_message(s, "머리가 아파요")
    assert agent.process_message(s, "넘어가기").message == f"{SKIP_ACK}\n\n{SLOT_QUESTIONS['allergies']}"
    msg = agent.process_message(s, "없음").message
    assert calls and msg.startswith("※ 드시는 약을 확인하지 못한 채")


def test_both_skipped(chat):
    agent, calls = chat
    s = agent.create_session()
    agent.process_message(s, "머리가 아파요")
    agent.process_message(s, "넘어가기")
    assert agent.process_message(s, "넘어가기").message.startswith("※ 드시는 약과 알레르기를 확인하지 못한 채")


def test_unverified_notice_dropped_after_slot_answered(chat):
    agent, calls = chat
    s = agent.create_session()
    agent.process_message(s, "머리가 아파요")
    agent.process_message(s, "없어요")
    agent.process_message(s, "넘어가기")
    s.user_input.allergies = ["아스피린"]          # 뒤에 알레르기를 말해 준 경우
    assert agent._unverified_slots(s) == []


def test_answered_slots_have_no_unverified_notice(chat):
    agent, calls = chat
    s = agent.create_session()
    agent.process_message(s, "머리가 아파요")
    agent.process_message(s, "없어요")
    assert agent.process_message(s, "없음").message.startswith("추천: 타이레놀정")


def test_unverified_notice_text():
    from agents.conversation.conversation_formatter import unverified_notice
    assert unverified_notice([]) == ""
    assert unverified_notice(["allergies", "current_meds"]).startswith("※ 드시는 약과 알레르기를 확인하지 못한")
    assert "드시는 약이 있으면" in unverified_notice(["current_meds"])


# #122 영문 자판 "없음"과 llm 모드의 못 알아들은 답
@pytest.mark.parametrize("typed, hangul", [
    ("djqtdma", "없음"), ("djqtdjdy", "없어요"), ("djqtdj", "없어"), ("dksldy", "아니요"),
    ("dlqnvmfhvps", "이부프로펜"), ("rhkswjf", "관절"), ("qwer", "ㅂㅈㄷㄱ"),
])
def test_to_hangul(typed, hangul):
    from agents.conversation.hangul_keyboard import to_hangul
    assert to_hangul(typed) == hangul


@pytest.mark.parametrize("text, negative", [
    ("djqtdma", True), ("djqtdjdy", True), ("djqtdj", True), ("qwer", False), ("asdf", False),
])
def test_latin_typed_negative(text, negative):
    from agents.conversation.slot_extractor import _is_negative
    assert _is_negative(text) is negative


def test_latin_typed_none_answers_allergy_slot(chat):
    agent, calls = chat
    s = agent.create_session()
    agent.process_message(s, "머리가 아파요")
    agent.process_message(s, "djqtdjdy")                     # 없어요
    assert agent.process_message(s, "djqtdma").message.startswith("추천: 타이레놀정")   # 없음
    assert calls and not s.service_state.get("unverified_slots")


def _at_allergy_question(agent):
    """rules 흐름으로 알레르기 질문까지 간 세션."""
    s = agent.create_session()
    agent.process_message(s, "머리가 아파요")
    agent.process_message(s, "없어요")
    assert s.pending_slot == "allergies"
    return s


@pytest.fixture
def llm_chat(chat):
    from agents.llm.llm_orchestrator import TurnPlan
    agent, calls = chat
    s = _at_allergy_question(agent)
    plans: list = []

    def orchestrate(text, session, **kw):
        plans.append(text)
        return TurnPlan(allergies=["없음"], slots_answered=["allergies"], run_recommendation=True)   # 엉뚱한 답에 '없음'을 채움
    with patch("agents.conversation.conversation_agent._use_llm_orchestrator", return_value=True), \
            patch("agents.conversation.conversation_agent.orchestrate_turn_llm", side_effect=orchestrate), \
            patch("agents.conversation.conversation_agent.is_llm_enabled", return_value=False):
        yield agent, calls, plans, s


def test_llm_mode_latin_garbage_is_asked_again_without_llm(llm_chat):
    agent, calls, plans, s = llm_chat
    assert agent.process_message(s, "qwer").message == SLOT_RETRY_QUESTIONS["allergies"]
    assert plans == [] and calls == []
    assert agent.process_message(s, "넘어가기").message.startswith("※ 알레르기를 확인하지 못한 채")
    assert plans == [] and calls


def test_llm_mode_hangul_garbage_with_filled_none_is_asked_again(llm_chat):
    agent, calls, plans, s = llm_chat
    assert agent.process_message(s, "ㅁㄴㅇㄹ").message == SLOT_RETRY_QUESTIONS["allergies"]
    assert plans == ["ㅁㄴㅇㄹ"] and calls == []     # LLM이 '없음'을 채워도 받지 않는다


def test_llm_mode_real_allergy_answer_goes_to_llm(llm_chat):
    from agents.llm.llm_orchestrator import TurnPlan
    agent, calls, plans, s = llm_chat
    with patch("agents.conversation.conversation_agent.orchestrate_turn_llm",
               side_effect=lambda text, session, **kw: plans.append(text) or TurnPlan(
                   allergies=["복숭아"], slots_answered=["allergies"], run_recommendation=True)):
        msg = agent.process_message(s, "복숭아 먹으면 두드러기 나요").message
    assert plans and calls and not msg.startswith("※")


# #129 llm 모드: 기다리는 항목은 템플릿 질문, 추천 뒤 새 정보 없는 말은 재추천 없음
@pytest.fixture
def llm_plan(chat):
    from agents.llm.llm_orchestrator import TurnPlan
    agent, calls = chat
    box = {"plan": TurnPlan()}
    with patch("agents.conversation.conversation_agent._use_llm_orchestrator", return_value=True), \
            patch("agents.conversation.conversation_agent.orchestrate_turn_llm", side_effect=lambda text, session, **kw: box["plan"]), \
            patch("agents.conversation.conversation_agent.is_llm_enabled", return_value=False):
        yield agent, calls, box, TurnPlan


def test_llm_first_question_is_slot_template(llm_plan):
    agent, calls, box, TurnPlan = llm_plan
    box["plan"] = TurnPlan(symptoms=["두통"], slots_answered=["symptoms"],
                           reply="머리가 아프시군요. 나이와 성별을 알려주실 수 있을까요?")
    s = agent.create_session()
    msg = agent.process_message(s, "머리가 아파요").message
    assert msg.endswith(SLOT_QUESTIONS["current_meds"]) and "나이" not in msg
    assert s.pending_slot == "current_meds"


def _recommended_llm_session(agent, calls):
    s = agent.create_session()
    for t in ("머리가 아파요", "없어요", "없음"):
        agent.process_message(s, t)
    assert calls == [1]
    return s


def test_llm_no_rerun_without_new_facts(llm_plan):
    from agents.conversation.conversation_formatter import FOLLOW_UP_IDLE_MESSAGE
    agent, calls, box, TurnPlan = llm_plan
    with patch("agents.conversation.conversation_agent._use_llm_orchestrator", return_value=False):
        s = _recommended_llm_session(agent, calls)
    box["plan"] = TurnPlan(symptoms=["두통"], run_recommendation=True)   # 앞 증상을 다시 채워 재추천하려 함
    assert agent.process_message(s, "qwer").message == FOLLOW_UP_IDLE_MESSAGE
    assert calls == [1]


def test_llm_reruns_with_new_symptom(llm_plan):
    agent, calls, box, TurnPlan = llm_plan
    with patch("agents.conversation.conversation_agent._use_llm_orchestrator", return_value=False):
        s = _recommended_llm_session(agent, calls)
    box["plan"] = TurnPlan(symptoms=["두통", "기침"], run_recommendation=True)
    agent.process_message(s, "기침도 나요")
    assert calls == [1, 1]


def test_llm_reruns_when_asked_again(llm_plan):
    agent, calls, box, TurnPlan = llm_plan
    with patch("agents.conversation.conversation_agent._use_llm_orchestrator", return_value=False):
        s = _recommended_llm_session(agent, calls)
    box["plan"] = TurnPlan(run_recommendation=True)
    agent.process_message(s, "다시 추천해 주세요")
    assert calls == [1, 1]


def test_llm_latin_after_recommendation_is_idle_without_llm(llm_plan):
    from agents.conversation.conversation_formatter import FOLLOW_UP_IDLE_MESSAGE
    agent, calls, box, TurnPlan = llm_plan
    with patch("agents.conversation.conversation_agent._use_llm_orchestrator", return_value=False):
        s = _recommended_llm_session(agent, calls)
    box["plan"] = TurnPlan(reply="죄송하지만, 'qwer'라는 발화는 이해할 수 없습니다.")
    assert agent.process_message(s, "qwer").message == FOLLOW_UP_IDLE_MESSAGE
    assert calls == [1]
