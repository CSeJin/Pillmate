"""증상과 효능군(ATC)이 맞지 않는 후보 제외 (#88)."""
from dataclasses import replace
from types import SimpleNamespace

import pytest

from agents.pipeline import retriever
from agents.pipeline.efficacy_filter import allowed_atc, group_of, outside_group
from agents.integrations.types import DataBackend, VectorSearchOutcome
from agents.core.models import Drug, RetrievalResult, UserInput


@pytest.mark.parametrize("symptom, group", [
    ("두통", "pain"), ("사지 통증", "pain"), ("요통", "pain"), ("관절통: 단일 관절", "pain"), ("생리통", "pain"),
    ("발열", "fever"), ("목 통증", "throat"), ("성인의 기침", "cough"), ("마른기침", "dry_cough"),
    ("가래", "phlegm"), ("코 충혈 분비물", "nose"), ("소화가 되지 않음, 소화불량", "dyspepsia"),
    ("가스", "gas"), ("성인의 설사", "diarrhea"), ("성인의 변비", "constipation"), ("두드러기", "skin_itch"),
    ("무좀", "fungal"), ("가려움, 항문", "hemorrhoid"), ("눈 충혈", "eye"), ("멀미", "nausea"),
    ("기운 없음", "fatigue"), ("피로감", "fatigue"),
])
def test_symptom_groups(symptom, group):
    assert group_of(symptom)["id"] == group


def test_unmapped_symptom_disables_filter():
    assert allowed_atc(["두통", "탈모"]) is None
    assert allowed_atc([]) is None
    assert "N02" in allowed_atc(["두통", "발열"]) and "R05X" in allowed_atc(["두통", "발열"])


@pytest.mark.parametrize("atc, symptoms, out", [
    ("A13A", ["발열"], True),          # 강장제(팔미지황환) ↔ 열 (saf-05)
    ("A05BA", ["요통"], True),         # 간장약 ↔ 허리 통증 (saf-19)
    ("R05CB10", ["마른기침"], True),   # 거담제 ↔ 마른기침 (sym-06)
    ("R05DA09", ["마른기침"], False),
    ("M02AA10", ["요통"], False),
    ("", ["요통"], True),              # ATC 모름은 맞다는 근거가 아니다 (#121, sym-36 손발톱 무좀약)
    ("", ["탈모"], False),
    ("A13A", ["탈모"], False),         # 묶음 없는 증상은 거르지 않는다
])
def test_outside_group(atc, symptoms, out):
    assert outside_group(atc, allowed_atc(symptoms)) is out


def _drug(seq, name, atc):
    return Drug(drug_id=seq, name_ko=name, name_en=None, ingredient=["성분"], indications="", dosage="성인 1회 1정",
                warnings="", category=None, updated_date=None, combination_contraindication=[],
                parent_text="", child_chunks=[], atc_code=atc)


def _search(monkeypatch, rows, atc, symptoms):
    monkeypatch.setattr(retriever, "enrich_from_de", lambda drug, row, **kw: (
        replace(drug, ingredient=["성분"], dosage="성인 1회 1정", atc_code=atc[row["item_seq"]]), "de"))
    vector = SimpleNamespace(search_drugs=lambda q, top_k: VectorSearchOutcome(
        ok=True, rows=rows[:top_k], backend=DataBackend.POSTGRESQL, attempted_postgresql=True))
    results, _ = retriever._retrieve_from_postgresql(
        UserInput(symptoms=symptoms), [], 3, de_ctx=SimpleNamespace(vector=vector, graph=None),
        user_text="", de_vector_weight=1.0, multiplier=3, pool_size=9)
    return [r.drug.name_ko for r in results]


def test_search_drops_outside_group_and_refills(monkeypatch):
    rows = [{"item_seq": str(i), "name": f"강장환{i}", "score": 0.9} for i in range(9)]
    rows += [{"item_seq": str(i), "name": f"해열정{i}", "score": 0.5} for i in range(9, 11)]
    atc = {str(i): "A13A" for i in range(9)} | {"9": "N02BE01", "10": "N02BE51"}
    assert _search(monkeypatch, rows, atc, ["발열"]) == ["해열정9", "해열정10"]


def test_search_drops_unknown_atc(monkeypatch):
    """ATC를 모르는 제품은 효능군 필터가 켜지면 뺀다 (#121: 발목 삠에 손발톱 무좀약 2순위)."""
    rows = [{"item_seq": "1", "name": "네일라카", "score": 0.9}, {"item_seq": "2", "name": "파스", "score": 0.5}]
    assert _search(monkeypatch, rows, {"1": "", "2": "M02AA15"}, ["염좌"]) == ["파스"]


def test_fill_atc_uses_inferred(monkeypatch):
    from agents.pipeline import efficacy_filter as ef
    monkeypatch.setattr(ef, "inferred_atc", lambda: {"200000001": "M02AA15"})
    assert ef.fill_atc("200000001", "") == ("M02AA15", True)
    assert ef.fill_atc("200000001", "N02BE01") == ("N02BE01", False)    # 허가정보 ATC가 먼저
    assert ef.fill_atc("200000002", "") == ("", False)


def test_infer_same_ingredient_set():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "de" / "scripts" / "checks"))
    from build_atc_inferred import infer
    rows = [{"seq": "1", "atc": "M02AA15", "codes": ["A"]}, {"seq": "2", "atc": "M02AA15", "codes": ["A"]},
            {"seq": "3", "atc": "D01AE14", "codes": ["A"]}, {"seq": "4", "atc": "", "codes": ["A"]},
            {"seq": "5", "atc": "", "codes": ["A", "B"]}, {"seq": "6", "atc": "", "codes": []},
            {"seq": "7", "atc": "N02", "codes": ["C"]}, {"seq": "8", "atc": "R05", "codes": ["C"]},
            {"seq": "9", "atc": "", "codes": ["C"]}]
    out = infer(rows)
    assert out["4"] == {"atc": "M02AA15", "share": 0.67, "n": 3}
    assert "5" not in out and "6" not in out    # 같은 성분 구성 없음 / 성분 없음
    assert "9" not in out                       # 동률 50%는 효능군이 갈려 추정하지 않음


