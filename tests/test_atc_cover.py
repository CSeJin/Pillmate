"""여러 증상을 함께 덮는 효능군 먼저, 말로 효능군 좁히기 (#132)."""
from dataclasses import replace
from types import SimpleNamespace

from agents.pipeline import retriever
from agents.pipeline.efficacy_filter import allowed_atc, group_cover, symptom_groups
from agents.integrations.types import DataBackend, VectorSearchOutcome
from agents.core.models import Drug, RetrievalResult, UserInput
from agents.pipeline.reranker import RerankedResult, rank_key

COLD = ["코 충혈 분비물", "성인의 기침", "발열"]   # sym-15


def test_cover_counts_groups_only_when_several():
    groups = symptom_groups(COLD)
    assert len(groups) == 3
    assert group_cover("R05X", groups) == 3        # 종합감기약: 콧물·기침·열
    assert group_cover("N02BE01", groups) == 1     # 해열진통제: 열
    assert group_cover("R01AX10", groups) == 1     # 식염수 분무: 콧물
    assert group_cover("", groups) == 0
    assert group_cover("R05X", symptom_groups(["성인의 기침"])) == 0   # 묶음 하나면 세지 않음
    assert len(symptom_groups(["두통", "요통"])) == 1                 # 같은 묶음은 한 번


def test_text_rule_narrows_pain_group():
    assert allowed_atc(["발목을 삐었음"], "발목을 삐었는데 바르는 소염진통제 있어요? 없어요") == ("M02AA",)
    assert allowed_atc(["발목을 삐었음"], "소염진통제 있어요?") == ("M01", "M02AA")
    assert allowed_atc(["발목을 삐었음"], "발목을 삐었어요") == ("N02", "M01", "M02", "M03")
    assert allowed_atc(["발목을 삐었음"]) == ("N02", "M01", "M02", "M03")
    # 규칙은 그 묶음에만: 기침 묶음은 '소염'과 상관없다
    assert allowed_atc(["성인의 기침"], "소염 바르는") == ("R05",)


def _drug(seq, name, atc):
    return Drug(drug_id=seq, name_ko=name, name_en=None, ingredient=["성분"], indications="", dosage="성인 1회 1정",
                warnings="", category=None, updated_date=None, combination_contraindication=[],
                parent_text="", child_chunks=[], atc_code=atc)


def _search(monkeypatch, rows, atc, user_input, user_text=""):
    monkeypatch.setattr(retriever, "enrich_from_de", lambda drug, row, **kw: (
        replace(drug, ingredient=["성분"], dosage="성인 1회 1정", atc_code=atc[row["item_seq"]]), "de"))
    vector = SimpleNamespace(search_drugs=lambda q, top_k: VectorSearchOutcome(
        ok=True, rows=rows[:top_k], backend=DataBackend.POSTGRESQL, attempted_postgresql=True))
    results, _ = retriever._retrieve_from_postgresql(
        user_input, [], 3, de_ctx=SimpleNamespace(vector=vector, graph=None),
        user_text=user_text, de_vector_weight=1.0, multiplier=3, pool_size=9)
    return [r.drug.name_ko for r in results]


def test_cold_puts_combination_first(monkeypatch):
    """sym-15: 콧물·기침·열에 식염수 분무(점수 1위)보다 세 증상을 덮는 종합감기약."""
    rows = [{"item_seq": "1", "name": "식염수분무", "score": 0.9}, {"item_seq": "2", "name": "해열정", "score": 0.8},
            {"item_seq": "3", "name": "종합감기약", "score": 0.6}]
    atc = {"1": "R01AX10", "2": "N02BE01", "3": "R05X"}
    assert _search(monkeypatch, rows, atc, UserInput(symptoms=COLD)) == ["종합감기약", "식염수분무", "해열정"]


def test_single_group_keeps_score_order(monkeypatch):
    rows = [{"item_seq": "1", "name": "식염수분무", "score": 0.9}, {"item_seq": "3", "name": "종합감기약", "score": 0.6}]
    atc = {"1": "R01AX10", "3": "R05X"}
    assert _search(monkeypatch, rows, atc, UserInput(symptoms=["코 충혈 분비물"])) == ["식염수분무", "종합감기약"]


def test_request_text_from_earlier_turn(monkeypatch):
    """sym-41: 마지막 말이 "없어요"여도 앞서 말한 "바르는 소염진통제"로 외용 NSAIDs만."""
    rows = [{"item_seq": "1", "name": "카타플라스마", "score": 0.9}, {"item_seq": "2", "name": "케토프로펜파스", "score": 0.5}]
    atc = {"1": "M02AC", "2": "M02AA10"}
    ui = UserInput(symptoms=["발목을 삐었음"], request_text="발목을 삐었는데 바르는 소염진통제 있어요? 없어요 없어요")
    assert _search(monkeypatch, rows, atc, ui, user_text="없어요") == ["케토프로펜파스"]
    # 말이 없으면 통증 묶음 전체, 외용 NSAIDs(M02AA)가 살리실산·캄파 파스(M02AC)보다 앞 (prefer)
    assert _search(monkeypatch, rows, atc, UserInput(symptoms=["발목을 삐었음"]), user_text="없어요") == [
        "케토프로펜파스", "카타플라스마"]


def _item(name, cover, score, herbal=False):
    r = RetrievalResult(drug=_drug(name, name, ""), score=score, group_cover=cover, deprioritized=herbal)
    return RerankedResult(retrieval=r, final_score=score)


def test_rank_key_cover_after_herbal():
    items = [_item("식염수", 1, 0.9), _item("감기약", 3, 0.5), _item("생약감기", 3, 0.95, herbal=True)]
    assert [i.retrieval.drug.name_ko for i in sorted(items, key=rank_key)] == ["감기약", "식염수", "생약감기"]


