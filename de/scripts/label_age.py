"""
허가정보 주의사항의 제품별 연령 금기 (#160)

DUR 특정연령대금기는 성분 기준이라 '타이레놀정500밀리그람'의 "12세 미만의 소아는 이 약을 복용하지 마십시오"처럼
함량·제형에 따른 제품별 연령 금기가 빠진다. 같은 성분(아세트아미노펜)의 어린이용 제품은 소아가 먹을 수 있다.

규칙 (label-age-v1)
  읽는 곳   '…복용(투여·사용)하지 말 것' 조항 안의 모든 문장 + 다른 조항에서 금지 동사('복용하지 마십시오'·'투여하지 않는다')가 있는 문장
  연령      N세·N개월·N주 + 미만/이하 ('이하'는 N+1), 생후 N개월 미만, 신생아(1개월)·영아·젖먹이(12개월)
  제외      앞에 'N세 이상/초과'(구간), 기간 표현('투여 후 3개월 미만'), 안전성 미확립·경험 없음 문장, '소아'만 있고 나이가 없는 문장
  등급      ban: 그대로 금지 / caution: 같은 문장에 의사·약사·지시·상의·처방·감독 (조건부 금지)
  여러 개   가장 높은 나이(가장 넓게 막는 것)와 그 근거 문장. 등급은 그 나이의 등급
  출처      허가정보 주의사항과 e약은요 '주의사항·경고' 둘 다 보고 더 높은 나이 (타이레놀정500의 '12세 미만'은 e약은요에만 있음)
  말 나이   신생아·영아는 수유·모유 문장(영아에게 이행)에서는 쓰지 않음

용법 대상 연령 (label-age-v2, #175)
  금지 문장 없이 용법에만 '만 12세 이상 소아 및 성인: 1회 1~2정'처럼 대상 연령이 적힌 제품. 그보다 어린 사용자는 용량 기준이 없다.
  읽는 곳   허가정보 용법과 e약은요 '용법'
  하한      용량이 적힌 나이 중 가장 낮은 것: 'N세 이상·부터'(만·생후), 구간 'N~M세'·'N세 이상 M세 미만'의 N, 표의 'N세:'
  열림      더 어린 사람의 말이 있으면 대상 밖을 정하지 않는다: 구간 밖 'N세 미만·이하', 나이 없는 소아·어린이·유아·영아·신생아,
            체중별 용량(kg)만 있고 나이가 없는 경우 → None
  제외      20세 이상(고령자 65세 이상 등), 기간('3개월 이상 복용', '발톱의 경우에는 9~12개월이다')
  두 출처   한쪽이라도 열림이면 None, 아니면 더 낮은 하한 (넓게 막지 않는다)
  등급      usage (금지 문장 ban·caution과 구분)
"""
from __future__ import annotations

import math
import re

RULE_VERSION = "label-age-v1"
USAGE_RULE_VERSION = "label-age-v2"

# 조항 제목 'N. 제목: '·'가. 제목: ' (etl_label_interaction.ARTICLE_RE와 같은 꼴, 순환 import를 피하려고 따로 둠)
_ARTICLE_RE = re.compile(r"(?:^|\s)((?:\d{1,2}|[가나다라마바사아자차카타파하])\.\s*[^:]{1,100}?)\s*:\s")
_CONTRA_TITLE_RE = re.compile(r"(복용|투여|사용)하지말")
_BAN_VERB_RE = re.compile(r"(복용|투여|사용|먹이)(하)?지\s*(말|마|않는다|않도록|않을\s*것)")
_SENT_SPLIT_RE = re.compile(r"(?<=다\.)\s*|(?<=\.)\s+(?=[가-힣A-Z(])|[;•●]|\s(?=\(?\d{1,2}\)\s)")

