"""추천 후보가 없을 때: 다음 후보를 이어서 검토하고, 답은 템플릿으로 상담 권고를 남긴다 (#75)."""
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

from agents.core.config import load_config
from agents.conversation.conversation_agent import ConversationalAgent
from agents.conversation.conversation_formatter import NO_CANDIDATE_REFERRAL, with_referral
from agents.pipeline.enhanced_pipeline import rerank_until_recommendable
from agents.integrations.context import DeIntegrationContext
from agents.integrations.graph_client import MockGraphClient
from agents.integrations.vector_client import MockVectorClient
from agents.llm.llm_orchestrator import TurnPlan
from agents.core.models import ConversationPhase, UserInput
from agents.pipeline.retriever import retrieve_candidates


def _item(name, blocked):
    return SimpleNamespace(name=name, blocked=blocked, needs_extra_verification=False)


def _rerank_log():
    seen = []

    def rerank(batch):
        seen.append([b[0] for b in batch])
        return [_item(name, blocked) for name, blocked in batch]
    return seen, rerank


def test_next_batch_only_when_all_blocked():
    pool = [("이부", True), ("나프", True), ("아스", True), ("통진환", False), ("타이", False), ("x", False)]
    seen, rerank = _rerank_log()
    out = rerank_until_recommendable(pool, 3, rerank)
    assert seen == [["이부", "나프", "아스"], ["통진환", "타이", "x"]]
    assert [o.name for o in out if not o.blocked] == ["통진환", "타이", "x"]


def test_next_batch_needs_symptom_in_efficacy():
    """이어서 보는 후보는 효능에 증상이 있어야 한다 (무릎 통증에 기침약이 1순위가 되지 않게)."""
    pool = [("이부", True), ("나프", True), ("아스", True), ("용각산", False), ("통진환", False)]
    seen, rerank = _rerank_log()
    out = rerank_until_recommendable(pool, 3, rerank, relevant=lambda r: r[0] != "용각산")
    assert seen[1] == ["통진환"] and [o.name for o in out if not o.blocked] == ["통진환"]


def test_indicates_symptom():
    from tests.test_allergy import drug
    from agents.pipeline.retriever import indicates_symptom

    joint = drug("1", "통진환", ["감초"]); joint.indications = "관절통, 신경통, 요통"
    cough = drug("2", "용각산쿨과립", ["길경"]); cough.indications = "기침, 가래, 인후의 염증에 의한 통증"
    assert indicates_symptom(joint, ["관절통: 단일 관절"])
    assert not indicates_symptom(cough, ["관절통: 단일 관절"])


def test_first_batch_with_one_safe_is_unchanged():
    pool = [("이부", True), ("타이", False), ("아스", True), ("통진환", False)]
    seen, rerank = _rerank_log()
    rerank_until_recommendable(pool, 3, rerank)
    assert seen == [["이부", "타이", "아스"]]     # 그래프 호출이 늘지 않는다


def _config():
    """legacy 보충 없이 Mock 검색 결과만 보도록 고정한다."""
    return replace(load_config(), use_de_vector=True, de_fallback_legacy=False, de_retrieval_top_k_multiplier=3)


def test_retrieval_returns_pool_beyond_top_k():
    rows = [{"item_seq": f"9000000{i:02d}", "name": f"약{i}", "score": 0.9 - i / 100, "doc_type": "drug_efficacy",
             "text": "두통"} for i in range(10)]
    ctx = DeIntegrationContext(vector=MockVectorClient(rows=rows), graph=MockGraphClient(atc_map={"*": "N02BE01"}),
                               fallback_legacy=False, prefer_de=True)
    ui = UserInput(symptoms=["두통"])
    pool, _, _ = retrieve_candidates(ui, [], top_k=3, config=_config(), de_ctx=ctx, pool_size=9)
    top, _, _ = retrieve_candidates(ui, [], top_k=3, config=_config(), de_ctx=ctx)
    assert len(top) == 3 and len(pool) == 9
    assert [r.drug.drug_id for r in pool[:3]] == [r.drug.drug_id for r in top]


def test_eval_ranking_capture_keeps_pool():
    """평가 실행기가 검색을 감싸도 이어서 볼 후보가 잘리지 않는다."""
    from evaluation.run import capture_ranking

    rows = [{"item_seq": f"9000000{i:02d}", "name": f"약{i}", "score": 0.9 - i / 100, "doc_type": "drug_efficacy",
             "text": "두통"} for i in range(10)]
    ctx = DeIntegrationContext(vector=MockVectorClient(rows=rows), graph=MockGraphClient(atc_map={"*": "N02BE01"}),
                               fallback_legacy=False, prefer_de=True)
    ranked: list = []
    with capture_ranking(ranked):
        pool, _, _ = retrieve_candidates(UserInput(symptoms=["두통"]), [], top_k=3, config=_config(),
                                         de_ctx=ctx, pool_size=9)
    assert len(pool) == 9 and len(ranked) == 9


def test_with_referral():
    assert with_referral("다시 찾아주세요.").endswith(NO_CANDIDATE_REFERRAL)
    kept = "증상이 계속되면 약사와 상담해 보세요."
    assert with_referral(kept) == kept


def _agent_after(recommended):
    agent = ConversationalAgent([], [], config=load_config())
    session = agent.create_session()
    session.phase = ConversationPhase.FOLLOW_UP
    agent._last_pipeline_result = SimpleNamespace(decision=SimpleNamespace(recommended=recommended),
                                                trace_steps=[], data_provenance=None)
    return agent, session


def test_follow_up_after_no_candidate_keeps_referral():
    agent, session = _agent_after([])
    plan = TurnPlan(reply="궁금한 점이 없으시면 언제든 다시 찾아주세요.")
    with patch("agents.conversation.conversation_agent.orchestrate_turn_llm", return_value=plan):
        response = agent._process_message_llm(session, "없어요")
    assert NO_CANDIDATE_REFERRAL in response.message


def test_follow_up_after_recommendation_is_unchanged():
    agent, session = _agent_after(["타이레놀"])
    plan = TurnPlan(reply="궁금한 점이 없으시면 언제든 다시 찾아주세요.")
    with patch("agents.conversation.conversation_agent.orchestrate_turn_llm", return_value=plan):
        response = agent._process_message_llm(session, "없어요")
    assert response.message == plan.reply


def test_no_candidate_reply_is_not_rewritten_by_llm():
    agent = ConversationalAgent([], [], config=load_config())
    session = agent.create_session()
    session.user_input = UserInput(symptoms=["두통"])
    empty = SimpleNamespace(is_emergency=False, decision=SimpleNamespace(recommended=[]), trace_steps=[],
                            data_provenance=None, reasoning_trace=None)
    with patch("agents.conversation.conversation_agent.run_enhanced_pipeline_core", return_value=empty), \
            patch("agents.conversation.conversation_agent.format_recommendation_message", return_value="템플릿 초안"), \
            patch("agents.conversation.conversation_agent.provenance_to_dict", return_value={}), \
            patch.object(agent, "_polish_message", side_effect=AssertionError("LLM으로 다시 씀")):
        response = agent._run_recommendation(session, user_text="머리가 아파요")
    assert response.message.endswith("템플릿 초안")
