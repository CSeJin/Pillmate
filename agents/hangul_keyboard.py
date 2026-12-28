"""한/영 전환 없이 친 영문 자판 입력을 한글로 바꾼다 (#122: "djqtdma" → "없음"). 두벌식 자판 기준."""
from __future__ import annotations

import re

_KEYS = dict(zip("qwertyuiopasdfghjklzxcvbnm", "ㅂㅈㄷㄱㅅㅛㅕㅑㅐㅔㅁㄴㅇㄹㅎㅗㅓㅏㅣㅋㅌㅊㅍㅠㅜㅡ"))
_KEYS.update(zip("QWERTOP", "ㅃㅉㄸㄲㅆㅒㅖ"))
_CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_JUNG = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
_JONG = ["", "ㄱ", "ㄲ", "ㄳ", "ㄴ", "ㄵ", "ㄶ", "ㄷ", "ㄹ", "ㄺ", "ㄻ", "ㄼ", "ㄽ", "ㄾ", "ㄿ", "ㅀ", "ㅁ", "ㅂ", "ㅄ",
         "ㅅ", "ㅆ", "ㅇ", "ㅈ", "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ"]
_DOUBLE_JUNG = {"ㅗㅏ": "ㅘ", "ㅗㅐ": "ㅙ", "ㅗㅣ": "ㅚ", "ㅜㅓ": "ㅝ", "ㅜㅔ": "ㅞ", "ㅜㅣ": "ㅟ", "ㅡㅣ": "ㅢ"}
_DOUBLE_JONG = {"ㄱㅅ": "ㄳ", "ㄴㅈ": "ㄵ", "ㄴㅎ": "ㄶ", "ㄹㄱ": "ㄺ", "ㄹㅁ": "ㄻ", "ㄹㅂ": "ㄼ", "ㄹㅅ": "ㄽ",
                "ㄹㅌ": "ㄾ", "ㄹㅍ": "ㄿ", "ㄹㅎ": "ㅀ", "ㅂㅅ": "ㅄ"}
_SPLIT_JONG = {v: (k[0], k[1]) for k, v in _DOUBLE_JONG.items()}
_LATIN = re.compile(r"[A-Za-z\s]+")


def is_latin(text: str) -> bool:
    return bool(_LATIN.fullmatch(text or "")) and bool((text or "").strip())


def to_hangul(text: str) -> str:
    """영문 자판으로 친 글자를 한글 음절로 조합한다. 영문자가 아닌 글자는 그대로 둔다."""
    out: list = []
    cho = jung = jong = ""

    def flush() -> None:
        nonlocal cho, jung, jong
        if cho and jung:
            out.append(chr(0xAC00 + (_CHO.index(cho) * 21 + _JUNG.index(jung)) * 28 + _JONG.index(jong)))
        elif cho:
            out.append(cho)
        cho = jung = jong = ""

    for ch in text or "":
        j = _KEYS.get(ch) or _KEYS.get(ch.lower())
        if not j:
            flush()
            out.append(ch)
        elif j in _CHO and j not in _JUNG:          # 자음
            if not jung:
                flush()
                cho = j
            elif not jong:
                if j in _JONG:
                    jong = j
                else:                                # ㄸ·ㅃ·ㅉ은 받침이 될 수 없다
                    flush()
                    cho = j
            elif jong + j in _DOUBLE_JONG:
                jong = _DOUBLE_JONG[jong + j]
            else:
                flush()
                cho = j
        else:                                        # 모음
            if not cho:
                flush()
                out.append(j)
            elif not jung:
                jung = j
            elif not jong and jung + j in _DOUBLE_JUNG:
                jung = _DOUBLE_JUNG[jung + j]
            elif jong:                               # 받침을 다음 음절 첫소리로 옮긴다
                keep, move = _SPLIT_JONG.get(jong, ("", jong))
                jong = keep
                flush()
                cho, jung = move, j
            else:
                flush()
                out.append(j)
    flush()
    return "".join(out)
