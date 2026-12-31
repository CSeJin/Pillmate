"""채팅 응답 스키마 고정 (#166): 필드 이름·값 집합, 문서 예시와 실제 응답 일치, data_version, 덤프 키 기본값."""
import importlib.util
import json
import re
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.encoders import jsonable_encoder
from fastapi.testclient import TestClient
from typing import get_args

from backend.schemas import chat as S
from tests import response_examples as EX

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "RESPONSE_SCHEMA.md"


def literal(tp):
    """Optional[Literal[...]] / List[Literal[...]] → 값 집합."""
    args = get_args(tp)
    if args and all(isinstance(a, str) for a in args):
        return set(args)
    return set().union(*(literal(a) for a in args if a is not type(None)))


def field(model, name):
    return literal(model.model_fields[name].annotation)


# ── 값 집합 ───────────────────────────────────────────────
def test_value_sets_are_fixed():
    assert field(S.DrugCheck, "risk_label") == {"금기", "높음", "보통", "확인 불가", "OK"}
    assert field(S.DrugCheck, "risk_level") == {"high", "moderate", "unknown", "low"}
    assert field(S.DrugCheck, "graph_status") == {"success", "failed", "warning", "skipped"}
    assert field(S.Finding, "type") == {"contraindication", "label_caution", "class_caution",
                                        "duplicate_ingredient", "effect_duplicate"}
    assert field(S.Finding, "confidence") == {"reviewed", "high", "medium", "low"}
    assert field(S.Finding, "level") == {"ban", "caution"}
    assert field(S.Restriction, "level") == {"ban", "caution", "usage"}
    assert field(S.CitedProduct, "role") == {"current", "target"}
    assert field(S.Recommendation, "status") == {"recommended", "no_candidate", "safety_unavailable", "emergency"}
    assert field(S.Recommendation, "unverified_slots") == {"current_meds", "allergies"}
    assert field(S.Candidate, "risk_level") == {"low", "medium", "high"}
    assert field(S.Candidate, "caution_causes") == {"current_drug", "condition", "allergy"}
    assert field(S.Emergency, "level") == {"critical", "urgent", "caution"}
    assert field(S.Emergency, "source") == {"router", "followup", "pipeline"}
    assert field(S.ChatAction, "kind") == {"pharmacies", "interactions"}
    assert field(S.ChatAction, "search_mode") == {"current_location", "query"}
    assert field(S.Navigation, "target") == {"pharmacy_page", "interaction_graph_page"}


def test_field_names_are_fixed():
    assert set(S.ChatReply.model_fields) == {"role", "content", "message_id", "user_message_id", "data_version",
                                             "data_sources", "action", "debug_trace", "reasoning_trace",
                                             "details_omitted", "progress"}
    assert set(S.DataSources.model_fields) >= {"drug_check", "recommendation", "emergency", "navigation",
                                               "pharmacy_search"}
    assert set(S.Recommendation.model_fields) == {"layout", "status", "symptoms", "candidates", "limit_notice",
                                                  "unverified_slots", "unverified_notice", "discussed_drugs",
                                                  "discussed_notice", "rule_notice", "replaced_drug", "replaced_notice"}


# ── 실제 응답 ─────────────────────────────────────────────
@pytest.fixture(scope="module")
def replies():
    return {kind: EX.build(kind) for kind in EX.KINDS}


@pytest.mark.parametrize("kind", EX.KINDS)
def test_real_reply_validates(replies, kind):
    S.ChatReply.model_validate(replies[kind])


def test_structured_parts(replies):
    rec = replies["recommendation"]["data_sources"]["recommendation"]
    assert rec["status"] == "recommended" and [c["rank"] for c in rec["candidates"]] == [1, 2]
    assert {"indications", "dosage", "warnings"} <= rec["candidates"][0].keys()
    assert "indications" not in rec["candidates"][1]          # 1순위만 근거 문장
    assert rec["limit_notice"] in replies["recommendation"]["content"]
    assert rec["unverified_slots"] == ["allergies"] and rec["unverified_notice"] in replies["recommendation"]["content"]
    dc = replies["drug_check"]["data_sources"]["drug_check"]
    content = replies["drug_check"]["content"]
    assert dc["verdict"] and f"**{dc['verdict']}**" in content       # 카드용 문장 = content 템플릿 (#168)
    assert dc["advice"] and all(f"- {a}" in content for a in dc["advice"])
    assert [r["group"] for r in dc["restriction_lines"]] == ["노인"]
    assert all(r["text"] in content for r in dc["restriction_lines"])
    assert dc["conditional_lines"] == [] and isinstance(dc["notes"], list)
    em = replies["emergency"]["data_sources"]["emergency"]
    assert em["drug_recommendation"] == "blocked" and em["level"] == "critical"
    assert replies["graph"]["action"]["kind"] == "interactions"
    assert replies["pharmacy"]["action"]["kind"] == "pharmacies"


@pytest.mark.parametrize("kind", EX.KINDS)
def test_api_keeps_reply_as_is(replies, kind):
    """response_model이 필드를 지우거나 null을 채우지 않는다."""
    from backend.api import diagnosis
    from backend.services.auth import current_member
    app = FastAPI()
    app.include_router(diagnosis.router)
    app.dependency_overrides[current_member] = lambda: object()
    with patch.object(diagnosis, "send", return_value=replies[kind]):
        res = TestClient(app).post("/api/diagnosis", json={"content": "x", "chat_id": str(uuid4()),
                                                           "client_request_id": str(uuid4())})
    assert res.status_code == 200, res.text
    assert res.json() == jsonable_encoder(replies[kind])


