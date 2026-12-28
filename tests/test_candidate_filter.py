"""수출용·어린이용·중복 후보 제외 (#82)"""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from agents.pipeline.candidate_filter import fits_age, is_pediatric_only
from agents.integrations.de_import import load_de_module
from agents.integrations.types import DataBackend, VectorSearchOutcome
from agents.core.models import Drug, UserInput
from agents.pipeline import retriever
def _drug(name: str, usage: str) -> Drug:
    return Drug(drug_id="1", name_ko=name, name_en=None, ingredient=[], indications="", dosage=usage,
                warnings="", category=None, updated_date=None, combination_contraindication=[],
                parent_text="", child_chunks=[])


@pytest.mark.parametrize("name,usage", [
    ("어린이부루펜시럽(이부프로펜)", "성인은 1회 200~600 mg씩 복용합니다."),
    ("콜대원키즈이부펜시럽", "성인은 1회 200~600 mg씩 복용합니다."),
    ("가나시럽", "만 12세 이하 소아는 다음 용량을 복용합니다."),
    ("가나시럽", "11세 이상~15세 미만은 1회 13 mL, 8세 이상~11세 미만은 1회 10 mL"),
    ("가나시럽", "12세 이상 15세 미만은 1회 2정, 8세 이상 12세 미만은 1회 1정"),
])
def test_pediatric_only(name, usage):
    assert is_pediatric_only(_drug(name, usage))


@pytest.mark.parametrize("usage", [
    "성인은 1회 1정씩 복용합니다.",
    "성인 및 12세 이상의 소아는 1회 10 mL를 복용합니다.",
    "만 15세 이상은 1회 2정, 8세 이상 15세 미만은 1회 1정",
    "1회 1정씩 복용합니다. 만 12세 미만의 소아는 복용하지 않습니다.",
    "만 8세 이상은 1회 1정",
    "1일 1~2회 환부에 붙입니다. 소아에게 사용할 경우에는 보호자의 지도 감독하에 사용합니다.",
    "만 12세 이상 소아 및 성인은 1정씩 복용하되, 6정을 초과하지 마십시오. 만 6세 이상~12세 미만 소아는 1/2정씩 복용합니다.",
    "만 8세 이상은 1회 2정씩, 만 36개월 이상~만 8세 미만은 1회 1정씩 복용합니다.",
    "골관절염에는 1회 200-600 mg씩 복용합니다. 어린이는 1일 체중 kg당 30 mg",
    "",
])
def test_not_pediatric_only(usage):
    assert not is_pediatric_only(_drug("가나정", usage))


def test_age_decides_exclusion():
    drug = _drug("어린이부루펜시럽", "")
    assert fits_age(drug, 7)
    assert not fits_age(drug, 30)
    assert not fits_age(drug, None)


def test_permit_usage_is_used_when_efficacy_doc_has_none():
    drug = _drug("가나정", "")
    drug.label_usage = "만 12세 이하 소아는 1회 1정"
    assert is_pediatric_only(drug)


def test_search_drops_export_and_duplicate_items():
    vt = load_de_module("vector_tools")
    db = vt.DrugVectorDB.__new__(vt.DrugVectorDB)
    db.table = "t"
    hits = [
        {"name": "가나정", "item_seq": None, "score": 0.9},
        {"name": "다라정(수출용)", "item_seq": "2", "score": 0.85},
        {"name": "마바정", "item_seq": "3", "score": 0.8},
    ]
    permit = [{"name": "가나정(아세트아미노펜)", "item_seq": "1", "score": 0.7}]
    db.search = lambda query, doc_types, **kw: [dict(r) for r in (hits if doc_types == "drug_efficacy" else permit)]

    def rows(sql, params):
        if "AS k" in sql:
            return [{"k": "가나정", "item_seq": "1", "name": "가나정(아세트아미노펜)"}]
        names = {"1": "가나정(아세트아미노펜)", "3": "마바정(수출용)"}
        return [{"item_seq": s, "name": n, "is_otc": True, "is_active": True, "etc_otc": "일반의약품"}
                for s, n in names.items()]

    db._rows = rows
    assert [r["item_seq"] for r in db.search_drugs("두통", top_k=5)] == ["1"]


def test_refills_pool_when_top_rows_are_pediatric(monkeypatch):
    rows = [{"item_seq": str(i), "name": f"어린이시럽{i}", "score": 0.9} for i in range(9)]
    rows += [{"item_seq": str(i), "name": f"가나정{i}", "score": 0.5} for i in range(9, 12)]
    monkeypatch.setattr(retriever, "enrich_from_de", lambda drug, row, **kw: (replace(drug, atc_code="N02BE01"), "de"))
    vector = SimpleNamespace(search_drugs=lambda q, top_k: VectorSearchOutcome(
        ok=True, rows=rows[:top_k], backend=DataBackend.POSTGRESQL, attempted_postgresql=True))
    results, _ = retriever._retrieve_from_postgresql(
        UserInput(symptoms=["발열"]), [], 3, de_ctx=SimpleNamespace(vector=vector, graph=None),
        user_text="", de_vector_weight=1.0, multiplier=3, pool_size=9)
    assert sorted(r.drug.name_ko for r in results) == ["가나정10", "가나정11", "가나정9"]