_AGE_RE = re.compile(r"(?P<pre>생후\s*|만\s*)?(?P<n>\d{1,2})\s*(?P<unit>세|개월|주)\s*(?P<cmp>미만|이하)")
_WORD_AGES = [(re.compile(r"신생아"), 1), (re.compile(r"영아|젖먹이"), 12)]
_RANGE_BEFORE_RE = re.compile(r"\d{1,2}\s*(세|개월)\s*(이상|초과)\s*[~～\-]?\s*(만\s*)?$")
_DURATION_BEFORE_RE = re.compile(r"(투여|복용|사용|치료|임신|수술|접종|기간|후|이내)\s*$")
_NOT_CLAIM_RE = re.compile(r"안전성.{0,15}(확립|확인)되지|경험이\s*(없|적|충분하지)|연구되지\s*않|자료가\s*(없|부족)")
_NURSING_RE = re.compile(r"수유|모유")
_CONDITIONAL_RE = re.compile(r"의사(?!항)|약사|지시|(?<!이)상의|처방|감독|전문가")      # '주의사항'·'이상의'는 아님


def _months(n: int, unit: str, cmp: str) -> int:
    n = n + 1 if cmp == "이하" else n
    if unit == "세":
        return n * 12
    if unit == "주":
        return max(1, math.ceil(n / 4.345))
    return n


def age_text(months: int) -> str:
    return f"{months // 12}세 미만" if months % 12 == 0 else f"{months}개월 미만"


def _sentences(text: str) -> list[str]:
    return [s.strip(" ,") for s in _SENT_SPLIT_RE.split(text or "") if s and s.strip(" ,")]


def _scopes(caution: str) -> list[tuple[bool, str]]:
    """(금지 조항 안인지, 본문). 제목이 없으면 문서 전체를 조항 밖으로 본다."""
    text = re.sub(r"\s+", " ", caution or "")
    marks = list(_ARTICLE_RE.finditer(text))
    if not marks:
        return [(False, text)]
    out = [(False, text[: marks[0].start()])] if marks[0].start() > 0 else []
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        title = re.sub(r"\s+", "", m.group(1))
        out.append((bool(_CONTRA_TITLE_RE.search(title)), text[m.end():end]))
    return out


def _clause(sent: str, limit: int = 160) -> str:
    """근거는 나이가 든 쉼표 조각만 ('…, 12세 미만의 소아는 이 약을 복용하지 마십시오.'). 금지 동사가 뒤 조각에 있으면 ' … '로 잇는다."""
    parts = [x.strip() for x in re.split(r",\s*", sent) if x.strip()]
    hit = next((i for i, x in enumerate(parts) if sentence_ages(x)), None)
    if hit is None:
        return sent[:limit]
    clause = parts[hit]
    if not _BAN_VERB_RE.search(clause) and hit < len(parts) - 1 and _BAN_VERB_RE.search(parts[-1]):
        tail = re.search(r"(?:이\s*약|본\s*제)\S*\s.*$", parts[-1])
        clause = f"{clause} … {tail.group(0) if tail else parts[-1]}"
    return clause[:limit]


def sentence_ages(sent: str) -> list[int]:
    """문장에 든 환자 연령 상한(개월). 기간·구간 표현은 뺀다."""
    found = []
    for m in _AGE_RE.finditer(sent):
        before = sent[max(0, m.start() - 12): m.start()]
        if _RANGE_BEFORE_RE.search(before):
            continue
        if not m.group("pre") and _DURATION_BEFORE_RE.search(before):
            continue
        found.append(_months(int(m.group("n")), m.group("unit"), m.group("cmp")))
    if not found and not _NURSING_RE.search(sent):
        found = [months for word, months in _WORD_AGES if word.search(sent)]
    return found


def age_limits(caution: str) -> list[dict]:
    """모든 연령 금기 [{months, level, evidence}] (같은 나이·등급은 한 번)."""
    out, seen = [], set()
    for in_contra, body in _scopes(caution):
        for sent in _sentences(body):
            if not in_contra and not _BAN_VERB_RE.search(sent):
                continue
            if _NOT_CLAIM_RE.search(sent):
                continue
            level = "caution" if _CONDITIONAL_RE.search(sent) else "ban"
            for months in sentence_ages(sent):
                if (months, level) in seen:
                    continue
                seen.add((months, level))
                out.append({"months": months, "level": level, "evidence": _clause(sent)})
    return out


