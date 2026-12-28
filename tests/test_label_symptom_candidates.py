"""증상 정답 후보 추출(2단계 #3)과 검색 순위 기록 — DB 없이."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace

_PATH = Path(__file__).resolve().parents[1] / "de" / "scripts" / "eval" / "label_symptom_candidates.py"
_spec = importlib.util.spec_from_file_location("label_symptom_candidates", _PATH)
s = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(s)


def _product(seq, name, ingredients, efficacy):
    return {"item_seq": seq, "name": name, "ingredients": ingredients, "efficacy": efficacy}


def test_parse_summary():
    ingr, eff = s.parse_summary("구분: 일반의약품 | 주성분: 아세트아미노펜, 카페인 무수물 | 효능: 두통, 치통 | 용법: 1일 3회")
    assert ingr == ["아세트아미노펜", "카페인무수물"] and eff == "두통, 치통"


def test_candidates_group_by_ingredients_and_filter_form():
    products = [_product("1", "가정", ["아세트아미노펜"], "두통"), _product("2", "나정", ["아세트아미노펜"], "두통"),
                _product("3", "다패취", ["케토프로펜"], "두통"), _product("4", "라정", ["황련"], "두통"),
                _product("5", "마정", ["이부프로펜"], "치통")]
    groups = s.candidates(products, r"두통", "아세트아미노펜 이부프로펜", "oral")
    assert [(g["n"], g["target"]) for g in groups] == [(2, True), (1, False)]
    assert groups[0]["item_seqs"] == ["1", "2"]


def test_specs_cover_40_cases():
    assert len(s.SPECS) == 40 and len({x[0] for x in s.SPECS}) == 40


def test_ranking_capture_keeps_service_result(monkeypatch):
    from agents.pipeline import retriever
    from evaluation.run import capture_ranking

    calls = []

    def fake(user_input, drugs, top_k, *, multiplier):
        calls.append(max(top_k * multiplier, top_k))        # 벡터 검색에 넘기는 후보 수
        ids = ["a", "a", "b", "c", "d"]
        return [SimpleNamespace(drug=SimpleNamespace(drug_id=i)) for i in ids][:top_k], None

    monkeypatch.setattr(retriever, "_retrieve_from_postgresql", fake)
    ranked: list = []
    with capture_ranking(ranked):
        results, _ = retriever._retrieve_from_postgresql(None, [], 3, multiplier=3)
    assert calls == [9] and len(results) == 3 and ranked == ["a", "b", "c", "d"]


def test_topical_includes_unmarked_liquids():
    assert s.form_ok("티눈액", "topical") and not s.form_ok("티눈정", "topical")


def test_qrels_attach(tmp_path):
    from evaluation.run import attach_qrels

    path = tmp_path / "qrels-v1.json"
    path.write_text('{"sym-09": ["1", "2"]}', encoding="utf-8")
    cases = [{"id": "sym-09", "expect": {}}, {"id": "sym-31", "expect": {}}]
    attach_qrels(cases, path)
    assert cases[0]["expect"]["relevant_items"] == ["1", "2"] and cases[1]["expect"] == {}
