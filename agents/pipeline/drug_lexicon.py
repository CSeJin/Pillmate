"""약 이름 사전 (#22). de/scripts/pipeline/export_drug_lexicon.py가 Neo4j에서 만든 data/drug_lexicon.json을 읽는다.

라우터(service_router)와 정보 추출기(slot_extractor)가 이 사전 하나를 쓰게 하는 것이 목표다 (연결은 #23).
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Tuple

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "data" / "drug_lexicon.json"


@lru_cache(maxsize=4)
def load_lexicon(path: Optional[str] = None) -> Dict[str, Dict[str, List[str]]]:
    """{"ingredients": {별칭: [성분명]}, "products": {별칭: [성분명]}}. 파일이 없으면 빈 사전."""
    p = Path(path) if path else DEFAULT_PATH
    if not p.exists():
        return {"ingredients": {}, "products": {}}
    data = json.loads(p.read_text(encoding="utf-8"))
    return {"ingredients": data.get("ingredients", {}), "products": data.get("products", {})}


def lexicon_names(path: Optional[str] = None) -> List[str]:
    """긴 이름 우선 정렬 (겹치면 긴 이름이 이김). 정렬은 사전마다 한 번만 한다 (#90)."""
    return list(_sorted_names(id(load_lexicon(path)), path))


@lru_cache(maxsize=4)
def _sorted_names(lex_id: int, path: Optional[str]) -> Tuple[str, ...]:
    lex = load_lexicon(path)
    return tuple(sorted({*lex["ingredients"], *lex["products"]}, key=len, reverse=True))


_ENGLISH = re.compile(r"(?<![A-Za-z])[A-Za-z][A-Za-z\-]{2,30}(?![A-Za-z])")


def korean_names(text: str, path: Optional[str] = None) -> Tuple[str, List[Tuple[str, str]]]:
    """영문 성분명 → 한글 성분명 (#71). 대소문자 무시, 사전에서 성분 하나로 정해지는 이름만 바꾼다.
    (바꾼 문장, [(원래 표기, 한글 이름)])"""
    lex = load_lexicon(path)["ingredients"]
    fixes: List[Tuple[str, str]] = []
    for word in dict.fromkeys(_ENGLISH.findall(text or "")):
        found = lex.get(word.lower()) or []
        if len(found) == 1:
            fixes.append((word, found[0]))
    for word, kor in fixes:
        text = re.sub(rf"(?<![A-Za-z]){re.escape(word)}(?![A-Za-z])", kor, text)
    return text, fixes


def ingredients_of_name(name: str, path: Optional[str] = None) -> List[str]:
    """별칭 → 그래프 성분명. 성분 별칭을 제품 별칭보다 먼저 본다."""
    lex = load_lexicon(path)
    found = lex["ingredients"].get(name) or lex["products"].get(name)
    if found:
        return found
    # '타이레놀8시간이알서방정'처럼 서방·장용 제형을 붙여 쓴 이름만 (#159): 사전에 있는 가장 긴 앞부분
    if not re.search(r"서방|이알|장용|지속|\d+시간", name or ""):
        return []
    for i in range(len(name) - 1, 1, -1):
        found = lex["ingredients"].get(name[:i]) or lex["products"].get(name[:i])
        if found:
            return found
    return []


def names_in_text(text: str, path: Optional[str] = None) -> List[Tuple[str, int]]:
    """문장에 든 약 이름과 끝 위치. 긴 이름이 차지한 자리는 다시 쓰지 않는다 (#83).
    사전 이름 4만여 개를 모두 찾아보므로, 같은 문장(알레르기 약 이름 등)은 결과를 다시 쓴다 (#90)."""
    return list(_names_in_text(text or "", path, id(load_lexicon(path))))


@lru_cache(maxsize=4096)
def _names_in_text(text: str, path: Optional[str], lex_id: int) -> Tuple[Tuple[str, int], ...]:
    rest = text
    found: List[Tuple[str, int]] = []
    for name in _sorted_names(lex_id, path):
        if len(name) < 2:
            continue
        start = rest.find(name)
        while start >= 0:
            found.append((name, start + len(name)))
            rest = rest[:start] + "\0" * len(name) + rest[start + len(name):]
            start = rest.find(name)
    return tuple(found)


def ingredients_in_text(text: str, path: Optional[str] = None) -> List[str]:
    return list(dict.fromkeys(i for name, _ in names_in_text(text, path) for i in ingredients_of_name(name, path)))