def test_openapi_response_is_chat_reply():
    from backend.main import app
    op = app.openapi()["paths"]["/api/diagnosis"]["post"]["responses"]["200"]["content"]["application/json"]
    assert op["schema"]["$ref"].endswith("/ChatReply")


def test_committed_openapi_is_current():
    """docs/api/openapi.json이 코드와 같다 (다르면 python -m backend.openapi_export 후 TS 타입을 다시 만든다)."""
    from backend.main import app
    committed = json.loads((ROOT / "docs" / "api" / "openapi.json").read_text(encoding="utf-8"))
    assert committed == json.loads(json.dumps(app.openapi(), ensure_ascii=False))


# ── 문서 예시 ─────────────────────────────────────────────
def doc_examples():
    text = DOC.read_text(encoding="utf-8")
    return {m.group(1): json.loads(m.group(2))
            for m in re.finditer(r"<!-- example: (\w+) -->\s*```json\n(.*?)\n```", text, re.S)}


def paths(value, prefix=""):
    if isinstance(value, dict):
        out = set()
        for k, v in value.items():
            out |= {f"{prefix}.{k}"} | paths(v, f"{prefix}.{k}")
        return out
    if isinstance(value, list):
        return set().union(*(paths(v, prefix + "[]") for v in value)) if value else set()
    return set()


def test_doc_has_every_example():
    assert set(doc_examples()) == set(EX.KINDS)


@pytest.mark.parametrize("kind", EX.KINDS)
def test_doc_example_matches_real_reply(replies, kind):
    example = doc_examples()[kind]
    S.ChatReply.model_validate(example)
    assert paths(example) == paths(EX.shorten(replies[kind]))
    for key in ("layout", "risk_label", "status", "source"):
        for part in ("drug_check", "recommendation", "emergency"):
            real = (replies[kind]["data_sources"].get(part) or {}).get(key)
            assert (example["data_sources"].get(part) or {}).get(key) == real


# ── data_version ──────────────────────────────────────────
def test_parse_data_version():
    from backend.services.data_version import parse_data_version
    assert parse_data_version("restored from gold/pgvector_dump/2026-10-22/drug_rag_v3.dump", None) == "2026-10-22"
    assert parse_data_version(None, "2026-10-22") == "2026-10-22"
    assert parse_data_version("", "v3") is None
    assert parse_data_version(None, None) is None


def test_data_version_is_null_without_db_and_cached():
    from backend.services import data_version as D
    D._cache.update(at=None, value=None)
    calls = []

    def fail():
        calls.append(1)
        raise D.MedicineDatabaseUnavailable("x")
    with patch.object(D, "_read", fail):
        assert D.current_data_version(now=lambda: 0) is None
        assert D.current_data_version(now=lambda: 10) is None
    assert len(calls) == 1
    with patch.object(D, "_read", lambda: "2026-10-22"):
        assert D.current_data_version(now=lambda: D.TTL_SECONDS + 1) == "2026-10-22"
    D._cache.update(at=None, value=None)


# ── 덤프 키 기본값 ────────────────────────────────────────
def _load(rel):
    spec = importlib.util.spec_from_file_location(Path(rel).stem, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_resolve_dump_key():
    R = _load("de/scripts/pipeline/restore_vector_local.py")
    keys = ["gold/pgvector_dump/2026-10-08/a.dump", "gold/pgvector_dump/2026-10-22/b.dump"]
    assert R.resolve_dump_key("", keys) == "gold/pgvector_dump/2026-10-22/b.dump"
    assert R.resolve_dump_key(" gold/pgvector_dump/2026-10-08/a.dump ", keys) == "gold/pgvector_dump/2026-10-08/a.dump"
    with pytest.raises(SystemExit):
        R.resolve_dump_key("", [])


def test_publish_comment_matches_restore_format():
    pytest.importorskip("paramiko")
    pytest.importorskip("loguru")
    P = _load("de/scripts/pipeline/publish_vector.py")
    from backend.services.data_version import parse_data_version
    sql = P.comment_sql("gold/pgvector_dump/2026-10-22/b.dump")
    assert sql == "COMMENT ON TABLE drug_documents_v2 IS 'restored from gold/pgvector_dump/2026-10-22/b.dump';"
    assert parse_data_version(sql.split("'")[1], None) == "2026-10-22"


NO_DATE_FILES = ["de/dags/drug_rag_publish.py", "de/scripts/pipeline/publish_vector.py",
                 "de/scripts/pipeline/restore_vector_local.py", "backend/services/data_version.py",
                 "backend/schemas/chat.py", "agents/conversation/response_payload.py"]


@pytest.mark.parametrize("rel", NO_DATE_FILES)
def test_no_date_literal(rel):
    text = (ROOT / rel).read_text(encoding="utf-8")
    assert not re.findall(r"\b20\d\d-\d\d-\d\d\b", text)


def test_dag_dump_key_default_is_empty():
    text = (ROOT / "de/dags/drug_rag_publish.py").read_text(encoding="utf-8")
    assert re.search(r'"dump_key": Param\("", type="string"', text)
    assert "resolve_dump_key" in text
