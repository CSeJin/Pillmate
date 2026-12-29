"""INTERACTS_CAUTION (허가정보 병용 주의) 적재·조회 테스트 — S3·Neo4j 없이 실행

  python -m pytest test_label_caution_graph.py -q      (de/scripts 에서)

Cypher 자체는 실제 Neo4j에서만 검증됨 → 적재 후 load_graph.py verify 로그의 '샘플 이부프로펜–와파린' 줄로 확인
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import graph_tools  # noqa: E402
import load_graph  # noqa: E402

DATE = "2026-10-22"
FOLDER = f"silver/label_interactions/{DATE}"


def _doc(subj, partner, relation="caution", severity="high", support=112, reviewed="O", candidate=True,
         evidence="쿠마린계 항응혈제(와파린 등) 병용 시 출혈 위험", subject_name="이부프로펜"):
    return {"metadata": {"subject_code": subj, "partner_code": partner, "relation": relation, "severity": severity,
                         "support": support, "reviewed": reviewed, "candidate": candidate, "effects": "출혈, 작용 증강",
                         "evidence": evidence, "subject": subject_name, "item_seqs": ["197700120"],
                         "rule_version": "label-rules-v2"}}


def _fake_s3(monkeypatch, docs, extra_batch=None):
    files = {f"{FOLDER}/_manifest.json": {"batches": ["batch_0000.json"], "count": len(docs), "rule_version": "v2"},
             f"{FOLDER}/batch_0000.json": {"items": docs}}
    if extra_batch is not None:                       # manifest에 없는 남은 batch (이전 실행 잔여물)
        files[f"{FOLDER}/batch_0001.json"] = {"items": extra_batch}
    monkeypatch.setattr(load_graph, "list_keys", lambda prefix: [k for k in files if k.startswith(prefix)])
    monkeypatch.setattr(load_graph, "download_json", lambda k: files.get(k))


def test_rows_merge_directions_and_ignore_unlisted_batches(monkeypatch):
    docs = [
        _doc("D_IBU", "D_WAR"),                                                         # 이부프로펜 문서 기준
        _doc("D_WAR", "D_IBU", severity="moderate", support=30, reviewed="", subject_name="와파린나트륨",
             evidence="비스테로이드성 소염진통제와 병용 시 출혈 경향 증가"),          # 와파린 문서 기준 (같은 쌍)
        _doc("D_IBU", "D_X", candidate=False),                                          # 검수 X → 제외
    ]
    _fake_s3(monkeypatch, docs, extra_batch=[_doc("D_IBU", "D_STALE")])
    rows = load_graph.label_caution_rows()
    assert len(rows) == 1                                   # 방향 합침 + candidate False 제외 + manifest 밖 batch 무시
    r = rows[0]
    assert (r["lo"], r["hi"]) == ("D_IBU", "D_WAR")
    assert (r["severity"], r["support"], r["reviewed"]) == ("high", 112, True)
    assert r["evidence_from"] == ["이부프로펜", "와파린나트륨"] and len(r["evidence"]) == 2
    assert r["relations"] == ["caution"]


def test_evidence_picked_by_rank_across_directions(monkeypatch):
    # 아세클로페낙 문서에는 주장 없는 문장뿐 → 아스피린 문서의 주의 문장을 앞에 (#139)
    no_claim = "아스피린과의 병용이 … 위험을 감소시킬 수 있다는 일관된 증거는 없다."
    docs = [_doc("D_ACE", "D_ASA", support=149, evidence=no_claim, subject_name="아세클로페낙"),
            _doc("D_ASA", "D_ACE", support=20, evidence="NSAIDs와 병용 시 위장관계 출혈 위험이 증가할 수 있다.",
                 subject_name="아스피린"),
            _doc("D_ASA", "D_ACE", relation="contra", support=5, evidence="NSAIDs를 투여 중인 환자", subject_name="아스피린")]
    for d, rank in zip(docs, (64, 250, 8)):
        d["metadata"]["evidence_rank"] = rank
    _fake_s3(monkeypatch, docs)
    r = load_graph.label_caution_rows()[0]
    assert r["evidence_from"] == ["아스피린", "아세클로페낙"] and "출혈" in r["evidence"][0]   # 순위 250 → 64 (8은 빠짐)
    for d in docs:                                        # 순위 없는 옛 silver: 읽은 순서 앞의 2개
        d["metadata"].pop("evidence_rank")
    assert load_graph.label_caution_rows()[0]["evidence"][0] == no_claim


def test_no_manifest_returns_empty(monkeypatch):
    monkeypatch.setattr(load_graph, "list_keys", lambda prefix: [f"{FOLDER}/batch_0000.json"])
    assert load_graph.label_caution_rows() == []


def test_query_skips_pairs_with_dur_edge():
    q = load_graph.Q["label_caution"]
    assert "NOT (a)-[:CONTRAINDICATED_WITH]-(b)" in q and "INTERACTS_CAUTION" in q
    order = load_graph.LOAD_ORDER
    assert order.index("pairs") < order.index("label_caution")      # DUR 간선 뒤에 적재해야 DUR 쌍을 뺄 수 있음
    assert order.index("drug_classes") < order.index("member_of") < order.index("label_class")


# ── 약효 계열 (#142) ─────────────────────────────
def test_class_rows_split_from_pairs(monkeypatch):
    docs = [_doc("D_IBU", "D_WAR"),
            _doc("D_IBU", "C:항응고제", evidence="항응고제와 병용 시 출혈 위험이 증가한다."),
            _doc("D_IBU", "C:항응고제", relation="consult", severity="moderate", support=20),
            _doc("D_APAP", "C:NSAIDs", relation="caution", severity="moderate", candidate=False)]
    docs[1]["metadata"]["exclude_codes"] = ["D_ASA"]
    _fake_s3(monkeypatch, docs)
    pairs = load_graph.label_caution_rows()
    assert [(r["lo"], r["hi"]) for r in pairs] == [("D_IBU", "D_WAR")]          # 계열 행은 성분 쌍에 섞이지 않음
    cls = load_graph.label_class_rows()
    assert len(cls) == 1
    r = cls[0]
    assert (r["code"], r["cls"], r["relations"], r["severity"], r["exclude"]) == \
        ("D_IBU", "항응고제", ["caution", "consult"], "high", ["D_ASA"])
    assert r["support"] == 112 and r["evidence"][0].startswith("항응고제")


def test_drug_class_rows_from_silver(monkeypatch):
    files = {"silver/drug_classes/2026-12-29/drug_classes.json": {"items": [
        {"name": "항응고제", "aliases": ["항응고제"], "atc": ["B01AA"], "basis": "B01AA",
         "members": [{"code": "D_WAR", "name": "와파린", "atc": "B01AA03", "by": "atc"}]}]}}
    monkeypatch.setattr(load_graph, "list_keys", lambda prefix: [k for k in files if k.startswith(prefix)])
    monkeypatch.setattr(load_graph, "download_json", lambda k: files.get(k))
    nodes, members = load_graph.drug_class_rows()
    assert nodes[0]["name"] == "항응고제" and nodes[0]["n_members"] == 1
    assert members == [{"code": "D_WAR", "cls": "항응고제", "atc": "B01AA03", "by": "atc"}]
    assert "MERGE (i)-[e:INTERACTS_CAUTION_CLASS]->(c)" in load_graph.Q["label_class"]


# ── graph_tools 조회 ─────────────────────────────
IBU = {"item_seq": "197700120", "name": "부루펜정200밀리그램", "etc_otc": "일반의약품",
       "ingredients": [{"code": "D_IBU", "name": "이부프로펜", "in_dur": True, "has_limit": True}]}
WAR = {"item_seq": "198700001", "name": "쿠파린정2밀리그램", "etc_otc": "전문의약품",
       "ingredients": [{"code": "D_WAR", "name": "와파린나트륨", "in_dur": True, "has_limit": False}]}
LABEL_ROW = {"type": "label_caution", "current_seq": WAR["item_seq"], "current_drug": WAR["name"],
             "current_code": "D_WAR", "current_ingredient": "와파린나트륨", "candidate_code": "D_IBU",
             "candidate_ingredient": "이부프로펜", "reason": "병용 시 중증 위장관계 출혈 위험", "reasons": [],
             "effects": ["출혈"], "severity": "high", "reviewed": True, "support": 112,
             "evidence_from": ["이부프로펜"], "source": load_graph.LABEL_SOURCE, "source_url": None}
PAIR_ROW = {"a_seq": IBU["item_seq"], "a_drug": IBU["name"], "a_code": "D_IBU", "a_ingredient": "이부프로펜",
            "b_seq": WAR["item_seq"], "b_drug": WAR["name"], "b_code": "D_WAR", "b_ingredient": "와파린나트륨",
            "reason": "병용 시 중증 위장관계 출혈 위험", "effects": ["출혈", "작용 증강"], "severity": "high",
            "reviewed": True, "source": load_graph.LABEL_SOURCE, "source_url": None}


def _fake_graph(monkeypatch):
    g = graph_tools.DrugGraph.__new__(graph_tools.DrugGraph)

    def run(query, **params):
        if query is graph_tools.Q_LABEL_CAUTION:
            return [dict(LABEL_ROW)]
        if query is graph_tools.Q_PAIR_LABEL:
            return [dict(PAIR_ROW)]
        if query is graph_tools.Q_SUB_DRUGS:
            return [d for d in (IBU, WAR) if d["item_seq"] in params["seqs"]]
        return []
    monkeypatch.setattr(g, "_run", run, raising=False)
    return g


def test_check_interactions_returns_label_caution(monkeypatch):
    f = _fake_graph(monkeypatch).check_interactions([WAR["item_seq"]], IBU["item_seq"])
    assert [x["type"] for x in f] == ["label_caution"]
    assert (f[0]["level"], f[0]["severity"], f[0]["message"]) == ("caution", "high", "병용 시 중증 위장관계 출혈 위험")


def test_check_current_and_subgraph_include_caution(monkeypatch):
    g = _fake_graph(monkeypatch)
    cur = g.check_current([IBU["item_seq"], WAR["item_seq"]])
    assert [w["type"] for w in cur] == ["current_label_caution"] and cur[0]["level"] == "caution"
    sub = g.get_subgraph([WAR["item_seq"]], candidate=IBU["item_seq"])
    edge = [e for e in sub["edges"] if e["type"] == "INTERACTS_CAUTION"]
    assert len(edge) == 1 and edge[0]["label"] == "출혈, 작용 증강" and edge[0]["severity"] == "high"
    assert all("caution" in n["issues"] for n in sub["nodes"] if n["type"] == "Ingredient")


def test_confidence_from_precision_table():
    c = load_graph.confidence
    assert c(112, True) == "reviewed" and c(10, False) == "high" and c(3, False) == "medium"
    assert c(2, False) == "low" and c(0, False) == "low" and c(1, False, is_class=True) == "medium"
