"""#109에서 발견한 추천 순위·안내 문장 4건 (#120). DB 미접속."""
import os
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import agents.contraindication as C
from agents.config import load_config
from agents.contraindication import check_drug_contraindication
from agents.conversation_agent import ConversationalAgent
from agents.conversation_formatter import SLOT_QUESTIONS, SLOT_RETRY_QUESTIONS, caution_notice
from agents.efficacy_filter import allowed_atc
from agents.integrations.types import AssessOutcome, DataBackend
from agents.loader import load_symptoms
from agents.models import Drug, RetrievalResult, UserInput
from agents.recommendation_agent import decide_recommendations
from agents.reranker import RerankedResult
from agents.slot_extractor import canonical_symptom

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
            patch("agents.conversation_agent.run_enhanced_pipeline_core",
                  side_effect=lambda ui, *a, **k: calls.append(1) or _result(["타이레놀정"])), \
            patch("agents.conversation_agent.format_recommendation_message",
                  side_effect=lambda r, topic_ack="": "추천: 타이레놀정"), \
            patch("agents.conversation_agent.provenance_to_dict", return_value={}):
        yield ConversationalAgent([], SYMPTOMS, config=load_config()), calls


def test_unclear_allergy_answer_is_asked_again(chat):
    agent, calls = chat
    s = agent.create_session()
    agent.process_message(s, "머리가 아파요")
    assert agent.process_message(s, "없어요").message.endswith(SLOT_QUESTIONS["allergies"])
    assert agent.process_message(s, "djqtdma").message == SLOT_RETRY_QUESTIONS["allergies"]
    assert calls == []
    assert agent.process_message(s, "없음").message.startswith("추천: 타이레놀정")
    assert s.user_input.allergies == ["없음"]


def test_unclear_meds_answer_is_asked_again_once(chat):
    agent, calls = chat
    s = agent.create_session()
    agent.process_message(s, "머리가 아파요")
    assert agent.process_message(s, "qwer").message == SLOT_RETRY_QUESTIONS["current_meds"]
    assert agent.process_message(s, "asdf").message != SLOT_RETRY_QUESTIONS["current_meds"]   # 두 번째부터 기존 흐름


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
