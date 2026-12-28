"""오타 약 이름 보정과 인식 못 한 약 찾기 (#54). 사전 기반 규칙만 쓰며 LLM은 관여하지 않는다.

- 보정: 성분명과 글자 수가 같고 모음 또는 받침 하나만 다르며, 후보 성분이 하나일 때만.
  초성 차이는 다른 약인 경우가 많아 보정하지 않는다.
- 미인식: 두 가지를 묻는 문장에서 한쪽을 사전에서 못 찾으면 돌려준다 → 판정에 'OK'를 쓰지 않는다.
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Dict, List, Sequence, Tuple

from agents.pipeline.drug_lexicon import ingredients_of_name, load_lexicon

_MIN_LEN = 4                      # 짧은 이름은 한 글자 차이로 다른 말이 되기 쉽다
_PARTICLES = ("이랑", "하고", "랑", "와", "과", "을", "를", "은", "는", "이", "가", "도", "만")
_HANGUL = re.compile(r"[가-힣]+")


def _jamo(ch: str) -> Tuple[int, int, int]:
    code = ord(ch) - 0xAC00
    return code // 588, code % 588 // 28, code % 28


def _one_jamo_off(a: str, b: str) -> bool:
    """글자 수가 같고 모음·받침 중 딱 하나만 다른가."""
    diff = [(x, y) for x, y in zip(a, b) if x != y]
    if len(a) != len(b) or len(diff) != 1:
        return False
    (i1, m1, f1), (i2, m2, f2) = _jamo(diff[0][0]), _jamo(diff[0][1])
    return i1 == i2 and (m1 != m2) + (f1 != f2) == 1


def _stems(token: str) -> List[str]:
    """토큰과, 뒤의 조사를 뗀 형태 (긴 것 먼저)."""
    return [token] + [token[: -len(p)] for p in _PARTICLES if token.endswith(p) and len(token) > len(p)]


@lru_cache(maxsize=4)
def _targets(names: Tuple[str, ...]) -> Dict[int, List[str]]:
    """보정 대상 이름을 글자 수별로 묶는다. 제품명은 너무 많아 오보정이 생기므로 뺀다."""
    by_len: Dict[int, List[str]] = {}
    for n in set(names) | set(load_lexicon()["ingredients"]):
        if len(n) >= _MIN_LEN and _HANGUL.fullmatch(n):
            by_len.setdefault(len(n), []).append(n)
    return by_len


def correct_typos(text: str, lexicon: Sequence[str], base_names: Sequence[str]) -> Tuple[str, List[Tuple[str, str]]]:
    """(보정한 문장, [(원래 표기, 보정한 이름)]). base_names는 사전 파일이 없어도 보정할 대표 성분명."""
    known = set(lexicon)
    targets = _targets(tuple(base_names))
    fixes: List[Tuple[str, str]] = []
    for token in _HANGUL.findall(text or ""):
        stems = _stems(token)
        if any(s in known for s in stems):
            continue
        for stem in stems:
            found = [n for n in targets.get(len(stem), []) if _one_jamo_off(stem, n)]
            if found and len({tuple(ingredients_of_name(n)) or (n,) for n in found}) == 1:
                if (stem, found[0]) not in fixes:
                    fixes.append((stem, sorted(found)[0]))
                break
    for wrong, right in fixes:
        text = text.replace(wrong, right)
    return text, fixes


_T = r"([가-힣A-Za-z0-9]+?)"
_AND = r"(?:이랑|랑|하고|와|과)"
_OBJ = r"(?:을|를|은|는|도)?"
_TAKE = r"(?:먹어도|복용해도|먹으면|복용하면|써도|드셔도)"
_TAKING = r"(?:먹는데|먹고\s*있는데|복용\s*중인데|복용하는데|복용\s*중이고|먹고\s*있고)"
_PAIR_RES = [re.compile(p) for p in (
    rf"{_T}{_AND}\s+{_T}{_OBJ}\s+(?:같이|함께|동시에|{_TAKE})",
    rf"{_T}{_AND}\s*(?:같이|함께|동시에)",
    rf"{_T}{_OBJ}\s*{_TAKING}\s+{_T}{_OBJ}\s+(?:(?:같이|함께)\s*)?{_TAKE}",
)]
# 조합의 상대가 아닌 말
_NOT_OPERAND = {"같이", "함께", "동시", "밥", "물", "식사", "아침", "점심", "저녁", "나", "저"}


def unrecognized_operands(text: str, lexicon: Sequence[str]) -> List[str]:
    """조합을 묻는 문장에서 약 이름 사전에 없는 상대."""
    known = set(lexicon)
    out: List[str] = []
    for pattern in _PAIR_RES:
        for m in pattern.finditer(text or ""):
            for token in m.groups():
                if token in _NOT_OPERAND or token in out:
                    continue
                # "와파린정"처럼 제형·용량이 붙은 표기는 인식한 것으로 본다
                base = re.sub(r"(정|캡슐|시럽|약)?\d*(mg|밀리그램)?$", "", token)
                if any(s in known for s in _stems(token) + ([base] if len(base) >= 2 else [])):
                    continue
                out.append(token)
    return out
