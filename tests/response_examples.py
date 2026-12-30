"""POST /api/diagnosis 응답 예시를 실제 코드 경로로 만든다 (#166). 외부 연결 없음 (FakeNeo4j·가짜 약국 검색).

docs/RESPONSE_SCHEMA.md의 예시 JSON은 여기서 만든 것이다. 응답 모양이 바뀌면 다시 만들어 문서에 붙인다:
  python -m tests.response_examples            # 문서용 (긴 문장·목록을 줄임)
  python -m tests.response_examples --full     # 줄이지 않음
"""
import json
import os
import sys
from unittest.mock import patch

OFF = {"USE_LLM": "false", "OPENAI_API_KEY": "", "USE_LLM_ORCHESTRATOR": "false",
       "USE_DE_VECTOR": "false", "USE_DE_GRAPH": "false", "SERVICE_VECTOR_SEARCH": "false"}
DATA_VERSION = "2026-10-22"   # 테스트 fixture (지금 공개본 기준일)
KINDS = ("drug_check", "recommendation", "emergency", "pharmacy", "graph")


def _reply(text, message, data_sources, state=None):
    from backend.services.chat_actions import chat_action
    out = {"role": "ai", "content": message, "debug_trace": None, "data_sources": data_sources,
           "message_id": "00000000-0000-0000-0000-000000000002",
           "user_message_id": "00000000-0000-0000-0000-000000000001", "data_version": DATA_VERSION}
    action = chat_action(text, state or {"turns": []}, data_sources)
    if action:
        out["action"] = action
    return out


def _drugs():
    from agents.core.loader import load_drugs
    from agents.conversation.service_router import build_drug_lexicon
    from tests.fixtures import LEGACY_DRUGS
    drugs = load_drugs(LEGACY_DRUGS)
    return drugs, build_drug_lexicon(drugs)


def drug_check():
    from agents.core.config import load_config
    from agents.core.models import UserInput
    from agents.conversation.service_agents import handle_drug_check
    from agents.conversation.service_router import route_message
    from tests.test_label_interactions import FakeNeo4j
    drugs, lexicon = _drugs()
    text = "와파린 먹는데 이부프로펜 먹어도 돼?"
    with patch("agents.integrations.factory.create_graph_client", lambda cfg: FakeNeo4j(drugs)):
        res = handle_drug_check(text, route_message(text, lexicon=lexicon), UserInput(symptoms=[], age=72),
                                drugs, lexicon, config=load_config(), interaction_only=True)
    return _reply(text, res.message, res.data_sources)


def recommendation():
    from agents.core.config import load_config
    from agents.core.models import PipelineResult, RetrievalResult, UserInput
    from agents.conversation.conversation_agent import ConversationalAgent
    from agents.pipeline.recommendation_agent import RecommendationDecision
    from agents.pipeline.reranker import RerankedResult
    drugs, _ = _drugs()
    pick = [d for d in drugs if "아세트아미노펜" in d.name_ko][:1] + [d for d in drugs if "이부프로펜" in d.name_ko][:1]
    recs = [RerankedResult(retrieval=RetrievalResult(drug=d, score=2.0, matched_symptoms=["두통"]), final_score=2.0,
                           risk_level="low" if i == 0 else "medium",
                           caution_causes=[] if i == 0 else ["current_drug"]) for i, d in enumerate(pick)]
    ui = UserInput(symptoms=["두통"])
    result = PipelineResult(user_input=ui, trace_steps=[], decision=RecommendationDecision(recommended=recs),
                            validation=None)
    agent = ConversationalAgent([], [], config=load_config())
    session = agent.create_session()
    session.user_input = ui
    session.service_state["unverified_slots"] = ["allergies"]
    with patch("agents.conversation.conversation_agent.run_enhanced_pipeline_core", return_value=result), \
            patch("agents.conversation.conversation_agent.provenance_to_dict",
                  return_value={"retrieval": "postgresql", "safety": "neo4j", "notes": []}):
        res = agent._run_recommendation(session, user_text="머리가 아파요")
    return _reply("머리가 아파요", res.message, res.data_sources)


def emergency():
    from agents.core.models import UserInput
    from agents.conversation.service_agents import handle_emergency
    from agents.conversation.service_router import route_message
    text = "가슴이 쥐어짜듯 아프고 숨이 차요"
    route = route_message(text, lexicon=[])
    res = handle_emergency(text, route, UserInput(symptoms=[]))
    return _reply(text, res.message, res.data_sources)


def pharmacy():
    from agents.conversation.service_agents import handle_pharmacy
    from agents.conversation.service_router import route_message
    text = "강남역에 있는 약국 찾아줘"
    anchor = {"name": "강남역 2호선", "address": "서울 강남구 강남대로 396", "lat": "37.4979", "lng": "127.0276"}
    items = [{"name": "예시약국", "address": "서울 강남구 강남대로 100", "distance_m": 120,
              "phone": "02-000-0000", "place_url": "https://place.map.kakao.com/1"}]
    res = handle_pharmacy(text, route_message(text, lexicon=[]), {}, searcher=lambda loc: (anchor, items, 1000))
    return _reply(text, res.message, res.data_sources)


def graph():
    from agents.core.config import load_config
    from agents.core.models import UserInput
    from agents.conversation.service_agents import handle_graph
    from agents.conversation.service_router import route_message
    from tests.test_label_interactions import FakeNeo4j
    drugs, lexicon = _drugs()
    text = "와파린이랑 이부프로펜 상호작용 그래프 보여줘"
    with patch("agents.integrations.factory.create_graph_client", lambda cfg: FakeNeo4j(drugs)):
        res = handle_graph(text, route_message(text, lexicon=lexicon), UserInput(symptoms=[]), drugs, lexicon,
                           config=load_config())
    return _reply(text, res.message, res.data_sources)


def build(kind):
    with patch.dict(os.environ, OFF):
        return globals()[kind]()


def shorten(value, text=60, items=2):
    """문서용: 긴 문장·목록을 줄인다 (키는 그대로)."""
    if isinstance(value, dict):
        return {k: shorten(v, text, items) for k, v in value.items()}
    if isinstance(value, list):
        return [shorten(v, text, items) for v in value[:items]]
    if isinstance(value, str) and len(value) > text:
        return value[:text] + "…"
    return value


if __name__ == "__main__":
    full = "--full" in sys.argv
    for kind in KINDS:
        body = build(kind)
        print(f"<!-- example: {kind} -->\n```json")
        print(json.dumps(body if full else shorten(body), ensure_ascii=False, indent=2))
        print("```\n")