def age_limit(caution: str) -> dict | None:
    """대표 연령 금기 하나: 가장 높은 나이, 같은 나이면 ban 먼저. 없으면 None."""
    limits = age_limits(caution)
    if not limits:
        return None
    return max(limits, key=lambda r: (r["months"], r["level"] == "ban"))


def easy_caution(text: str) -> str:
    """e약은요 문서('약품명: … | 주의사항: … | 경고: …')에서 주의사항·경고만"""
    parts = [x.strip() for x in (text or "").split(" | ")]
    return " ".join(x for x in parts if x.startswith(("주의사항:", "경고:")))


def best_limit(permit_caution: str, easy_text: str = "") -> dict | None:
    """허가정보·e약은요 중 더 높은 나이의 연령 금기 + source ('permit' / 'easy')"""
    cands = []
    for src, text in (("permit", permit_caution), ("easy", easy_caution(easy_text))):
        lim = age_limit(text)
        if lim:
            cands.append({**lim, "source": src})
    if not cands:
        return None
    return max(cands, key=lambda r: (r["months"], r["level"] == "ban", r["source"] == "permit"))


# ── 용법 대상 연령 (label-age-v2, #175) ─────────────────────────
_N = r"(?:만\s*|생후\s*)?(\d{1,2})\s*(세|개월)(?![척균제포정계대])"
_BAND_RE = re.compile(r"(?:만\s*|생후\s*)?(\d{1,2})\s*(세|개월)?\s*(?:이상)?\s*(?:[~～\-–]|부터)\s*(?:만\s*)?"
                      r"(\d{1,2})\s*(세|개월)(?![척균제포정계대])\s*(?:미만|이하|까지)?")    # '만 2~3세'·'4~11개월'·'2세~6세
_BAND2_RE = re.compile(_N + r"\s*(?:이상|초과)\s*(?:만\s*)?(\d{1,2})\s*(세|개월)\s*(?:미만|이하)")
_LOWER_RE = re.compile(_N + r"\s*(이상|부터|초과)")
_UNDER_RE = re.compile(_N + r"\s*(미만|이하)")
_ROW_RE = re.compile(_N + r"\s*(?=[:(（]|\s*[:(（])")            # 표의 '만 2세: 1회 5mL'·'4세(16kg)'
_USAGE_DURATION_RE = re.compile(r"^\s*(이상|미만|이하)?\s*(복용|투여|사용|연용|계속|지속|경과|간|동안|이내|후)")
_CHILD_RE = re.compile(r"소아|어린이|유아|영아|신생아|청소년|아동|아이")
_KG_RE = re.compile(r"\d\s*(kg|㎏)|체중")


_BAND_DURATION_AFTER_RE = re.compile(r"^\s*(이다|이며|간|동안|정도|사이|후|이내|뒤|까지\s*(복용|투여|사용|도포|바른)|(복용|투여|사용|도포|계속|지속))")
_BAND_DURATION_BEFORE_RE = re.compile(r"(기간|경우에는|경우|치료|도포|투여|복용|사용|임신|분만|출산)\s*(은|는|이|가|에는)?\s*(약\s*)?$")


def _band_is_duration(text: str, m) -> bool:
    """'발톱의 경우에는 9~12개월이다'·'임신 4~6개월 사이'·'2~3 개월 후' 같은 기간 구간 (#175 표본 X)"""
    if m.group(4) != "개월":
        return False
    return bool(_BAND_DURATION_AFTER_RE.match(text[m.end():m.end() + 12])
                or _BAND_DURATION_BEFORE_RE.search(text[max(0, m.start() - 12):m.start()]))


def _usage_text(permit_usage: str, easy_text: str) -> list[tuple[str, str]]:
    easy = " ".join(x.strip()[3:] for x in (easy_text or "").split(" | ") if x.strip().startswith("용법:"))
    return [(src, re.sub(r"\s+", " ", t)) for src, t in (("permit", permit_usage or ""), ("easy", easy)) if t.strip()]


