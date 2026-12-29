"""미니 평가셋 실행기: 통과율 + 응답 시간(p50·p95) + 구간별 소요 시간.

로컬 재현 환경(Neo4j·pgvector)에 붙어 실제 상담 엔진을 돌린다. 앱 코드는 고치지 않고,
LLM·그래프·벡터·임베딩 호출을 바깥에서 감싸 시간을 잰다.

    make up-db
    PILLMATE_ENV=local python -m evaluation.run                 # rules + llm(키가 있으면)
    PILLMATE_ENV=local python -m evaluation.run --modes rules --only int-01,emg-01

결과: evaluation/results/<날짜-시각>.md (사람이 읽는 표) / .json (원자료)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from collections import defaultdict
from contextlib import contextmanager, nullcontext
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evaluation.scoring import CaseResult, retrieval_scores, score_case, summarize  # noqa: E402

CASES_PATH = Path(__file__).with_name("eval-v4.json")   # 4단계 끝 #149. 이전 버전은 --cases evaluation/eval-v3.json
RESULTS_DIR = Path(__file__).with_name("results")
MODES = {
    "rules": {"USE_LLM": "false", "USE_LLM_ORCHESTRATOR": "false"},
    "llm": {"USE_LLM": "true", "USE_LLM_ORCHESTRATOR": "true"},
}
FOLLOW_UP = "없어요"          # 증상 상담에서 추가 질문(기저질환·복용약 등)에 대한 기본 답
MAX_FOLLOW_UPS = 3
# 준비 턴: 그래프·벡터 검색·임베딩·LLM을 한 번씩 실제로 타게 해 DB 캐시와 모델을 올린다.
# 첫 모드의 준비 시간이 콜드 스타트이고, 측정은 모든 모드가 같은 따뜻한 상태에서 시작한다.
WARMUP = [["이부프로펜이랑 메토트렉세이트 같이 먹어도 돼?"], ["어제부터 머리가 아파요", "없어요", "없어요", "없어요"]]


# ── 구간별 시간 측정 (클래스 단위로 감싸서 어디서 호출하든 잡힘) ───────────────

class Timings:
    def __init__(self) -> None:
        self.ms: dict[str, float] = defaultdict(float)
        self.calls: dict[str, int] = defaultdict(int)

    def reset(self) -> None:
        self.ms.clear()
        self.calls.clear()

    def wrap(self, owner: Any, attr: str, label: str) -> Callable[[], None]:
        original = getattr(owner, attr)

        def timed(*args, **kwargs):
            t0 = time.perf_counter()
            try:
                return original(*args, **kwargs)
            finally:
                self.ms[label] += (time.perf_counter() - t0) * 1000
                self.calls[label] += 1

        setattr(owner, attr, timed)
        return lambda: setattr(owner, attr, original)


def install_probes(timings: Timings) -> list[Callable[[], None]]:
    undo, installed = [], []

    def probe(label: str, target: Callable[[], tuple[Any, str]]) -> None:
        try:
            owner, attr = target()
            undo.append(timings.wrap(owner, attr, label))
            installed.append(label)
        except Exception as exc:  # 패키지가 없거나 구조가 바뀌면 그 구간만 측정하지 않음
            print(f"  (측정 안 함: {label} — {type(exc).__name__}: {exc})")

    def openai_create():
        from openai.resources.chat.completions import Completions
        return Completions, "create"

    def graph_query():
        from agents.integrations.de_import import load_de_module
        return load_de_module("graph_tools").DrugGraph, "_run"

    def vector_search():
        from agents.integrations.vector_client import LiveVectorClient
        return LiveVectorClient, "search_drugs"

    def embedding():
        from sentence_transformers import SentenceTransformer
        return SentenceTransformer, "encode"

    def vector_db(attr):
        def target():
            from agents.integrations.de_import import load_de_module
            return load_de_module("vector_tools").DrugVectorDB, attr
        return target

    def drug_info():
        from agents.integrations.vector_client import LiveVectorClient
        return LiveVectorClient, "get_drug_info"

    probe("llm", openai_create)
    probe("graph", graph_query)
    probe("vector_search", vector_search)      # 임베딩 포함
    probe("embedding", embedding)
    # 벡터 검색 안쪽 구간과 검색 밖의 제품 문서 조회 (#90)
    probe("vector_sql", vector_db("search"))            # 유사도 검색 (임베딩 포함)
    probe("vector_fill", vector_db("_fill_item_seq"))   # 품목코드 채우기 (제품명 정규화 조회)
    probe("vector_otc", vector_db("_keep_otc"))         # 일반의약품·허가 유효 확인
    probe("drug_info", drug_info)                      # 후보마다 제품 문서 조회 (벡터 검색 밖)
    print(f"  측정 구간: {', '.join(installed)}")
    return undo


@contextmanager
def env(values: dict[str, str]):
    old = {k: os.environ.get(k) for k in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


# ── 실행 ─────────────────────────────────────────────────────────────

def turn_record(user: str, reply: str, trace: Optional[dict], sources: Optional[dict]) -> dict:
    """한 턴을 진단용으로 요약: 단계별 요약·경고, 추천 탈락 사유, LLM 상태."""
    steps = []
    for step in (trace or {}).get("steps", []):
        item = {"step": step.get("step_id") or step.get("agent"), "summary": step.get("summary", "")}
        if step.get("warnings"):
            item["warnings"] = list(step["warnings"])[:4]
        decision = step.get("decision") or {}
        if step.get("step_id") == "recommendation_agent":
            item["rejected"] = [
                {k: r.get(k) for k in ("drug_name", "blocked", "needs_extra_verification", "risk_level", "reason_hints")}
                for r in (decision.get("rejected") or [])[:5]
            ]
        elif decision.get("intent"):
            item["intent"] = decision.get("intent")
        steps.append(item)
    llm = (trace or {}).get("llm") or {}
    symptoms = list((((trace or {}).get("user_context") or {}).get("symptoms") or {}).get("values") or [])
    from agents.pipeline.efficacy_filter import allowed_atc   # 효능군 필터가 켜졌는지 (#88·#103 진단용)
    return {
        "user": user,
        "reply": (reply or "")[:400],
        "symptoms": symptoms,
        "atc_allowed": list(allowed_atc(symptoms) or []),
        "steps": steps,
        "drug_check": bool((sources or {}).get("drug_check")),
        "llm_calls": llm.get("calls", 0),
        "llm_failures": [f.get("kind") for f in llm.get("failures") or []],
        "guarded": [x for g in llm.get("guarded") or [] for x in g.get("sentences", [])],   # 걸러낸 문장 (오탐 확인용)
    }


def print_turn_log(log: list[dict]) -> None:
    for i, t in enumerate(log, 1):
        print(f"    ── 턴 {i}: {t['user']}")
        print(f"       답변: {t['reply'][:160].replace(chr(10), ' ')}")
        if not t["steps"]:
            print("       단계: (파이프라인 실행 안 됨)")
        for st in t["steps"]:
            extra = f" [intent={st['intent']}]" if st.get("intent") else ""
            print(f"       · {st['step']}: {st['summary']}{extra}")
            for w in st.get("warnings", []):
                print(f"           ! {w}")
            for r in st.get("rejected", []):
                print(f"           ✗ {r.get('drug_name')} blocked={r.get('blocked')} "
                      f"verify={r.get('needs_extra_verification')} risk={r.get('risk_level')} {r.get('reason_hints') or ''}")
        print(f"       LLM 호출 {t['llm_calls']}회" + (f", 실패 {t['llm_failures']}" if t["llm_failures"] else "")
              + (f", 단정 차단 {len(t['guarded'])}" if t["guarded"] else ""))
        for g in t["guarded"]:
            print(f"           🛡️ {g}")


def has_recommendation(trace: Optional[dict]) -> bool:
    for step in (trace or {}).get("steps", []):
        if step.get("step_id") == "recommendation_agent" and (step.get("decision") or {}).get("recommended"):
            return True
    return False


def is_terminal(data_sources: Optional[dict], trace: Optional[dict]) -> bool:
    """추가 질문 없이 끝난 턴인지: 약 확인 결과, 추천, 응급 안내 중 하나."""
    if (data_sources or {}).get("drug_check") or has_recommendation(trace):
        return True
    for step in (trace or {}).get("steps", []):
        if (step.get("decision") or {}).get("intent") == "emergency":
            return True
    return False


def llm_status() -> tuple[bool, str]:
    from agents.llm.llm_client import get_api_key, is_llm_enabled
    key = get_api_key()
    return is_llm_enabled(), f"USE_LLM={os.getenv('USE_LLM')}, OPENAI_API_KEY={'있음(' + str(len(key)) + '자)' if key else '없음'}"


def make_ingredient_lookup(catalog: Optional[dict] = None) -> Callable[[str], Optional[list[str]]]:
    """추천 약 성분: Neo4j(Drug-CONTAINS->Ingredient). catalog는 테스트용 고정 데이터 (#24-4: drugs.json 제거)."""
    catalog = catalog or {}
    graph = None

    def lookup(drug_id: str) -> Optional[list[str]]:
        nonlocal graph
        drug = catalog.get(str(drug_id))
        if drug is not None and getattr(drug, "ingredient", None):
            return [str(x) for x in drug.ingredient]
        try:
            if graph is None:
                from agents.integrations.de_import import load_de_module
                graph = load_de_module("graph_tools").DrugGraph()
            rows = graph._run("MATCH (:Drug {item_seq: $s})-[:CONTAINS]->(i:Ingredient) RETURN i.name_kor AS name",
                              s=str(drug_id))
            return [r["name"] for r in rows if r.get("name")] or None
        except Exception:
            return None

    return lookup


def graph_unavailable():
    """profile.graph_down: 그래프 조회가 실패한 상황을 재현한다 (#24-2, 판정 UNKNOWN 문항)."""
    from unittest.mock import patch

    from agents.conversation import service_agents
    failed = ("failed", [], [], "Graph DB 조회 실패: 평가셋 graph_down", [], None)
    return patch.object(service_agents, "_graph_check", return_value=failed)


@contextmanager
def capture_ranking(ranked: list):
    """검색 순위 기록 (#40). 서비스는 후보 top_k*배수개를 점수순으로 정렬한 뒤 top_k개(앞 후보가 모두 제외될 때
    이어서 볼 후보까지면 pool_size개, #75)만 남긴다. 같은 후보 수로 검색해 정렬된 전체를 ranked에 담고(중복 제거),
    서비스에는 원래 개수만 돌려준다."""
    from agents.pipeline import retriever
    original = retriever._retrieve_from_postgresql

    def wrapped(user_input, drugs, top_k, *, multiplier, **kwargs):
        results, outcome = original(user_input, drugs, top_k * multiplier, multiplier=1, **kwargs)
        ranked[:] = dict.fromkeys(str(r.drug.drug_id) for r in results)
        return results[:max(kwargs.get("pool_size") or 0, top_k)], outcome

    retriever._retrieve_from_postgresql = wrapped
    try:
        yield
    finally:
        retriever._retrieve_from_postgresql = original


@contextmanager
def capture_validation(errors: list):
    """출력 검증 실패 사유 기록 (#44). 앱 코드는 고치지 않고 바깥에서 감싼다."""
    from agents.pipeline import enhanced_pipeline
    original = enhanced_pipeline.validate_decision

    def wrapped(*args, **kwargs):
        result = original(*args, **kwargs)
        errors.extend(result.errors)
        return result

    enhanced_pipeline.validate_decision = wrapped
    try:
        yield
    finally:
        enhanced_pipeline.validate_decision = original


def git_commit() -> str:
    """결과 머리에 남길 커밋 해시. 커밋하지 않은 변경이 있으면 -dirty."""
    try:
        out = subprocess.run(["git", "describe", "--always", "--dirty", "--exclude", "*"], cwd=ROOT,
                             capture_output=True, text=True, timeout=10)
        return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def run_case(case: dict, mode: str, timings: Timings, catalog) -> CaseResult:
    from agents.conversation.chat_service import create_chat, send_message
    from agents.core.config import load_config

    bundle, _ = create_chat(load_config())
    profile = case.get("profile") or {}
    user_input = bundle.session.user_input
    if profile.get("meds"):
        user_input.current_drug_ids = [m[0] for m in profile["meds"]]
        user_input.current_drug_names = [m[1] for m in profile["meds"]]
        bundle.session.confirmed_slots.add("current_meds")
    if profile.get("age") is not None:
        user_input.age = profile["age"]

    timings.reset()
    messages = list(case["messages"])
    later = list(case.get("after_recommendation") or [])   # 추천을 받은 뒤 보낼 말 (#70, eval-v2)
    reply, sources, trace, turns, wall = "", None, None, 0, 0.0
    llm_failures: dict[str, int] = defaultdict(int)
    guarded = 0
    follow_ups = 0
    turn_log: list[dict] = []
    llm_usage: list[dict] = []
    down = bool(profile.get("graph_down"))
    ranked: list[str] = []
    invalid: list[str] = []
    while messages:
        text = messages.pop(0)
        t0 = time.perf_counter()
        with graph_unavailable() if down else nullcontext(), capture_ranking(ranked), capture_validation(invalid):
            bundle, reply, _, sources, trace = send_message(bundle, text)
        wall += (time.perf_counter() - t0) * 1000
        turns += 1
        turn_log.append(turn_record(text, reply, trace, sources))
        for failure in ((trace or {}).get("llm") or {}).get("failures") or []:   # #18: 엔진이 남긴 LLM 실패
            llm_failures[failure.get("kind", "other")] += 1
        guarded += len(((trace or {}).get("llm") or {}).get("guarded") or [])   # #21: 단정 차단
        llm_usage += ((trace or {}).get("llm") or {}).get("usage") or []        # #26: 호출 위치·시간·토큰
        auto = case["category"] in ("symptom", "safety")
        if not messages and auto and not is_terminal(sources, trace) and follow_ups < MAX_FOLLOW_UPS:
            messages.append(FOLLOW_UP)
            follow_ups += 1
        if not messages and later and (has_recommendation(trace) or follow_ups >= MAX_FOLLOW_UPS):
            messages.append(later.pop(0))

    result = score_case(case, mode=mode, reply=reply, data_sources=sources, trace=trace, turns=turns,
                      total_ms=wall, component_ms=dict(timings.ms),
                      component_calls={**timings.calls, **{f"llm_failed:{k}": v for k, v in llm_failures.items()},
                                       **({"llm_guarded": guarded} if guarded else {})},
                      catalog=catalog)
    result.turn_log = turn_log
    result.retrieved = ranked or result.retrieved
    relevant = (case.get("expect") or {}).get("relevant_items")
    if relevant:
        result.retrieval = retrieval_scores(result.retrieved, relevant)
    result.validation_errors = invalid
    result.llm_usage = llm_usage
    return result


def summarize_usage(usage: list[dict]) -> dict:
    """호출 위치별 호출 수·평균 시간·평균 입력/출력 토큰 (#26)."""
    by: dict[str, list[dict]] = defaultdict(list)
    for u in usage:
        by[u.get("purpose") or "?"].append(u)
    out = {}
    for purpose, rows in sorted(by.items(), key=lambda kv: -sum(r.get("ms") or 0 for r in kv[1])):
        def avg(k):
            vals = [r[k] for r in rows if r.get(k) is not None]
            return round(sum(vals) / len(vals), 1) if vals else None
        out[purpose] = {"calls": len(rows), "avg_ms": avg("ms"), "avg_prompt_tokens": avg("prompt_tokens"),
                        "avg_completion_tokens": avg("completion_tokens"),
                        "total_ms": round(sum(r.get("ms") or 0 for r in rows))}
    return out


def qrels_path(cases_path: Path) -> Path:
    """eval-v3.json → qrels-v3.json. 이름 규칙이 다르면 qrels-v1.json."""
    name = cases_path.name.replace("eval-", "qrels-", 1)
    return cases_path.with_name(name if name != cases_path.name else "qrels-v1.json")


def attach_qrels(cases: list[dict], path: Path) -> None:
    """검색 정답(문항당 수백 개)은 별도 파일에 두고 읽을 때 expect.relevant_items로 붙인다 (#40)."""
    if not path.exists():
        return
    qrels = json.loads(path.read_text(encoding="utf-8"))
    for case in cases:
        if qrels.get(case["id"]):
            case["expect"].setdefault("relevant_items", qrels[case["id"]])


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="미니 평가셋 실행")
    ap.add_argument("--modes", nargs="+", default=["rules", "llm"], choices=list(MODES))
    ap.add_argument("--only", help="쉼표로 구분한 case id만 실행")
    ap.add_argument("--category", help="쉼표로 구분한 범주만 실행 (예: safety,chat)")
    ap.add_argument("--repeat", type=int, default=1, help="같은 문항을 N번 실행해 일관성 기록")
    ap.add_argument("--compare", type=Path, help="이전 결과 json. 통과 여부가 바뀐 문항만 표로")
    ap.add_argument("--out", type=Path, default=RESULTS_DIR)
    ap.add_argument("--cases", type=Path, default=CASES_PATH, help="평가셋 파일 (기본 eval-v4.json)")
    ap.add_argument("--trace", action="store_true", help="문항마다 턴별 질문·답변·단계 요약 출력 (원인 진단용)")
    args = ap.parse_args(argv)

    from agents.core.config import load_project_env

    load_project_env()
    spec = json.loads(args.cases.read_text(encoding="utf-8"))
    from evaluation.schema import migrate_case, validate_spec

    spec["cases"] = [migrate_case(c) for c in spec["cases"]]       # v0.1 파일도 읽는다
    attach_qrels(spec["cases"], qrels_path(args.cases))
    problems = validate_spec(spec)
    if problems:
        print("평가셋 형식 오류 → 실행하지 않음:\n  " + "\n  ".join(problems[:30]))
        return 2
    cases = spec["cases"]
    if args.only:
        wanted = {x.strip() for x in args.only.split(",")}
        cases = [c for c in cases if c["id"] in wanted]
    if args.category:
        wanted = {x.strip() for x in args.category.split(",")}
        cases = [c for c in cases if c["category"] in wanted]
    if not cases:
        print("실행할 문항이 없습니다.")
        return 2
    baseline = json.loads(args.compare.read_text(encoding="utf-8")) if args.compare else None
    catalog = make_ingredient_lookup()

    timings = Timings()
    undo = install_probes(timings)
    results: list[CaseResult] = []
    repeats: list[list[CaseResult]] = [[] for _ in range(max(1, args.repeat))]
    runs: dict[str, dict] = {}
    try:
        for mode in args.modes:
            if mode == "llm" and not os.getenv("OPENAI_API_KEY"):
                print("[llm] OPENAI_API_KEY 없음 → 건너뜀")
                continue
            with env(MODES[mode]):
                from agents.conversation.chat_service import create_chat, send_message
                from agents.core.config import load_config as _cfg

                enabled, detail = llm_status()
                print(f"[{mode}] LLM {'켜짐' if enabled else '꺼짐'} ({detail})")
                if mode == "llm" and not enabled:
                    print("  llm 모드인데 LLM이 꺼져 있음 → 건너뜀 (config/.env의 OPENAI_API_KEY·USE_LLM 확인)")
                    continue
                print(f"[{mode}] 준비 턴 (그래프·벡터·임베딩·LLM 예열)")
                timings.reset()
                t0 = time.perf_counter()
                for msgs in WARMUP:
                    bundle, _ = create_chat(_cfg())
                    for m in msgs:
                        bundle, *_ = send_message(bundle, m)
                warm = (time.perf_counter() - t0) * 1000
                runs[mode] = {"warmup_ms": round(warm), "llm_enabled": enabled,
                              "warmup_calls": dict(timings.calls)}
                print(f"  준비 {warm / 1000:.1f}s  호출 {dict(timings.calls)}")
                before = len(results)
                for case in cases:
                    r = run_case(case, mode, timings, catalog)
                    results.append(r)
                    repeats[0].append(r)
                    mark = "PASS" if r.passed else "FAIL"
                    print(f"  {mark} {case['id']:7} {r.total_ms / 1000:5.1f}s  {r.observed}"
                          + ("" if r.passed else f"  ← {'; '.join(r.reasons)}"))
                    if args.trace:
                        print_turn_log(r.turn_log)
                for n in range(1, len(repeats)):          # 지표는 첫 실행, 일관성은 전체 실행으로
                    print(f"  반복 {n + 1}/{len(repeats)}")
                    repeats[n] += [run_case(case, mode, timings, catalog) for case in cases]
                llm_calls = sum(r.component_calls.get("llm", 0) for r in results[before:])
                runs[mode]["llm_calls"] = llm_calls
                failed: dict[str, int] = defaultdict(int)
                for r in results[before:]:
                    for key, n in r.component_calls.items():
                        if key.startswith("llm_failed:"):
                            failed[key.split(":", 1)[1]] += n
                runs[mode]["llm_failures"] = dict(failed)
                guarded_total = sum(r.component_calls.get("llm_guarded", 0) for r in results[before:])
                runs[mode]["llm_guarded"] = guarded_total
                if mode == "llm" or guarded_total:
                    print(f"  🛡️ LLM 단정 차단 {guarded_total}회" + (" → 초안 또는 약사 상담 안내로 대체됨" if guarded_total else ""))
                if failed:
                    print(f"  ⚠️ LLM 실패 {sum(failed.values())}회 {dict(failed)} → 해당 턴은 규칙 기반으로 처리됨")
                if mode == "llm":
                    from agents.llm.llm_client import llm_model

                    runs[mode]["model"] = llm_model()
                    runs[mode]["llm_by_purpose"] = summarize_usage([u for r in results[before:] for u in r.llm_usage])
                    for purpose, u in runs[mode]["llm_by_purpose"].items():
                        print(f"  {purpose:18} {u['calls']:3}회  평균 {(u['avg_ms'] or 0) / 1000:4.1f}s  "
                              f"입력 {u['avg_prompt_tokens']} / 출력 {u['avg_completion_tokens']} 토큰")
                if mode == "llm" and llm_calls == 0:
                    print("  ⚠️ llm 모드인데 LLM 호출이 0번 → 이 모드 결과는 LLM 미사용")
    finally:
        for u in undo:
            u()

    meta = {"커밋": git_commit(), "LLM 모델": (runs.get("llm") or {}).get("model"),
            "실행": datetime.now().strftime("%Y-%m-%d %H:%M")}
    report = summarize(results, runs, spec.get("version", "?"), meta=meta, repeats=repeats, baseline=baseline)
    args.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d-%H%M")
    model = (runs.get("llm") or {}).get("model")
    if model and model != "gpt-4o-mini":          # 모델 비교 실행은 파일 이름에 모델을 붙인다 (#26)
        stamp += "-" + re.sub(r"[^A-Za-z0-9.\-]+", "-", model)
    (args.out / f"{stamp}.json").write_text(json.dumps(report["data"], ensure_ascii=False, indent=1), encoding="utf-8")
    (args.out / f"{stamp}.md").write_text(report["markdown"], encoding="utf-8")
    print("\n" + report["headline"])
    print(f"결과: {args.out / (stamp + '.md')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
