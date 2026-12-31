"""추천 답변·카드의 **주의** 문장 (#173).

전에는 e약은요 주의사항 뒤에 허가정보 주의사항 원문 전체가 붙어(최대 4,000자) 중간에 잘렸다.
→ e약은요 요약 + 허가정보에서 사용자 프로필(나이·임신·기저질환·복용약)과 관련된 항목만 항목 단위로.
판정·안전 검사는 Drug.warnings 원문을 그대로 쓴다. 이 모듈은 표시용이다.
"""
from __future__ import annotations

import re
from typing import List, Optional, Tuple

EASY_LIMIT = 600        # e약은요 요약 길이 (문장 경계에서 자름)
MAX_CLAUSES = 3         # 프로필 관련 허가정보 항목 수
MIN_CLAUSE = 15         # 이보다 짧은 항목(목록 머리만)은 붙이지 않음
_NUMBERING = re.compile(r"^\W*\(?\d{1,2}[).]\s*|\s+")
_SENT_END = re.compile(r"(?<=[다요음함]\.)\s+")
_PREGNANT_RE = re.compile(r"임신|임부|임산부")


def _cut(text: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= limit:
        return text
    out = ""
    for sent in _SENT_END.split(text):
        if len(out) + len(sent) + 1 > limit:
            break
        out = f"{out} {sent}".strip()
    return out or text[:limit].rstrip() + "…"


def profile_topics(user_input) -> List[Tuple[str, str]]:
    """(표시 이름, 허가정보에서 찾을 정규식). 프로필에 확인된 것만."""
    if user_input is None:
        return []
    topics: List[Tuple[str, str]] = []
    age = getattr(user_input, "age", None)
    conditions = [c for c in getattr(user_input, "conditions", None) or [] if c and c != "없음"]
    if age is not None and age >= 65:
        topics.append(("고령자", r"고령자|65세|노인"))
    elif age is not None and age < 15:
        topics.append(("소아", r"소아|어린이|영아|유아|\d+\s*세\s*미만"))
    if any(_PREGNANT_RE.search(c) for c in conditions):
        topics.append(("임부", r"임부|임신|임산부"))
    for c in conditions:
        if _PREGNANT_RE.search(c):
            continue
        key = re.sub(r"\s*질환$|\s*환자$", "", c).strip()
        if key:
            topics.append((c, re.escape(key)))
    for name in getattr(user_input, "current_drug_names", None) or []:
        if name and name != "없음":
            topics.append((name, re.escape(name)))
    return topics


def caution_display(drug, user_input=None) -> str:
    """**주의** 한 덩어리: e약은요 요약 + 프로필 관련 허가정보 항목(최대 3). 둘 다 없으면 허가정보 첫 부분."""
    from agents.conversation.service_agents import clause_with   # 순환 import 방지

    easy = getattr(drug, "easy_caution", "") or ""
    label = getattr(drug, "label_caution", "") or ""
    if not easy and not label:          # 옛 데이터(분리 전): 원문을 자른다
        return _cut(getattr(drug, "warnings", "") or "", EASY_LIMIT)
    parts: List[str] = []
    if easy:
        parts.append(_cut(easy, EASY_LIMIT))
    seen = set()
    for title, pattern in profile_topics(user_input):
        if len(seen) >= MAX_CLAUSES:
            break
        if easy and re.search(pattern, easy):     # e약은요 요약에 이미 있는 주제는 반복하지 않는다
            continue
        clause = clause_with(label, pattern)
        # 목록 머리만 남은 조각('5) 고령자')은 정보가 없다
        if clause and len(_NUMBERING.sub("", clause)) < MIN_CLAUSE:
            continue
        if clause and clause not in seen:
            seen.add(clause)
            parts.append(f"[{title}] {clause}")
    if not parts and label:
        parts.append(_cut(label, 300))
    return "\n".join(parts)
