"""계열 경유 병용 주의 (#143): 직접 관계가 없을 때 계열 경고로 CAUTION, 근거는 '계열 경고 (…)'로 구분. DB 미접속."""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "de" / "scripts"))
import graph_tools  # noqa: E402

import agents.safety.contraindication as C  # noqa: E402
from agents.core.models import Drug, UserInput  # noqa: E402
from agents.integrations.types import AssessOutcome, DataBackend  # noqa: E402

FLU = {"item_seq": "S1", "name": "푸로작캡슐", "etc_otc": "전문의약품",
       "ingredients": [{"code": "D_FLX", "name": "플루옥세틴", "in_dur": True, "has_limit": False}]}
SUMA = {"item_seq": "S2", "name": "이미그란정", "etc_otc": "일반의약품",
        "ingredients": [{"code": "D_SUM", "name": "수마트립탄", "in_dur": True, "has_limit": False}]}


def class_row(cls="SSRI", severity="moderate", written_by="candidate", writer="수마트립탄"):
    return {"type": "class_caution", "current_seq": "S1", "current_drug": FLU["name"], "current_code": "D_FLX",
            "current_ingredient": "플루옥세틴", "candidate_code": "D_SUM", "candidate_ingredient": "수마트립탄",
            "drug_class": cls, "written_by": written_by, "evidence_from": writer,
            "reason": "SSRI와 병용 시 세로토닌 증후군이 보고되었다.", "reasons": [], "effects": ["세로토닌 증후군"],
            "severity": severity, "reviewed": False, "support": 12, "evidence_seq": "S9",
            "source": "식약처 의약품 제품 허가정보 사용상의 주의사항", "source_url": None}


def fake_graph(monkeypatch, class_rows):
    g = graph_tools.DrugGraph.__new__(graph_tools.DrugGraph)

    def run(query, **params):
        if query is graph_tools.Q_CLASS_CAUTION:
            return [dict(r) for r in class_rows]
        if query is graph_tools.Q_SUB_DRUGS:
            return [d for d in (FLU, SUMA, {"item_seq": "S9", "name": "이미그란정50mg", "ingredients": []})
                    if d["item_seq"] in params["seqs"]]
        return []
    monkeypatch.setattr(g, "_run", run, raising=False)
    return g


def test_class_message_names_class_and_document():
    msg = graph_tools.class_message({**class_row(), "drug_classes": ["SSRI", "항우울제"]})
    assert msg.startswith("계열 경고 (SSRI·항우울제 — 수마트립탄 허가정보): ") and "세로토닌" in msg


def test_check_interactions_adds_class_caution(monkeypatch):
    g = fake_graph(monkeypatch, [class_row()])
    rows = g.check_interactions(["S1"], "S2")
    assert [r["type"] for r in rows] == ["class_caution"]
    r = rows[0]
    assert r["level"] == "caution" and r["message"].startswith("계열 경고 (SSRI")
    assert r["evidence_product"] == "이미그란정50mg"


def test_same_pair_through_two_classes_is_one_row_with_higher_severity(monkeypatch):
    g = fake_graph(monkeypatch, [class_row("SNRI"), class_row("SSRI", severity="high")])
    rows = g.check_interactions(["S1"], "S2")
    assert len(rows) == 1 and rows[0]["severity"] == "high" and set(rows[0]["drug_classes"]) == {"SNRI", "SSRI"}


def test_class_query_rules():
    q = graph_tools.Q_CLASS_CAUTION
    assert "NOT (ci)-[:CONTRAINDICATED_WITH|INTERACTS_CAUTION]-(ki)" in q        # 직접 관계가 있으면 계열 경유 안 씀
    assert "coalesce(c.judge, true)" in q                                          # 넓은 계열 제외
    assert "x <> 'consult'" in q                                                   # 상의 권고 목록만인 관계 제외
    assert "coalesce(e.exclude, [])" in q                                          # '(… 제외)' 성분


def drug(seq, name, ingredients):
    return Drug(drug_id=seq, name_ko=name, name_en=None, ingredient=list(ingredients), indications="편두통",
                dosage="1회 1정", warnings="", category=None, updated_date=None,
                combination_contraindication=[], parent_text="")


def test_high_class_caution_is_not_excluded_but_direct_high_is(monkeypatch):
    cand = drug("S2", "이미그란정", ["수마트립탄"])
    user = UserInput(symptoms=["편두통"], current_drug_names=["푸로작"])
    graph = SimpleNamespace(backend=DataBackend.NEO4J)
    for ftype, blocked in (("class_caution", False), ("label_caution", True)):
        out = AssessOutcome(ok=True, attempted_neo4j=True, backend=DataBackend.NEO4J,
                            payload={"verdict": "CAUTION",
                                     "findings": [{"type": ftype, "level": "caution", "severity": "high", "message": "주의"}]})
        monkeypatch.setattr(C, "run_neo4j_assess", lambda *a, _o=out, **k: _o)
        check = C.check_drug_contraindication(user, cand, [cand], graph_client=graph)
        assert check.blocked is blocked, ftype


def test_judge_flag_in_class_dictionary():
    import json
    d = json.loads((Path(__file__).resolve().parents[1] / "data" / "drug_classes.json").read_text(encoding="utf-8"))
    judge = {c["name"]: c["judge"] for c in d["classes"]}
    assert judge["항응고제"] and judge["SSRI"] and judge["NSAIDs"] and judge["MAO 억제제"]
    assert not judge["항생제"] and not judge["항암제"] and not judge["혈압강하제"]