def _m(n: str, unit: str) -> int:
    return int(n) * 12 if unit == "세" else int(n)


def usage_lower(usage: str):
    """용법 하나의 대상 하한(개월). 나이 말이 없으면 None, 더 어린 사람의 용량·말이 있으면 'open'."""
    text = usage or ""
    lows: list[int] = []
    spans: list[tuple[int, int]] = []

    def taken(a: int, b: int) -> bool:
        return any(a < e and s < b for s, e in spans)

    def is_duration(m) -> bool:
        return m.group(2) == "개월" and bool(_USAGE_DURATION_RE.match(text[m.end(2):m.end(2) + 12]))

    for rx in (_BAND2_RE, _BAND_RE):
        for m in rx.finditer(text):
            if taken(*m.span()):
                continue
            if _band_is_duration(text, m):
                spans.append(m.span())
                continue
            spans.append(m.span())
            lows.append(_m(m.group(1), m.group(2) or m.group(4)))
    for m in _LOWER_RE.finditer(text):
        if taken(*m.span()) or is_duration(m):
            continue
        spans.append(m.span())
        lows.append(_m(m.group(1), m.group(2)))
    for m in _UNDER_RE.finditer(text):
        if taken(*m.span()) or is_duration(m):
            continue
        return "open"                                   # '2세 미만은 의사와 상의' 등 더 어린 사람에 대한 말
    for m in _ROW_RE.finditer(text):
        if not taken(*m.span()):
            spans.append(m.span())
            lows.append(_m(m.group(1), m.group(2)))
    lows = [x for x in lows if x < 20 * 12]             # 고령자(65세 이상) 등 성인 구간은 대상 하한이 아님
    # 나이 없는 소아 계열 말 (나이 표현 바로 뒤 '…세 이상 소아 및 성인'은 나이에 붙은 것)
    for m in _CHILD_RE.finditer(text):
        before = text[max(0, m.start() - 12): m.start()]
        if not re.search(r"\d\s*(세|개월)\s*(이상|미만|이하|부터)?\s*(의|인)?\s*$", before):
            return "open"
    if not lows:
        return "open" if _KG_RE.search(text) else None
    return min(lows)


def usage_limit(permit_usage: str, easy_text: str = "") -> dict | None:
    """용법 대상 연령 {months, level: 'usage', evidence, source}. 대상 밖이 없거나 열려 있으면 None."""
    found = []
    for src, text in _usage_text(permit_usage, easy_text):
        low = usage_lower(text)
        if low == "open":
            return None
        if low:
            found.append((low, src, text))
    if not found:
        return None
    low, src, text = min(found, key=lambda x: (x[0], x[1] != "permit"))
    return {"months": low, "level": "usage", "evidence": _usage_clause(text, low), "source": src}


def _usage_clause(text: str, months: int, limit: int = 160) -> str:
    """근거: 하한 나이가 든 조각 ('성인 및 15세 이상 : 1회 1매 …'). 앞 문장·쉼표 뒤부터 자른다"""
    for m in re.finditer(r"(?:만\s*|생후\s*)?(\d{1,2})\s*(세|개월)?(?=\s*(?:이상|부터|[~～\-–]|[:(（]))", text):
        unit = m.group(2) or (re.match(r"\s*(?:이상)?\s*[~～\-–]\s*(?:만\s*)?\d{1,2}\s*(세|개월)", text[m.end():]) or [None, None])[1]
        if unit and _m(m.group(1), unit) == months:
            cut = max(text.rfind(". ", 0, m.start()), text.rfind(", ", 0, m.start()))
            return text[cut + 2 if cut >= 0 else 0:][:limit].strip()
    return text[:limit].strip()


def usage_age_text(months: int) -> str:
    return f"만 {months // 12}세 이상" if months % 12 == 0 else f"생후 {months}개월 이상"