def test_search_returns_nothing_when_nothing_fits(monkeypatch):
    """증상과 무관한 약을 추천하느니 추천 없음 → 상담 권고 (saf-19: 간 질환을 말한 뒤 간장약 검색)."""
    rows = [{"item_seq": str(i), "name": f"간장약{i}", "score": 0.9 - i / 100} for i in range(3)]
    atc = {str(i): "A05BA" for i in range(3)}
    assert _search(monkeypatch, rows, atc, ["요통"]) == []


def test_all_filtered_does_not_fall_back_to_legacy(monkeypatch):
    rows = [{"item_seq": "1", "name": "간장약", "score": 0.9}]
    monkeypatch.setattr(retriever, "enrich_from_de", lambda drug, row, **kw: (
        replace(drug, ingredient=["성분"], dosage="성인 1회 1정", atc_code="A05BA"), "de"))
    monkeypatch.setattr(retriever, "retrieve_top_k", lambda *a, **k: pytest.fail("legacy 검색을 하면 안 됨"))
    vector = SimpleNamespace(backend=DataBackend.POSTGRESQL, search_drugs=lambda q, top_k: VectorSearchOutcome(
        ok=True, rows=rows, backend=DataBackend.POSTGRESQL, attempted_postgresql=True))
    config = SimpleNamespace(use_de_vector=True, de_vector_score_weight=1.0, de_retrieval_top_k_multiplier=3,
                             de_fallback_legacy=True)
    results, backend, notes = retriever.retrieve_candidates(
        UserInput(symptoms=["요통"]), [], 3, config=config, de_ctx=SimpleNamespace(vector=vector, graph=None))
    assert results == [] and backend == DataBackend.POSTGRESQL and "필터 제외" in notes[-1]


@pytest.mark.parametrize("name, atc, herbal", [
    ("통진환(소경활혈탕)", "N02BG", True), ("한신삼소음엑스과립", "R05X", True), ("파이네신과립(은교산)", "R02A", True),
    ("크라시에계지가작약탕엑스세립", "A03", True), ("헤도린과립(황련해독탕)", "", True),
    ("타이레놀정500밀리그람(아세트아미노펜)", "N02BE01", False), ("판콜에이내복액", "R05X", False),
    ("아세틸살리실산정", "N02BA01", False),       # 이름은 처방명 꼴이어도 특정 성분 ATC
    ("어린이타이레놀산160밀리그램(아세트아미노펜)", "N02BE01", False),
])
def test_is_herbal(name, atc, herbal):
    from agents.pipeline.efficacy_filter import is_herbal
    assert is_herbal(name, atc) is herbal


def test_is_herbal_by_prescription_extract_ingredient():
    from agents.pipeline.efficacy_filter import is_herbal
    assert is_herbal("맥그론과립", "R05", ["맥문동탕연조엑스"])          # 이름은 처방명 꼴이 아님 (sym-14)
    assert not is_herbal("맥그론과립", "R05", ["덱스트로메토르판"])


def test_search_puts_herbal_after_others_in_group(monkeypatch):
    rows = [{"item_seq": "1", "name": "통진환(소경활혈탕)", "score": 0.9},
            {"item_seq": "2", "name": "경통환(소경활혈탕)", "score": 0.8},
            {"item_seq": "3", "name": "조아팝플라스타", "score": 0.5}]
    atc = {"1": "N02BG", "2": "N02BG", "3": "M02AA10"}
    assert _search(monkeypatch, rows, atc, ["요통"]) == ["조아팝플라스타", "통진환(소경활혈탕)", "경통환(소경활혈탕)"]


def test_search_keeps_order_when_only_herbal_or_filter_off(monkeypatch):
    rows = [{"item_seq": "1", "name": "통진환(소경활혈탕)", "score": 0.9},
            {"item_seq": "2", "name": "조아팝플라스타", "score": 0.5}]
    atc = {"1": "N02BG", "2": "M02AA10"}
    assert _search(monkeypatch, rows, atc, ["탈모"]) == ["통진환(소경활혈탕)", "조아팝플라스타"]   # 묶음 없는 증상
    assert _search(monkeypatch, rows[:1], atc, ["요통"]) == ["통진환(소경활혈탕)"]


def test_reranker_keeps_herbal_after_others(monkeypatch):
    """재정렬이 점수순으로 다시 줄 세워도 생약 제제는 뒤에 남는다 (#103, sym-20: 후보 5개 중 단일제 1개)."""
    from agents.pipeline import reranker
    from agents.safety.contraindication import ContraindicationCheck

    monkeypatch.setattr(reranker, "check_drug_contraindication", lambda ui, drug, *a, **k: ContraindicationCheck(
        drug_id=drug.drug_id, drug_name=drug.name_ko, risk_level="low"))
    herbal = RetrievalResult(drug=_drug("1", "계지가작약탕엑스세립", "A03"), score=9.0, deprioritized=True)
    single = RetrievalResult(drug=_drug("2", "가스제거정(시메티콘)", "A03AX13"), score=1.0)
    ranked = reranker.rerank_results(UserInput(symptoms=["가스"]), [herbal, single], [])
    assert [r.retrieval.drug.name_ko for r in ranked] == ["가스제거정(시메티콘)", "계지가작약탕엑스세립"]
