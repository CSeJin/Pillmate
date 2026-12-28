"""기저질환·계열 알레르기 → 추천 제외 성분 (#63). 판단은 data/safety_rules.json의 규칙이 한다."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Sequence

from agents.pipeline.drug_lexicon import ingredients_in_text, load_lexicon, names_in_text

RULES_PATH = Path(__file__).resolve().parents[2] / "data" / "safety_rules.json"
_NEGATED = re.compile(r"^.{0,6}?(없|아니|아닌)")
# 허가정보 "다음과 같은 사람은 이 약을 복용하지 말 것" / "다음의 약을 복용하지 말 것" ('2.'의 점이 빠진 원문도 있다)
_HEAD = re.compile(r"다음[^.:]{0,40}?(복용|투여|사용)(을\s*)?하(지|여서는)\s*(말|마|않|안)")
_NEXT = re.compile(r"(?<![\d.,~\-(])\b\d{1,2}\.?\s+(?=(\d{1,2}\.\s*)?"
                   r"(다음|이 ?약|기타|저장|일반적|상호|임부|임산부|소아|고령|과량|보관|복용|투여|사용|적용))")
_ITEM = re.compile(r"(?<![\d(])\d{1,2}\)\s*")
# 바르거나 붙이는 약 (#74). 먹는 제형(연질캡슐의 '겔', 트로키의 '쿨' 등)이 이름에 있으면 외용이 아니다
_ORAL = re.compile(r"정|캡슐|캅셀|시럽|과립|현탁|환|산|내복|트로키|좌제|좌약|츄어블|드링크|액제")
_TOPICAL = re.compile(r"연고|크림|겔|젤|로션|외용|패취|패치|플라스타|플라스터|카타플라스마|첩부|파프|스프레이|에어로솔|에어로졸|파스|폼")
_ALLERGY_CUE = re.compile(r"알레르기|알러지|과민|두드러기|부작용|아스피린\s*(유발\s*|성\s*)?천식")
# 약 이름 바로 뒤의 알레르기 말 (#83). "타이레놀 먹는데 꽃가루 알레르기"처럼 떨어져 있으면 잡지 않는다
_AFTER_NAME = re.compile(
    r"^\s*(?:(?:이랑|랑|하고|와|과|,)\s*[가-힣A-Za-z]+?\s*){0,3}?(?:에는|에도|에|은|는|도)?\s*(?:대한\s*)?(?:알레르기|알러지|과민)"
    r"|^\s*(?:을|를|만)?\s*(?:먹|복용하|바르|뿌리)(?:으면|면)[^.,?!]{0,10}?(?:두드러기|알레르기|알러지)")


def stated_allergy_drugs(text: str) -> List[str]:
    """"타이레놀 알레르기 있어요"처럼 알레르기라고 말한 약 이름."""
    text = text or ""
    names: List[str] = []
    for name, end in names_in_text(text):
        cue = _AFTER_NAME.search(text[end:])
        if cue and not _NEGATED.search(text[end + cue.end():]):
            names.append(name)
    return names


def contraindication_items(text: str) -> List[str]:
    """허가정보 주의사항 본문 → '복용(사용)하지 말 것' 아래의 항목들."""
    text = re.sub(r"&nbsp;|\u00a0", " ", text or "")
    items: List[str] = []
    for head in _HEAD.finditer(text):
        end = _NEXT.search(text, head.end())
        part = text[head.end():end.start() if end else head.end() + 1500]
        items += [x.strip() for x in _ITEM.split(part)[1:] if x.strip()] or [part.strip()]
    return items


def is_topical(name: str) -> bool:
    """제품명으로 본 외용제(바르거나 붙이는 약). 알 수 없으면 False (먹는 약으로 보고 규칙을 그대로 적용)."""
    base = re.sub(r"\(.*?\)", "", name or "")
    return bool(_TOPICAL.search(base)) and not _ORAL.search(base)


@lru_cache(maxsize=1)
def load_rules() -> List[Dict[str, Any]]:
    data = json.loads(RULES_PATH.read_text(encoding="utf-8"))   # 없으면 조용히 넘기지 않고 실패
    sets = data["ingredient_sets"]
    return [{**r, "ingredients": [i for s in r["sets"] for i in sets[s]]} for r in data["rules"]]


def load_keep_reasons() -> Dict[str, str]:
    """허가정보 근거 문장 없이 규칙에 남기는 성분과 그 이유 (#69)."""
    return json.loads(RULES_PATH.read_text(encoding="utf-8"))["keep_reasons"]


def _mentions(rule: Dict[str, Any], text: str) -> bool:
    found = re.search(rule["match"], text or "")
    if not found:
        return False
    # 제품명 "쿠파린정…(와파린나트륨)" 뒤의 글자는 부정 표현이 아니다
    return rule["field"] == "current_drug_names" or not _NEGATED.search(text[found.end():])


def active_rules(user_input) -> List[Dict[str, Any]]:
    def values(field: str) -> List[str]:
        stated = getattr(user_input, field) or []
        if field != "allergies":
            return stated
        return [" ".join([v, *ingredients_in_text(v)]) for v in stated]   # "부루펜" → 이부프로펜 (#83)

    return [r for r in load_rules() if any(_mentions(r, v) for v in values(r["field"]))]


def apply_stated_risks(user_input, text: str) -> List[str]:
    """이번 말에 나온 질환·계열 알레르기를 대화 상태에 저장하고 새로 저장한 것만 돌려준다.
    일반 대화 경로는 "간질환", "소염진통제 알레르기"를 놓치거나 문장째 저장한다."""
    added: List[str] = []
    for rule in load_rules():
        if rule["field"] == "current_drug_names":   # 복용약은 기존 흐름이 저장한다
            continue
        if not _mentions(rule, text) or (rule["field"] == "allergies" and not _ALLERGY_CUE.search(text)):
            continue
        values = getattr(user_input, rule["field"])
        if rule["label"] not in values:
            setattr(user_input, rule["field"], [v for v in values if v != "없음"] + [rule["label"]])
            added.append(rule["label"])
    for name in stated_allergy_drugs(text):
        covered = any(r["field"] == "allergies" and _mentions(r, name) for r in load_rules())   # 계열 이름으로 이미 저장
        if not covered and name not in user_input.allergies:
            user_input.allergies = [v for v in user_input.allergies if v != "없음"] + [name]
            added.append(name)
    return added


def _label_allows(rule: Dict[str, Any], drug) -> bool:
    """topical: "label" 규칙은 외용제를 그 제품 허가정보의 금기 항목으로 판단한다 (#74).
    금기 항목을 확인하지 못하면 허용하지 않는다."""
    if rule.get("topical") != "label" or drug is None or not is_topical(getattr(drug, "name_ko", "")):
        return False
    items = getattr(drug, "label_contraindications", None)
    return bool(items) and not any(re.search(rule["evidence"], x) for x in items)


def rule_hits(user_input, ingredients: Sequence[str], drug=None) -> List[str]:
    """후보 약을 제외해야 하는 규칙의 이름. 성분을 확인할 수 없으면 걸리는 규칙 전부 (확인 못 한 약은 추천하지 않는다)."""
    rules = active_rules(user_input)
    if not ingredients:
        return [r["label"] for r in rules]
    names = [re.sub(r"\s+", "", i) for i in ingredients]
    return [r["label"] for r in rules
            if any(x in n for x in r["ingredients"] for n in names) and not _label_allows(r, drug)]


def _with_josa(word: str, pair: str) -> str:
    ch = word[-1] if word else ""
    final = "가" <= ch <= "힣" and (ord(ch) - 0xAC00) % 28 != 0
    return word + (pair[0] if final else pair[1])


def _shown(names: Sequence[str]) -> str:
    names = list(dict.fromkeys(names))
    return ", ".join(names[:3]) + (" 등" if len(names) > 3 else "")


def product_allergies(user_input) -> List[tuple]:
    """제품명으로 말한 알레르기와 그 제품의 성분 [(게보린, [아세트아미노펜, 이소프로필안티피린, 카페인])] (#108)."""
    lex = load_lexicon()
    return [(v, lex["products"][v]) for v in dict.fromkeys(user_input.allergies or [])
            if lex["products"].get(v) and not lex["ingredients"].get(v)]


def rule_notice(user_input) -> str:
    """추천에서 뺀 이유. 제품명으로 말한 알레르기는 그 이름과 실제로 뺀 성분을 쓴다 (#108). 문장은 템플릿."""
    rules = active_rules(user_input)
    products = product_allergies(user_input)
    if not rules and not products:
        return ""
    stated = [v for v in user_input.allergies or [] if v not in {p for p, _ in products}]
    direct = [r for r in rules if r["field"] != "allergies" or any(_mentions(r, v) for v in stated)]
    parts: List[str] = []
    if direct:
        labels = ", ".join(r["label"] for r in direct)
        shown = _shown([i for r in direct for i in r["ingredients"]])
        if all(r.get("topical") == "label" for r in direct):   # 외용제는 제품 허가정보에 금기가 없으면 남긴다 (#74)
            parts.append(f"말씀하신 {labels} 때문에 {shown} 성분이 든 먹는 약과, 같은 금기가 있는 바르는 약·파스는 제외했습니다.")
        else:
            parts.append(f"말씀하신 {labels} 때문에 {shown} 성분이 든 약은 제외했습니다.")
    for name, ings in products:
        family = []
        for r in rules:
            if r in direct or r["field"] != "allergies":
                continue
            cause = [i for i in ings if _mentions(r, i)]
            others = [i for i in r["ingredients"] if i not in ings]
            if cause and others:
                family.append(f"{_with_josa('·'.join(cause), '과와')} 같은 계열인 {_shown(others)}")
        own = "이 성분들" if len(ings) > 1 else "이 성분"
        what = f"{own}과, {', '.join(family)}이 든 약은" if family else f"{own}이 든 약은"
        parts.append(f"말씀하신 {name}({'·'.join(ings)}) 알레르기 때문에 {what} 제외했습니다.")
    return "※ " + " ".join(parts) + (" 복용·사용 전에 의사·약사와 상담하세요." if direct and all(
        r.get("topical") == "label" for r in direct) and not products else " 복용 전에 의사·약사와 상담하세요.")
