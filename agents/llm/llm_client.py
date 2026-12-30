"""OpenAI 기반 대화 보조 (증상 추출·응답 자연화)."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional

from agents.core import progress
from agents.core.config import load_project_env
from agents.llm.prompts import CONVERSATION_SYSTEM_PROMPT

load_project_env()


def get_api_key() -> str:
    return (os.getenv("OPENAI_API_KEY") or "").strip()


def is_llm_enabled() -> bool:
    flag = os.getenv("USE_LLM", "true").lower() in {"1", "true", "yes"}
    return flag and bool(get_api_key())


def _client():
    from openai import OpenAI
    return OpenAI(api_key=get_api_key())


# ── LLM 호출 기록 ─────────────────────────────────────────────
# LLM이 실패하면 엔진은 규칙 기반으로 넘어간다. 그 자체는 의도된 동작이지만, 예전에는 아무 기록도
# 남지 않아 키 만료·한도 초과·인증서 설정 오류가 나도 품질만 조용히 떨어졌다 (#18).
# 호출은 모두 chat_completion()을 거치고, 실패는 종류별로 로그와 턴 기록(trace["llm"])에 남긴다.

log = logging.getLogger("pillmate.llm")

DEFAULT_MODEL = "gpt-4o-mini"


def llm_model() -> str:
    """사용할 모델 이름. 환경변수 OPENAI_MODEL 하나로 바꾼다 (#26, 기본 gpt-4o-mini)."""
    return (os.getenv("OPENAI_MODEL") or DEFAULT_MODEL).strip()
_turn = threading.local()

FAILURE_KINDS = {
    "config": "설정 오류 (키·인증서·패키지)",
    "auth": "인증 실패 (키가 틀렸거나 만료)",
    "quota": "사용 한도·크레딧 부족",
    "rate_limit": "요청 속도 제한",
    "timeout": "응답 시간 초과",
    "connection": "연결 실패",
    "model": "모델 없음",
    "parse": "응답 형식 오류",
    "other": "기타 오류",
}


def classify_llm_error(exc: BaseException) -> str:
    """OpenAI 예외를 종류로 나눈다. openai 패키지 버전에 덜 묶이도록 클래스 이름으로 본다."""
    names = {cls.__name__ for cls in type(exc).__mro__}
    text = str(exc)
    if names & {"AuthenticationError", "PermissionDeniedError"}:
        return "auth"
    if "RateLimitError" in names:
        return "quota" if "insufficient_quota" in text else "rate_limit"
    if "APITimeoutError" in names or isinstance(exc, TimeoutError):
        return "timeout"
    if "APIConnectionError" in names:
        return "connection"
    if "NotFoundError" in names or ("BadRequestError" in names and ("unsupported" in text or "model" in text)):
        return "model"           # 없는 모델, 모델이 지원하지 않는 파라미터 (#26: temperature 등)
    if isinstance(exc, (json.JSONDecodeError, KeyError, ValueError, TypeError, AttributeError, IndexError)):
        return "parse"
    if "OpenAIError" in names or isinstance(exc, (OSError, ImportError)):
        return "config"
    return "other"


def begin_turn() -> None:
    """대화 한 턴의 LLM 호출 기록을 새로 시작한다."""
    _turn.events = []
    _turn.guarded = []


def _record(event: Dict[str, Any]) -> None:
    events = getattr(_turn, "events", None)
    if events is not None:
        events.append(event)


def report_llm_failure(purpose: str, failure, detail: str = "") -> None:
    """LLM 실패를 로그와 턴 기록에 남긴다. failure: 예외 또는 종류 문자열."""
    if isinstance(failure, BaseException):
        kind, detail = classify_llm_error(failure), detail or f"{type(failure).__name__}: {failure}"
    else:
        kind = str(failure)
    log.warning("LLM 호출 실패 → 규칙 기반으로 대체: purpose=%s kind=%s (%s) %s",
                purpose, kind, FAILURE_KINDS.get(kind, kind), detail[:300])
    _record({"purpose": purpose, "ok": False, "kind": kind, "detail": detail[:200]})


def note_exception(purpose: str, exc: BaseException) -> None:
    """호출부의 except에서 부른다. chat_completion에서 이미 기록한 예외는 다시 기록하지 않는다."""
    if not getattr(exc, "_llm_reported", False):
        report_llm_failure(purpose, exc)


# 모델별로 지원하지 않는 파라미터 (#26). 추론 모델(gpt-5 이후, o 계열)은 temperature 기본값(1)만 받는다
_UNSUPPORTED: Dict[str, set] = {}
_REASONING_PREFIX = ("gpt-5", "gpt-6", "o1", "o3", "o4")


def _adapt_params(kwargs: Dict[str, Any]) -> None:
    model = kwargs.get("model") or ""
    drop = set(_UNSUPPORTED.get(model, set()))
    if model.startswith(_REASONING_PREFIX):
        drop.add("temperature")
        effort = os.getenv("OPENAI_REASONING_EFFORT", "").strip()   # 예: low, minimal — 지연을 줄이고 싶을 때
        if effort and "reasoning_effort" not in kwargs:
            kwargs["reasoning_effort"] = effort
    for key in drop:
        kwargs.pop(key, None)


def _unsupported_param(exc: BaseException) -> Optional[str]:
    """400 'unsupported_value'/'unsupported_parameter' 오류에서 파라미터 이름을 꺼낸다."""
    body = getattr(exc, "body", None)
    err = body.get("error", body) if isinstance(body, dict) else {}
    param = (err or {}).get("param") if isinstance(err, dict) else None
    if param and "unsupported" in str(exc):
        return str(param)
    m = re.search(r"'param':\s*'(\w+)'.*unsupported", str(exc))
    return m.group(1) if m else None


def chat_completion(purpose: str, **kwargs):
    """OpenAI chat.completions.create 공용 호출. 성공·실패를 기록하고, 실패는 다시 던진다."""
    kwargs["model"] = kwargs.get("model") or llm_model()
    _adapt_params(kwargs)
    progress.stage(f"llm:{purpose}")   # 채팅 화면 진행 표시 (#168)
    t0 = time.perf_counter()
    try:
        try:
            response = _client().chat.completions.create(**kwargs)
        except Exception as exc:
            param = _unsupported_param(exc)
            if not param or param not in kwargs:
                raise
            # 모델이 지원하지 않는 파라미터는 빼고 한 번 다시 보낸다. 같은 모델의 다음 호출부터는 처음부터 뺀다
            _UNSUPPORTED.setdefault(kwargs["model"], set()).add(param)
            log.info("모델 %s는 %s를 지원하지 않아 빼고 다시 호출", kwargs["model"], param)
            kwargs.pop(param, None)
            response = _client().chat.completions.create(**kwargs)
    except Exception as exc:
        report_llm_failure(purpose, exc)
        try:
            exc._llm_reported = True
        except Exception:
            pass
        raise
    usage = getattr(response, "usage", None)
    _record({
        "purpose": purpose, "ok": True, "model": kwargs["model"],
        "ms": round((time.perf_counter() - t0) * 1000, 1),                     # 호출별 시간·토큰 (#26)
        "prompt_tokens": getattr(usage, "prompt_tokens", None),
        "completion_tokens": getattr(usage, "completion_tokens", None),
    })
    return response


def note_guard(purpose: str, sentences: List[str]) -> None:
    """LLM 답변에서 복용 가능 단정 문장을 걸러냈음을 로그와 턴 기록에 남긴다 (#21)."""
    log.warning("LLM 단정 차단 [%s]: %s", purpose, " / ".join(sentences)[:300])
    guarded = getattr(_turn, "guarded", None)
    if guarded is not None:
        guarded.append({"purpose": purpose, "sentences": list(sentences)})


def turn_summary() -> Dict[str, Any]:
    """이번 턴의 LLM 상태: 켜짐 여부, 호출 수, 실패 목록 (reasoning trace의 "llm")."""
    events = list(getattr(_turn, "events", None) or [])
    failures = [e for e in events if not e.get("ok")]
    return {
        "enabled": is_llm_enabled(),
        "calls": len(events),
        "failures": failures,
        "fallback_to_rules": bool(failures),
        "usage": [{k: e.get(k) for k in ("purpose", "model", "ms", "prompt_tokens", "completion_tokens")}
                  for e in events if e.get("ok")],
        "guarded": list(getattr(_turn, "guarded", None) or []),
    }


def llm_startup_check() -> Dict[str, Any]:
    """기동 시 LLM 설정 점검 (비용이 드는 실제 API 호출은 하지 않음).
    클라이언트를 만들어 보는 것만으로 키 누락·인증서 경로 오류(SSL_CERT_FILE) 같은 설정 문제가 드러난다."""
    if os.getenv("USE_LLM", "true").lower() not in {"1", "true", "yes"}:
        return {"enabled": False, "reason": "USE_LLM=false (규칙 기반으로 동작)"}
    if not get_api_key():
        return {"enabled": False, "reason": "OPENAI_API_KEY 없음 (규칙 기반으로 동작)"}
    try:
        _client()
    except Exception as exc:
        kind = classify_llm_error(exc)
        return {"enabled": False, "kind": kind,
                "reason": f"{FAILURE_KINDS.get(kind, kind)}: {type(exc).__name__}: {exc}"[:300]}
    return {"enabled": True, "reason": f"클라이언트 생성 확인, 모델 {llm_model()}", "model": llm_model()}


def log_llm_startup_check() -> Dict[str, Any]:
    status = llm_startup_check()
    if status["enabled"]:
        log.info("LLM 사용 가능: %s", status["reason"])
    elif status.get("kind"):
        log.error("LLM을 쓸 수 없음 → 모든 상담이 규칙 기반으로 동작: %s", status["reason"])
    else:
        log.info("LLM 꺼짐: %s", status["reason"])
    return status


def extract_symptoms_llm(
    message: str,
    known_symptoms: List[str],
    *,
    model: Optional[str] = None,
) -> Optional[List[str]]:
    if not is_llm_enabled():
        return None

    sample = ", ".join(sorted(set(known_symptoms))[:80])
    prompt = (
        "사용자 문장에서 현재 불편한 의학 증상만 추출하세요. "
        "가능하면 아래 목록에 있는 이름을 우선 사용하세요. "
        "해당 없으면 빈 배열을 반환하세요.\n"
        f"후보 예시: {sample}\n"
        f"사용자: {message}\n"
        'JSON만 출력: {"symptoms":["..."]}'
    )
    try:
        resp = chat_completion(
            "extract_symptoms",
            model=model,
            temperature=0,
            messages=[
                {"role": "system", "content": CONVERSATION_SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
        )
        text = (resp.choices[0].message.content or "").strip()
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            report_llm_failure("extract_symptoms", "parse", "응답에 JSON 없음")
            return None
        data = json.loads(match.group())
        symptoms = data.get("symptoms") or []
        return [s.strip() for s in symptoms if isinstance(s, str) and s.strip()]
    except Exception as exc:
        note_exception("extract_symptoms", exc)
        return None


def polish_response_llm(
    draft: str,
    user_message: str,
    *,
    model: Optional[str] = None,
) -> Optional[str]:
    if not is_llm_enabled():
        return None

    prompt = (
        "아래는 의약품 복약 상담 챗봇의 초안입니다. "
        "ChatGPT처럼 자연스럽고 따뜻한 한국어로 다듬어 주세요.\n"
        "규칙:\n"
        "- 약 이름, 적응증, 복용법, 주의사항 숫자/사실은 초안과 동일하게 유지\n"
        "- 새로운 약이나 의학 사실을 추가하지 말 것\n"
        "- 2~4문단, 과도하게 길지 않게\n"
        f"사용자 최근 발화: {user_message}\n\n"
        f"초안:\n{draft}"
    )
    try:
        resp = chat_completion(
            "polish_response",
            model=model,
            temperature=0.4,
            messages=[
                {"role": "system", "content": CONVERSATION_SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
        )
        text = (resp.choices[0].message.content or "").strip()
        return text or None
    except Exception as exc:
        note_exception("polish_response", exc)
        return None
