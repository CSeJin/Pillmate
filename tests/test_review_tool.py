"""병용 관계 검수 도구 (#145): 검수 기록 하나로 이관, 화면 행, 그래프 반영 묶음. DB·Streamlit 미사용."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "de" / "scripts" / "review"))
sys.path.insert(0, str(ROOT / "de" / "scripts" / "etl"))
import apply_reviews_graph as G  # noqa: E402
import etl_label_interaction as E  # noqa: E402
import review_app as A  # noqa: E402
import reviews as R  # noqa: E402

HEAD = "subject_code,partner_code,subject,partner,claude,review\n"


def write(p, body):
    p.write_text(HEAD + body, encoding="utf-8-sig")
    return p


def test_migrate_later_file_wins_and_keeps_claude(tmp_path):
    top = write(tmp_path / "top.csv", "D1,D2,이부프로펜,와파린,O,\nD3,D4,A,B,X,\n")
    sample = write(tmp_path / "sample.csv", "D2,D1,와파린,이부프로펜,O,x\nD5,C:항응고제,C,항응고제,O,\n")
    rv = R.migrate([(top, "top"), (sample, "sample")])
    assert len(rv) == 3
    r = rv[R.pair_key("D1", "D2")]
    assert (r["claude"], r["review"], R.decision(r), r["source"]) == ("O", "X", "X", "sample")
    assert rv[R.pair_key("D5", "C:항응고제")]["kind"] == "계열"


def test_reviews_file_same_as_two_files_for_etl(tmp_path):
    top = write(tmp_path / "top.csv", "D1,D2,이부프로펜,와파린,O,\n")
    sample = write(tmp_path / "sample.csv", "D3,D1,X,이부프로펜,O,X\n")
    one = tmp_path / "reviews.csv"
    R.save(R.migrate([(top, "top"), (sample, "sample")]), one)
    mk = lambda: [{"subject_code": "D1", "partner_code": "D2", "candidate": True, "reviewed": ""},  # noqa: E731
                  {"subject_code": "D1", "partner_code": "D3", "candidate": True, "reviewed": ""}]
    a, b = mk(), mk()
    E.apply_review(a, f"{top},{sample}")
    E.apply_review(b, str(one))
    assert a == b and b[1]["candidate"] is False


def test_upsert_keeps_first_judgment(tmp_path):
    rv = R.migrate([(write(tmp_path / "t.csv", "D1,D2,이부프로펜,와파린,O,\n"), "top")])
    R.upsert(rv, {"subject_code": "D2", "partner_code": "D1"}, "x", "근거 어긋남", now="2026-12-30T00:00:00")
    r = rv[R.pair_key("D1", "D2")]
    assert (r["claude"], r["review"], r["note"], r["updated_at"]) == ("O", "X", "근거 어긋남", "2026-12-30T00:00:00")
    R.upsert(rv, {"subject_code": "D9", "partner_code": "D8", "subject": "새", "partner": "쌍", "support": "2"}, "O")
    assert rv[R.pair_key("D8", "D9")]["source"] == "tool"


def cand(s, p, sup, cls=False, cand="True"):
    return {"subject_code": s, "partner_code": p, "subject": s, "partner": p, "support": str(sup), "candidate": cand,
            "is_class": "True" if cls else "False", "relation": "caution", "severity": "moderate"}


def test_screen_rows_confidence_and_filters():
    rows = A.rows_for_review([cand("A", "B", 12), cand("B", "A", 2), cand("C", "D", 1), cand("E", "C:SSRI", 30, cls=True),
                              cand("F", "G", 5, cand="False")],
                             {R.pair_key("C", "D"): {"claude": "O", "review": ""}})
    by = {(r["subject"], r["partner"]): r for r in rows}
    assert set(by) == {("A", "B"), ("C", "D"), ("E", "C:SSRI")}         # 같은 쌍은 지지 큰 행 하나, candidate만
    assert by[("A", "B")]["confidence"] == "high" and by[("C", "D")]["confidence"] == "reviewed"
    assert by[("E", "C:SSRI")]["confidence"] == "medium" and by[("C", "D")]["by"] == "Claude"
    assert [r["subject"] for r in A.filtered(rows, ["직접"], [], "미검수", "")] == ["A"]
    assert [r["subject"] for r in A.filtered(rows, [], ["medium"], "전체", "E")] == ["E"]


def test_graph_batches_split_direct_and_class():
    rv = {R.pair_key("D1", "D2"): {"subject_code": "D1", "partner_code": "D2", "claude": "O", "review": ""},
          R.pair_key("D3", "C:항응고제"): {"subject_code": "D3", "partner_code": "C:항응고제", "claude": "O", "review": "X"},
          R.pair_key("D5", "D6"): {"subject_code": "D5", "partner_code": "D6", "claude": "", "review": ""}}
    b = G.batches(rv)
    assert b[("direct", "O")] == [{"a": "D1", "b": "D2"}] and b[("class", "X")] == [{"a": "D3", "cls": "항응고제"}]
    assert not b[("direct", "X")] and not b[("class", "O")]
    assert "DELETE e" in G.Q[("class", "X")] and "confidence = 'reviewed'" in G.Q[("direct", "O")]
