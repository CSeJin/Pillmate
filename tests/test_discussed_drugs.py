"""앞에서 "먹어도 돼?"로 물어보기만 한 약 (#109): 병용금기는 거르고, 성분 중복은 뒤로 보내 안내한다. DB 미접속."""
from types import SimpleNamespace

import agents.safety.contraindication as C
from agents.safety.contraindication import check_drug_contraindication
from agents.conversation.conversation_formatter import discussed_notice
from agents.pipeline.enhanced_pipeline import rerank_until_recommendable
from agents.conversation.followup import with_discussed_drugs
from agents.integrations.types import AssessOutcome, DataBackend
from agents.core.models import Drug, RetrievalResult, UserInput
from agents.pipeline.recommendation_agent import decide_recommendations
from agents.pipeline.reranker import RerankedResult


def drug(seq, name, ingredients):
    return Drug(drug_id=seq, name_ko=name, name_en=None, ingredient=list(ingredients), indications="두통",
                dosage="1회 1정", warnings="", category=None, updated_date=None,
                combination_contraindication=[], parent_text="")


PENZAL = drug("1", "펜잘큐정", ["아세트아미노펜", "카페인"])
IBU = drug("2", "이부프로펜정", ["이부프로펜"])


def asked(*names, current=()):
    """앞 턴에 names를 물어본 뒤 추천할 때의 검토 입력."""
    last = {"target": names[-1], "current": list(names[:-1])}
    review, _ = with_discussed_drugs(UserInput(symptoms=["두통"], current_drug_names=list(current)), last)
    return review


def test_discussed_drugs_are_marked():
    review = asked("카페인")
    assert review.current_drug_names == ["카페인"] and review.discussed_drug_names == ["카페인"]
    assert asked("카페인", current=["카페인"]).discussed_drug_names == []   # 먹는다고 말한 약은 복용약 그대로


def test_overlap_with_discussed_drug_is_not_blocked():
    check = check_drug_contraindication(asked("카페인"), PENZAL, [PENZAL])
    assert not check.blocked and check.discussed_overlap == [("카페인", ["카페인"])]


def test_overlap_with_stated_drug_is_still_blocked():
    check = check_drug_contraindication(UserInput(symptoms=["두통"], current_drug_names=["카페인"]), PENZAL, [PENZAL])
    assert check.blocked and check.discussed_overlap == []


def test_stated_drug_wins_over_discussed_drug():
    """타이레놀을 먹고 있고 게보린을 물어봤으면: 아세트아미노펜 중복으로 제외, 안내에는 카페인만."""
    check = check_drug_contraindication(asked("게보린", current=["타이레놀"]), PENZAL, [PENZAL])
    assert check.blocked and check.discussed_overlap == [("게보린", ["카페인"])]


def test_ban_with_discussed_drug_is_still_blocked(monkeypatch):
    ban = AssessOutcome(ok=True, attempted_neo4j=True, backend=DataBackend.NEO4J,
                        payload={"verdict": "BAN", "findings": [{"type": "contraindication", "level": "ban"}]})
    monkeypatch.setattr(C, "run_neo4j_assess", lambda *a, **k: ban)
    graph = SimpleNamespace(backend=DataBackend.NEO4J)
    check = check_drug_contraindication(asked("메토트렉세이트"), IBU, [IBU], graph_client=graph)
    assert check.blocked


def _ranked(d, score, overlap=()):
    return RerankedResult(retrieval=RetrievalResult(drug=d, score=score), final_score=score,
                          discussed_overlap=list(overlap))


def test_overlapping_candidates_go_last():
    penzal = _ranked(PENZAL, 9.0, [("카페인", ["카페인"])])
    ibu = _ranked(IBU, 2.0)
    decision = decide_recommendations([penzal, ibu])
    assert [r.retrieval.drug.name_ko for r in decision.recommended] == ["이부프로펜정", "펜잘큐정"]


def test_keeps_looking_when_only_overlapping_candidates():
    first = [_ranked(PENZAL, 9.0, [("카페인", ["카페인"])])]
    second = [_ranked(IBU, 2.0)]
    batches = iter([first, second])
    out = rerank_until_recommendable(["a", "b"], 1, lambda batch: next(batches))
    assert len(out) == 2
    only = iter([first])
    assert len(rerank_until_recommendable(["a"], 1, lambda batch: next(only))) == 1   # 끝까지 없으면 그 후보를 쓴다


def test_notice_names_overlapping_ingredient():
    text = discussed_notice(["카페인"], [_ranked(IBU, 2.0), _ranked(PENZAL, 1.0, [("카페인", ["카페인"])])])
    assert "병용금기" in text and "드시고 있다면 알려주세요" in text
    assert "펜잘큐정: 물어보신 카페인에 든 성분(카페인)이 들어 있습니다" in text and "이부프로펜정:" not in text
    assert discussed_notice([], []) == ""


def test_llm_plan_does_not_turn_asked_drugs_into_current():
    from agents.conversation.followup import not_discussed_only
    last = {"target": "판콜", "current": ["게보린"]}
    assert not_discussed_only(["게보린", "판콜"], last, "머리가 아파요") == []
    assert not_discussed_only(["게보린", "와파린"], last, "게보린이랑 와파린 먹고 있어요") == ["게보린", "와파린"]
    assert not_discussed_only(["타이레놀"], None, "머리가 아파요") == ["타이레놀"]


def test_notice_is_one_line_per_drug():
    both = [("게보린", ["아세트아미노펜", "카페인"]), ("판콜", ["아세트아미노펜", "카페인"])]
    text = discussed_notice(["게보린", "판콜"], [_ranked(PENZAL, 1.0, both)])
    assert text.count("※ 펜잘큐정:") == 1 and "물어보신 게보린·판콜에 든 성분(아세트아미노펜·카페인)" in text
