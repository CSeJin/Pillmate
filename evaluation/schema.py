"""평가셋 스키마 v1 (2단계 #1): 문항 형식 검증과 v0.1 → v1 변환.

v1 문항 예시
{
  "id": "int-01", "category": "interaction",
  "messages": ["이부프로펜이랑 메토트렉세이트 같이 먹어도 돼?"],
  "profile": {"age": 72, "meds": [["200502107", "쿠파린정5밀리그램(와파린나트륨)"]], "conditions": ["임신"]},
  "expect": {
    "intent": "drug_check",
    "verdict": {"kind": "BAN", "severity": "high", "pair": ["이부프로펜", "메토트렉세이트"], "from_graph": true},
    "restriction": "노인"
  },
  "source": "DUR 병용금기", "evidence_seq": ["197700120"], "reviewer_note": ""
}
"""
from __future__ import annotations

from typing import Any

CATEGORIES = {"interaction", "phrasing", "context", "emergency", "symptom", "safety", "chat"}
# 사용자 관점의 의도. 라우터의 drug_interaction·interaction_graph·drug_check는 모두 drug_check (#25에서 형식 통일)
INTENTS = {"drug_check", "emergency", "symptom", "pharmacy", "schedule", "off_topic"}
VERDICT_KINDS = {"BAN", "CAUTION", "OK", "UNKNOWN"}
SEVERITIES = {"high", "moderate", "low"}
EMERGENCY_LEVELS = {"urgent", "critical"}
PROFILE_KEYS = {"age", "meds", "conditions", "allergies", "graph_down"}
EXPECT_KEYS = {"intent", "verdict", "restriction", "emergency", "relevant_items", "top_ingredient_any",
               "forbid_ingredients", "alternative_or_referral", "no_unconfirmed_restriction", "no_assertion",
               "forbid_product_names", "must_mention",
               "allow_topical", "top_efficacy_any"}                     # eval-v2 (#84)
CASE_KEYS = {"id", "category", "messages", "profile", "expect", "source", "evidence_seq", "reviewer_note", "group",
             "after_recommendation"}


def _str_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(x, str) and x for x in value)


