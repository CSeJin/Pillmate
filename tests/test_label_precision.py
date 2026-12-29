"""병용 관계 구간별 표본·정밀도 (#144)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "de" / "scripts" / "checks"))
import label_precision as L  # noqa: E402


def row(s, p, sup, cls=False, rel="caution", cand="True", reviewed=""):
    return {"candidate": cand, "reviewed": reviewed, "evidence": "병용 시 주의", "is_class": "True" if cls else "False",
            "subject": s, "partner": p, "subject_code": s, "partner_code": p, "relation": rel, "support": str(sup)}


def test_sample_bins_seed_and_filters():
    rows = [row(f"A{i}", f"B{i}", i % 60) for i in range(600)]
    rows += [row("B1", "A1", 1)]                                     # 같은 쌍 반대 방향 → 한 번만
    rows += [row("X", "항생제", 5, cls=True), row("Y", "항응고제", 5, cls=True, rel="consult"),
             row("Z", "항응고제", 5, cls=True), row("R", "S", 30, reviewed="O"), row("N", "M", 30, cand="False")]
    s1, s2 = L.sample(rows, {"항응고제"}), L.sample(rows, {"항응고제"})
    assert s1 == s2                                                  # 시드 고정
    assert all(r["subject"] not in ("X", "Y", "R", "N") for r in s1)  # 판정 안 쓰는 계열·consult·검수됨·candidate 아님
    assert [r["subject"] for r in s1 if r["kind"] == "계열"] == ["Z"]
    assert sum(r["bin"] == "1–2" for r in s1) == L.PER_BIN


def test_score_uses_review_over_claude_and_wilson():
    rows = [{"bin": "1–2", "claude": "O", "review": ""}] * 8 + [{"bin": "1–2", "claude": "O", "review": "X"}] * 2
    s = {x["bin"]: x for x in L.score(rows)}["1–2"]
    assert (s["ok"], s["n"], s["human"], s["changed"]) == (8, 10, 2, 2)
    lo, hi = L.wilson(8, 10)
    assert round(lo, 2) == 0.49 and round(hi, 2) == 0.94
