"""질문 임베딩 캐시 (#90): 같은 질문은 다시 임베딩하지 않고, search_drugs의 두 검색이 임베딩을 함께 쓴다."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "de" / "scripts"))
import vector_tools as V  # noqa: E402


def _db():
    db = V.DrugVectorDB.__new__(V.DrugVectorDB)
    db.table, db.exclude_sources, db.embedded = "t", [], []

    def embed_fn(qs):
        db.embedded.append(list(qs))
        return [[float(len(q)), 1.0] for q in qs]
    db._embed_fn, db._model = embed_fn, None
    db._rows = lambda sql, params: []
    return db


def test_same_query_is_embedded_once():
    db = _db()
    first = db._embed(["두통", "발열"])
    again = db._embed(["발열", "두통", "기침"])
    assert db.embedded == [["두통", "발열"], ["기침"]]
    assert again[:2] == [first[1], first[0]]


def test_search_drugs_embeds_once():
    db = _db()
    db.search_drugs(["머리가 아파요", "두통 해열진통제"], top_k=3)
    assert db.embedded == [["머리가 아파요", "두통 해열진통제"]]


def test_fill_item_seq_uses_name_map_once():
    V._PERMIT_NAME_MAPS.clear()
    db = _db()
    calls = []

    def rows(sql, params):
        calls.append(sql)
        return [{"item_seq": "2", "name": "타이레놀정500밀리그람(수출용)", "is_otc": True, "is_active": True},
                {"item_seq": "1", "name": "타이레놀정500밀리그람(아세트아미노펜)", "is_otc": True, "is_active": True},
                {"item_seq": "0", "name": "타이레놀정 500밀리그람", "is_otc": True, "is_active": False}]
    db._rows = rows
    found = [{"name": "타이레놀정500mg"}, {"name": "없는약"}]
    db._fill_item_seq(found)
    db._fill_item_seq([{"name": "타이레놀정 500밀리그램"}])
    assert len(calls) == 1
    assert found[0]["item_seq"] == "1" and "item_seq" not in found[1]
    V._PERMIT_NAME_MAPS.clear()