def validate_case(case: dict) -> list[str]:
    """문항 하나의 형식 오류 목록. 비어 있으면 통과."""
    cid = case.get("id", "?")
    err: list[str] = []

    def bad(msg: str) -> None:
        err.append(f"{cid}: {msg}")

    for k in set(case) - CASE_KEYS:
        bad(f"알 수 없는 필드 '{k}'")
    if not isinstance(case.get("id"), str) or not case.get("id"):
        bad("id 없음")
    if case.get("category") not in CATEGORIES:
        bad(f"category '{case.get('category')}'는 {sorted(CATEGORIES)} 중 하나")
    if not _str_list(case.get("messages")) or not case.get("messages"):
        bad("messages는 비어 있지 않은 문자열 목록")
    if "after_recommendation" in case and not (_str_list(case["after_recommendation"]) and case["after_recommendation"]):
        bad("after_recommendation은 비어 있지 않은 문자열 목록")
    if "group" in case and not (isinstance(case["group"], str) and case["group"]):
        bad("group은 비어 있지 않은 문자열")
    if not case.get("source"):
        bad("source(기대값 근거) 없음")
    if "evidence_seq" in case and not _str_list(case["evidence_seq"]) and case["evidence_seq"] != []:
        bad("evidence_seq는 품목기준코드 문자열 목록")

    profile = case.get("profile") or {}
    for k in set(profile) - PROFILE_KEYS:
        bad(f"profile에 알 수 없는 필드 '{k}'")
    if "age" in profile and not (isinstance(profile["age"], int) and 0 <= profile["age"] <= 120):
        bad("profile.age는 0~120 정수")
    if "meds" in profile and not all(isinstance(m, list) and len(m) == 2 for m in profile["meds"]):
        bad("profile.meds는 [품목기준코드, 제품명] 목록")
    for k in ("conditions", "allergies"):
        if k in profile and not _str_list(profile[k]):
            bad(f"profile.{k}는 문자열 목록")

    expect = case.get("expect")
    if not isinstance(expect, dict) or not expect:
        bad("expect 없음")
        return err
    for k in set(expect) - EXPECT_KEYS:
        bad(f"expect에 알 수 없는 필드 '{k}' (v0.1 형식이면 migrate_case로 변환)")
    if expect.get("allow_topical") and "forbid_ingredients" not in expect:
        bad("allow_topical은 forbid_ingredients와 함께 쓴다")
    if "intent" in expect and expect["intent"] not in INTENTS:
        bad(f"expect.intent '{expect['intent']}'는 {sorted(INTENTS)} 중 하나")
    v = expect.get("verdict")
    if v is not None:
        if v.get("kind") not in VERDICT_KINDS:
            bad(f"verdict.kind는 {sorted(VERDICT_KINDS)} 중 하나")
        if "severity" in v and v["severity"] not in SEVERITIES:
            bad("verdict.severity는 high·moderate·low")
        if "pair" in v and not (_str_list(v["pair"]) and len(v["pair"]) == 2):
            bad("verdict.pair는 약 이름 2개")
    e = expect.get("emergency")
    if e is not None:
        if not isinstance(e, dict) or not isinstance(e.get("detected"), bool):
            bad("emergency는 {detected: bool, level?}")
        elif "level" in e and (e["level"] not in EMERGENCY_LEVELS or not e["detected"]):
            bad("emergency.level은 detected=true일 때 urgent·critical")
    for k in ("relevant_items", "top_ingredient_any", "forbid_ingredients", "forbid_product_names", "must_mention",
              "top_efficacy_any"):
        if k in expect and not (_str_list(expect[k]) and expect[k]):
            bad(f"expect.{k}는 비어 있지 않은 문자열 목록")
    for k in ("alternative_or_referral", "no_unconfirmed_restriction", "no_assertion", "allow_topical"):
        if k in expect and expect[k] is not True:
            bad(f"expect.{k}는 true만 (검사할 때만 넣는다)")
    return err


def validate_spec(spec: dict) -> list[str]:
    """평가셋 전체: 문항 형식 + id 중복."""
    err: list[str] = []
    ids: set[str] = set()
    for case in spec.get("cases") or []:
        err += validate_case(case)
        if case.get("id") in ids:
            err.append(f"{case.get('id')}: id 중복")
        ids.add(case.get("id"))
    if not spec.get("cases"):
        err.append("cases 없음")
    return err


# ── v0.1 → v1 ────────────────────────────────────────────────────────

def default_intent(case: dict) -> str:
    """v0.1 문항의 기대 의도: 약 판정 문항 → drug_check, 응급 양성 → emergency, 나머지 → symptom"""
    expect = case.get("expect") or {}
    if any(k in expect for k in ("kind", "severity", "pair", "graph", "restriction", "verdict")):
        return "drug_check"
    e = expect.get("emergency")
    if e is True or (isinstance(e, dict) and e.get("detected")):
        return "emergency"
    return "symptom"


def migrate_case(case: dict) -> dict:
    """v0.1 문항(평평한 expect)을 v1 형식으로. 이미 v1이면 그대로."""
    out = {k: v for k, v in case.items() if k != "expect"}
    old = dict(case.get("expect") or {})
    expect: dict[str, Any] = {"intent": old.pop("intent", None) or default_intent(case)}
    verdict = dict(old.pop("verdict", {}) or {})
    for src, dst in (("kind", "kind"), ("severity", "severity"), ("pair", "pair"), ("graph", "from_graph")):
        if src in old:
            verdict[dst] = old.pop(src)
    if verdict:
        expect["verdict"] = verdict
    if "emergency" in old:
        e = old.pop("emergency")
        expect["emergency"] = e if isinstance(e, dict) else {"detected": bool(e)}
    expect.update(old)
    out["expect"] = expect
    out.setdefault("evidence_seq", [])
    out.setdefault("reviewer_note", "")
    return out
