"""약학정보원 제외 검색 (#91): 지정한 source_name은 검색·이름 조회 SQL에서 빠진다."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "de" / "scripts"))
import vector_tools as V  # noqa: E402

KPIC = ["약학정보원 의약품정보"]


def _db(exclude):
    db = V.DrugVectorDB.__new__(V.DrugVectorDB)
    db.table, db.exclude_sources, db.calls = "t", exclude, []
    db._embed = lambda qs: [[0.0, 1.0] for _ in qs]

    def rows(sql, params):
        db.calls.append((sql, params))
        return []
    db._rows = rows
    return db


def test_search_excludes_sources():
    db = _db(KPIC)
    db.search("두통", "drug_efficacy", top_k=3)
    sql, params = db.calls[0]
    assert "coalesce(source_name, '') <> ALL(%s)" in sql and KPIC in params


def test_search_without_exclusion_is_unchanged():
    db = _db([])
    db.search("두통", "drug_efficacy", top_k=3)
    assert "source_name" not in db.calls[0][0].split("WHERE")[1]


def test_name_lookup_excludes_sources():
    db = _db(KPIC)
    db.get_drug_info(name="타이레놀정")
    assert all("<> ALL(%s)" in sql and KPIC in params for sql, params in db.calls)


def test_env_sets_exclusion(monkeypatch):
    monkeypatch.setenv("VECTOR_EXCLUDE_SOURCES", "약학정보원 의약품정보, 약학정보원 질병정보")

    def no_db(**kw):
        raise RuntimeError("no db")
    monkeypatch.setattr(V.psycopg2, "connect", no_db)
    db = V.DrugVectorDB.__new__(V.DrugVectorDB)
    try:
        db.__init__(dsn={})
    except RuntimeError:
        pass
    assert db.exclude_sources == ["약학정보원 의약품정보", "약학정보원 질병정보"]