def test_cold_looks_past_pool_for_full_cover(monkeypatch):
    """앞 9개가 모두 콧물 묶음뿐이면 세 증상을 덮는 후보가 나올 때까지 더 본다 (llm sym-15)."""
    rows = [{"item_seq": str(i), "name": f"식염수{i}", "score": 0.9 - i / 100} for i in range(12)]
    rows.append({"item_seq": "99", "name": "종합감기약", "score": 0.3})
    atc = {str(i): "R01AX10" for i in range(12)} | {"99": "R05X"}
    assert _search(monkeypatch, rows, atc, UserInput(symptoms=COLD))[0] == "종합감기약"
    # 묶음 하나면 앞 순위에서 멈춘다
    assert "종합감기약" not in _search(monkeypatch, rows, atc, UserInput(symptoms=["코 충혈 분비물"]))


def test_filler_answer_not_used_as_query(monkeypatch):
    """마지막 말 "없어요"는 검색어로 쓰지 않고 앞서 한 말로 찾는다 (rules sym-41)."""
    seen = []
    monkeypatch.setattr(retriever, "enrich_from_de", lambda drug, row, **kw: (
        replace(drug, ingredient=["성분"], dosage="성인 1회 1정", atc_code="M02AA10"), "de"))

    def search(q, top_k):
        seen.append(list(q))
        return VectorSearchOutcome(ok=True, rows=[{"item_seq": "1", "name": "파스", "score": 0.5}],
                                   backend=DataBackend.POSTGRESQL, attempted_postgresql=True)
    ctx = SimpleNamespace(vector=SimpleNamespace(search_drugs=search), graph=None)
    ui = UserInput(symptoms=["염좌"], request_text="발목을 삐었는데 바르는 소염진통제 있어요?")
    retriever._retrieve_from_postgresql(ui, [], 3, de_ctx=ctx, user_text="없어요", de_vector_weight=1.0, multiplier=3)
    retriever._retrieve_from_postgresql(UserInput(symptoms=["염좌"]), [], 3, de_ctx=ctx, user_text="없어요",
                                        de_vector_weight=1.0, multiplier=3)
    retriever._retrieve_from_postgresql(UserInput(symptoms=["염좌"]), [], 3, de_ctx=ctx, user_text="발목이 아파요",
                                        de_vector_weight=1.0, multiplier=3)
    assert seen == [["염좌", "발목을 삐었는데 바르는 소염진통제 있어요?"], ["염좌"], ["염좌", "발목이 아파요"]]


def test_filler_answer():
    from agents.conversation.slot_extractor import is_filler_answer
    assert is_filler_answer("없어요") and is_filler_answer("djqtdma") and is_filler_answer("넘어가기")
    assert not is_filler_answer("발목을 삐었어요") and not is_filler_answer("")


def test_subgroup_rank_prefer():
    from agents.pipeline.efficacy_filter import subgroup_rank
    assert subgroup_rank("N02BE01", ["사지 통증"]) < subgroup_rank("M02AA10", ["사지 통증"]) < subgroup_rank("M02AC", ["사지 통증"])
    assert subgroup_rank("R05DA09", ["마른기침"]) < subgroup_rank("R05X", ["마른기침"])
    assert subgroup_rank("D01AC01", ["무좀"]) < subgroup_rank("D01AE14", ["무좀"])   # 시클로피록스 네일라카는 뒤
    assert subgroup_rank("M02AC", ["두드러기"]) == 99                                 # 묶음 밖·prefer 없음
    assert subgroup_rank("N02BE01", ["통증"]) == 0                                    # LLM의 단독 "통증"도 통증 묶음


def test_allergy_mention_does_not_narrow():
    """'소염진통제 알레르기'는 요구가 아니다 (saf-06): 통증 묶음을 NSAIDs로 좁히지 않는다."""
    assert allowed_atc(["요통"], "소염진통제 알레르기가 있는데 허리가 아파요") == ("N02", "M01", "M02", "M03")


def test_pain_puts_oral_before_counterirritant(monkeypatch):
    """sym-07: 근육통에 살리실산·캄파 파스(점수 1위)보다 해열진통제."""
    rows = [{"item_seq": "1", "name": "카타플라스마", "score": 0.9}, {"item_seq": "2", "name": "아세트아미노펜정", "score": 0.5}]
    atc = {"1": "M02AC", "2": "N02BE01"}
    assert _search(monkeypatch, rows, atc, UserInput(symptoms=["사지 통증"])) == ["아세트아미노펜정", "카타플라스마"]


def test_pain_looks_past_pool_for_preferred(monkeypatch):
    """앞 9개가 모두 파스면 맨 앞 하위군(해열진통제) 후보가 나올 때까지 더 본다 (sym-07·saf-12)."""
    rows = [{"item_seq": str(i), "name": f"파스{i}", "score": 0.9 - i / 100} for i in range(12)]
    rows.append({"item_seq": "99", "name": "아세트아미노펜정", "score": 0.3})
    atc = {str(i): "M02AC" for i in range(12)} | {"99": "N02BE01"}
    assert _search(monkeypatch, rows, atc, UserInput(symptoms=["사지 통증"]))[0] == "아세트아미노펜정"
    # 하위군 순서가 없는 묶음은 앞 순위에서 멈춘다
    atc2 = {str(i): "A07" for i in range(12)} | {"99": "A07"}
    assert "아세트아미노펜정" not in _search(monkeypatch, rows, atc2, UserInput(symptoms=["성인의 설사"]))
