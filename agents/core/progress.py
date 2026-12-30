"""답변을 만드는 동안의 진행 이벤트 (#168). 채팅 화면이 "지금 무엇을 하는지" 한 줄과 진행 패널을 그린다.

- stage: 오래 걸리는 일을 시작할 때 (예: 의약품 검색, 약물 상호작용 확인, LLM 호출)
- step: Reasoning Trace 단계가 끝났을 때 (ReasoningTraceCollector.add_step)

받는 곳(sink)이 없으면 아무것도 하지 않는다. 엔진은 상담마다 별도 프로세스에서 돌고(chat_worker),
그 프로세스가 sink로 이벤트를 부모에게 보낸다. 이벤트는 표시용이며 판정에 쓰지 않는다.
"""
from __future__ import annotations

import contextvars
from contextlib import contextmanager
from typing import Any, Callable, Dict, Iterator, Optional

Sink = Callable[[Dict[str, Any]], None]
_sink: contextvars.ContextVar[Optional[Sink]] = contextvars.ContextVar("pillmate_progress_sink", default=None)

# 화면에 보이는 진행 문장 (진행형). 키는 이벤트 stage 값
STAGE_LABELS: Dict[str, str] = {
    "start": "질문을 이해하는 중",
    "llm:orchestrate_turn": "대화 내용을 분석하는 중",
    "llm:extract_symptoms": "증상을 정리하는 중",
    "llm:rag_reply": "답변을 작성하는 중",
    "llm:polish_response": "답변 문장을 다듬는 중",
    "retrieval": "의약품 정보를 찾는 중",
    "rerank": "후보 약의 안전성을 확인하는 중",
    "recommend": "추천 후보를 고르는 중",
    "interaction": "약물 상호작용·환자군 제한을 확인하는 중",
}


@contextmanager
def use_sink(sink: Optional[Sink]) -> Iterator[None]:
    token = _sink.set(sink)
    try:
        yield
    finally:
        _sink.reset(token)


def emit(event: Dict[str, Any]) -> None:
    sink = _sink.get()
    if sink is None:
        return
    try:
        sink(event)
    except Exception:   # 진행 표시는 답변을 막지 않는다
        pass


def stage(key: str) -> None:
    emit({"type": "stage", "stage": key, "label": STAGE_LABELS.get(key, "답변을 준비하는 중")})


def step_done(step: Any) -> None:
    if _sink.get() is None:
        return
    summary = str(getattr(step, "summary", "") or "")
    emit({"type": "step", "step_id": getattr(step, "step_id", ""), "agent": getattr(step, "agent", ""),
          "status": getattr(step, "status", ""), "summary": summary[:200],
          "duration_ms": int(getattr(step, "duration_ms", 0) or 0)})
