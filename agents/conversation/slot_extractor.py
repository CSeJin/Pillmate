from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Iterable, List, Optional

from agents.conversation.hangul_keyboard import is_latin, to_hangul
from agents.core.models import Drug, Symptom, UserInput
from agents.safety.safety_rules import stated_allergy_drugs

SYMPTOM_ALIASES: dict[str, str] = {
    "두통": "두통",
    "머리아픔": "두통",
    "머리가아파": "두통",
    "머리가아픔": "두통",
    "머리가지끈": "두통",
    "머리가지끈거려": "두통",
    "발열": "발열",
    "열": "발열",
    "체온": "발열",
    "고열": "발열",
    "요통": "요통",
    "허리": "요통",
    "허리아픔": "요통",
    # 무릎 통증을 규칙 경로가 증상으로 못 알아들어 같은 질문만 반복했다 (#63 saf-09)
    "무릎이아": "관절통: 단일 관절",
    "무릎아": "관절통: 단일 관절",
    "무릎이쑤": "관절통: 단일 관절",
    "생리통": "생리통",
    "어깨": "사지 통증",
    "어깨가뻐근": "사지 통증",
    "어깨뻐근": "사지 통증",
    "어깨가아파": "사지 통증",
    "어깨아파": "사지 통증",
    "인후염": "인후염",
    "목아픔": "목 통증",
    "목아파": "목 통증",
    "목아픈": "목 통증",
    "목아프": "목 통증",
    "목도아픈": "목 통증",
    "목도아프": "목 통증",
    "목통증": "목 통증",
    "목이아파": "목 통증",
    "목이아픈": "목 통증",
    "목이아프": "목 통증",
    "감기": "발열",
    "통증": "통증",
    "배아픔": "통증",
    "배아파": "통증",
    "배가아파": "통증",
    "배가아픔": "통증",
    "배가아픈": "통증",
    "배아플": "통증",
    "복통": "통증",
    "복부통증": "통증",
    "속아픔": "통증",
    "속아파": "통증",
    "속이아파": "통증",
    "속이아픔": "통증",
    "속이안좋": "소화가 되지 않음, 소화불량",
    "속안좋": "소화가 되지 않음, 소화불량",
    "소화불량": "소화가 되지 않음, 소화불량",
    "소화": "소화가 되지 않음, 소화불량",
    "메스꺼": "성인의 메스꺼움 및 구토",
    "구역": "성인의 메스꺼움 및 구토",
    "복부": "통증",
    # 일상 표현 (#21 진단: sym-04~07이 증상으로 인식되지 않아 추천 단계까지 못 감)
    "근육통": "사지 통증",
    "근육이아파": "사지 통증",
    "근육이아픈": "사지 통증",
    "근육이뭉": "사지 통증",
    "허벅지": "사지 통증",
    "종아리": "사지 통증",
    "다리가아파": "사지 통증",
    "팔이아파": "사지 통증",
    "알이배": "사지 통증",
    "콧물": "코 충혈 분비물",
    "코막힘": "코 충혈 분비물",
    "코가막혀": "코 충혈 분비물",
    "속쓰림": "소화가 되지 않음, 소화불량",
    "속이쓰려": "소화가 되지 않음, 소화불량",
    "더부룩": "소화가 되지 않음, 소화불량",
}

# 증상 DB 이름은 "성인의 설사", "소아 기침"처럼 대상이 붙어 있어 사용자가 "설사"라고만 하면 못 찾는다.
# 대상을 뗀 핵심어로도 찾고, 아이 이야기면 소아 항목을, 아니면 성인 항목을 고른다.
_AGE_PREFIX = re.compile(r"^(성인의|성인에서의|영아\s*및\s*소아의|소아의|소아)\s*")
_CHILD_CUES = ("아이", "아기", "애기", "우리애", "소아", "유아", "어린이", "딸", "아들", "개월")


PHRASES_PATH = Path(__file__).resolve().parents[2] / "data" / "symptom_phrases.json"


@lru_cache(maxsize=1)
def load_symptom_phrases() -> tuple:
    """일상 표현 → 증상 표 (#87). (정규식, 성인 이름, 아이 이름) 목록."""
    rows = json.loads(PHRASES_PATH.read_text(encoding="utf-8"))["phrases"]
    return tuple((re.compile(r["match"]), r["symptom"], r.get("child")) for r in rows)


def phrase_symptom(text: str, context: str = "") -> Optional[str]:
    """별칭·DB 이름으로 못 찾은 일상 표현을 표의 첫 줄부터 맞춰 본다. context는 아이 여부 판단에만 쓴다."""
    child = any(c in _normalize(context + (text or "")) for c in _CHILD_CUES)
    for pattern, adult, kid in load_symptom_phrases():
        if pattern.search(text or ""):
            return (kid if child and kid else adult)
    return None


# 일반 증상어 → 그 대신 쓸 수 있는 구체 증상 (None이면 표의 어느 증상이든). 표: data/symptom_phrases.json
_GENERIC_SYMPTOMS = {"통증": None, "성인의 기침": {"마른기침", "가래"}, "소아 기침": {"마른기침", "가래"}}


def specific_over_generic(found: str, text: str, context: str = "") -> str:
    """일반 증상어("통증", "성인의 기침")가 잡혔어도 문장에 구체 증상(치질 #103, 마른기침·가래 #110)이 나오면 그쪽을 쓴다.
    "배가 아파요"처럼 표에 맞는 말이 없으면 그대로. 앞 대화(context)는 LLM이 부위 없이 "통증"만 줬을 때만 본다."""
    if found not in _GENERIC_SYMPTOMS:
        return found
    allowed = _GENERIC_SYMPTOMS[found]

    def ok(p):
        return bool(p) and p != found and (allowed is None or p in allowed)

    phrase = phrase_symptom(text or "", context)
    if ok(phrase):
        return phrase
    if found == "통증" and context and _normalize(text) == "통증":     # 앞 대화는 증상 이름이 직접 나온 경우만 ("치질 때문에…")
        phrase = phrase_symptom(context, context)
        if ok(phrase) and _normalize(phrase) in _normalize(context):
            return phrase
    return found


def _core_symptom_map(names: Iterable[str]) -> dict[str, dict[str, str]]:
    """핵심어 → {"adult": DB 이름, "child": DB 이름}."""
    out: dict[str, dict[str, str]] = {}
    for name in names:
        m = _AGE_PREFIX.match(name or "")
        if not m:
            continue
        core = name[m.end():].strip()
        if core.startswith("급성 "):
            core = core[3:]
        if len(core) < 2 and core != "열":
            continue
        who = "adult" if m.group(1).startswith("성인") else "child"
        out.setdefault(core, {})[who] = name
    out.pop("열", None)   # "열"은 별칭(발열)으로 처리, 한 글자라 오탐 위험
    return out


def canonical_symptom(term: str, names: Iterable[str], context: str = "") -> str:
    """LLM·사용자가 쓴 증상어를 증상 DB 이름으로 맞춘다. 못 맞추면 그대로."""
    names = list(names)
    if term in names:
        return specific_over_generic(term, term, context)
    norm = _normalize(term)
    for alias, canonical in sorted(SYMPTOM_ALIASES.items(), key=lambda kv: -len(kv[0])):
        if alias == norm:
            return specific_over_generic(canonical, term, context)
    child = any(c in _normalize(context + term) for c in _CHILD_CUES)
    for core, variants in sorted(_core_symptom_map(names).items(), key=lambda kv: -len(kv[0])):
        if _normalize(core) in norm:
            return specific_over_generic(variants.get("child" if child else "adult") or next(iter(variants.values())),
                                      term, context)
    for alias, canonical in sorted(SYMPTOM_ALIASES.items(), key=lambda kv: -len(kv[0])):
        if len(alias) >= 2 and alias in norm:
            return specific_over_generic(canonical, term, context)
    # LLM이 "발목 삔 증상"처럼 풀어 쓴 증상어가 효능군 묶음에도 안 걸리면 일상 표현 표로 맞춘다 (#120).
    # 묶음에 걸리는 말("코가 막힘")은 그대로 둔다: 풀어 쓴 말이 검색어로 더 잘 맞는다 (1319 llm sym-02·13·18·27·37)
    from agents.pipeline.efficacy_filter import group_of
    if group_of(term) is None:
        return phrase_symptom(term, context) or term
    return term

SYMPTOM_SPECIFICITY: dict[str, int] = {
    "통증": 1,
    "두통": 10,
    "발열": 9,
    "요통": 9,
    "허리 통증": 9,
    "사지 통증": 9,
    "생리통": 9,
    "인후염": 10,
    "목 통증": 11,
    "귀통증": 10,
    "소화가 되지 않음, 소화불량": 10,
    "성인의 메스꺼움 및 구토": 10,
}

NEGATIVE_PATTERNS = (
    "없음", "없어요", "없어", "아니요", "아닙니다", "아님", "모르겠", "모름",
    "해당없", "딱히", "특별히",
)

NEGATIVE_EXACT = {
    "없", "없음", "없어", "없어요", "없습니다", "아니", "아니요", "아닙니다",
    "no", "nope", "모름", "모르겠어", "모르겠어요", "모르겠습니다",
}

SYMPTOM_HINTS = ("아파", "아프", "아픈", "안좋", "불편", "통증", "메스꺼", "구토", "열")

CONDITION_KEYWORDS: dict[str, str] = {
    "간염": "간 질환",
    "간": "간 질환",
    "위장": "위장 질환",
    "위염": "위장 질환",
    "임신": "임신",
    "수유": "수유",
    "음주": "음주",
    "술": "음주",
    "당뇨": "당뇨",
    "고혈압": "고혈압",
    "신장": "신장 질환",
    "신부전": "신장 질환",
    "심장": "심혈관계 질환",
    "기관지염": "기관지염",
    "기관지": "기관지염",
    "천식": "천식",
    "폐": "폐 질환",
}

CURRENT_MED_CUES = ("먹", "복용", "드시", "투여", "처방", "먹고있", "복용중")

INGREDIENT_NAMES = (
    "이부프로펜", "아세트아미노펜", "타이레놀", "나프록센", "덱시부프로펜",
    "케토프로펜", "아스피린", "판콜", "콜대원",
)

ALLERGY_KEYWORDS = (
    "페니실린", "아스피린", "이부프로펜", "아세트아미노펜", "항생제", "약 알레르기",
)


_NOT_A_NAME = {"저는", "저도", "제가", "나는", "나도", "내가", "뭔가", "약간", "특정", "무슨", "어떤"}


@dataclass
class SlotExtractionResult:
    user_input: UserInput
    extracted_symptoms: List[str] = field(default_factory=list)
    extracted_drugs: List[str] = field(default_factory=list)
    extracted_allergies: List[str] = field(default_factory=list)
    extracted_conditions: List[str] = field(default_factory=list)
    is_negative_answer: bool = False
    wants_recommendation: bool = False
    messages: List[str] = field(default_factory=list)


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", (text or "").lower())


SKIP_PATH = Path(__file__).resolve().parents[2] / "data" / "skip_phrases.json"


@lru_cache(maxsize=1)
def _skip_rule() -> dict:
    """복용약·알레르기 질문을 넘어가겠다는 말 (#122). "모르겠어요"는 "없음"과 뜻이 달라 넘어가기로 본다."""
    return json.loads(SKIP_PATH.read_text(encoding="utf-8"))


def is_skip_answer(text: str) -> bool:
    rule = _skip_rule()
    if is_latin(text):
        if _normalize(text) in rule["latin"]:
            return True
        text = to_hangul(text)   # 한/영 전환 없이 친 "넘어가"(sjadjrk) 등
    norm = _normalize(text)
    return len(norm) <= rule["max_len"] and any(w in norm for w in rule["contains"])


def is_filler_answer(text: str) -> bool:
    """복용약·알레르기 질문에 "없어요"·"넘어가기"처럼 답만 한 말: 증상·요구가 없어 검색어로 쓰지 않는다 (#132)."""
    return bool((text or "").strip()) and (_is_negative(text) or is_skip_answer(text))


def _is_negative(text: str) -> bool:
    if is_latin(text):   # 한/영 전환 없이 친 "없음"(djqtdma)·"없어요"(djqtdjdy) (#122)
        text = to_hangul(text)
    norm = _normalize(text)
    if any(h in norm for h in SYMPTOM_HINTS):
        return False
    if norm in NEGATIVE_EXACT:
        return True
    if len(norm) <= 10:
        return norm.startswith("없") or norm.startswith("아니") or norm.startswith("모르")
    return any(p.replace(" ", "") == norm for p in NEGATIVE_PATTERNS)


def _unique(items: Iterable[str]) -> List[str]:
    seen: set[str] = set()
    result: List[str] = []
    for item in items:
        key = item.strip()
        if key and key not in seen:
            seen.add(key)
            result.append(key)
    return result


def _extract_symptoms(text: str, symptoms: List[Symptom]) -> List[str]:
    norm = _normalize(text)
    found: List[str] = []

    known = sorted([s.name for s in symptoms if s.name], key=len, reverse=True)
    for name in known:
        if _normalize(name) in norm:
            found.append(name)

    for alias, canonical in SYMPTOM_ALIASES.items():
        if alias in norm and canonical not in found:
            found.append(canonical)

    if not found:
        child = any(c in norm for c in _CHILD_CUES)
        for core, variants in sorted(_core_symptom_map(known).items(), key=lambda kv: -len(kv[0])):
            if _normalize(core) in norm:
                found.append(variants.get("child" if child else "adult") or next(iter(variants.values())))
                break

    if not found:
        phrase = phrase_symptom(text)
        if phrase:
            found.append(phrase)
    elif len(found) == 1 and found[0] in _GENERIC_SYMPTOMS:
        found = [specific_over_generic(found[0], text)]

    if re.search(r"(?<![손발])목", norm) and any(k in norm for k in ("아파", "아프", "아픈", "통증", "따끔")):
        if "목 통증" not in found:
            found.append("목 통증")

    if re.search(r"3[89](?:\.\d+)?\s*도|40\s*도", text):
        if "발열" not in found:
            found.append("발열")

    return _unique(found)


def pick_primary_symptoms(symptoms: List[str], user_text: str = "") -> List[str]:
    """여러 증상이 잡힐 때 가장 구체적인 하나만 남깁니다."""
    found = _unique(symptoms)
    if not found:
        return []
    if len(found) == 1:
        return found

    norm = _normalize(user_text)
    if "목" in norm:
        for preferred in ("목 통증", "인후염"):
            if preferred in found:
                return [preferred]
    if any(k in norm for k in ("배", "복", "속")):
        for preferred in ("소화가 되지 않음, 소화불량", "성인의 메스꺼움 및 구토", "통증"):
            if preferred in found:
                return [preferred]

    best = max(found, key=lambda s: SYMPTOM_SPECIFICITY.get(s, 5))
    return [best]


def _extract_drugs(text: str, drugs: List[Drug]) -> tuple[List[str], List[str]]:
    norm = _normalize(text)
    ids: List[str] = []
    names: List[str] = []

    for drug in drugs:
        if drug.drug_id and _normalize(drug.drug_id) in norm:
            ids.append(drug.drug_id)
        if drug.name_ko and _normalize(drug.name_ko) in norm:
            names.append(drug.name_ko)

    if any(cue in norm for cue in CURRENT_MED_CUES):
        for ing in INGREDIENT_NAMES:
            if ing in text and ing not in names:
                names.append(ing)
        # 라우터와 같은 약 이름 사전 (#22·#24-4: drugs.json 제품명 대신)
        from agents.conversation.service_router import build_drug_lexicon, find_drug_mentions

        for name, _ in find_drug_mentions(text, build_drug_lexicon(drugs)):
            if name not in names:
                names.append(name)

    allergic = stated_allergy_drugs(text)     # "타이레놀 먹으면 두드러기 나요"는 복용 중인 약이 아니다 (#83)
    return _unique(ids), _unique(n for n in names if n not in allergic)


def _extract_allergies(text: str) -> List[str]:
    norm = _normalize(text)
    if any(cue in norm for cue in CURRENT_MED_CUES):
        return []
    found = [kw for kw in ALLERGY_KEYWORDS if kw in text]
    if "알레르기" in text and not found and not _is_negative(text):
        snippet = text.split("알레르기", 1)[-1].strip(" :은는이가")
        # "게보린 알레르기 있어요"는 이름이 앞에 있다 (#83)
        before = re.search(r"([가-힣A-Za-z0-9]{2,}?)(?:에는|에도|에|은|는|도)?\s*알레르기", text)
        if before and re.match(r"(도\s*)?(있|예요|이에요|야|임)", snippet) and before.group(1) not in _NOT_A_NAME:
            found.append(before.group(1))
        elif snippet and not _is_negative(snippet):
            found.append(snippet[:40])
    return _unique(found)


def _extract_conditions(text: str) -> List[str]:
    found: List[str] = []
    for key, label in sorted(CONDITION_KEYWORDS.items(), key=lambda x: len(x[0]), reverse=True):
        if key in text:
            found.append(label)
    return _unique(found)


def _wants_recommendation(text: str) -> bool:
    keywords = (
        "추천", "어떤 약", "무슨 약", "뭐 먹", "뭘 먹", "복용", "사도 될",
        "괜찮", "알려줘", "알려 주", "도와줘", "도와 주",
    )
    return any(k in text for k in keywords)


def merge_user_input(base: UserInput, patch: UserInput) -> UserInput:
    return UserInput(
        symptoms=_unique(base.symptoms + patch.symptoms),
        current_drug_ids=_unique(base.current_drug_ids + patch.current_drug_ids),
        current_drug_names=_unique(base.current_drug_names + patch.current_drug_names),
        allergies=_unique(base.allergies + patch.allergies),
        conditions=_unique(base.conditions + patch.conditions),
        age=patch.age if patch.age is not None else base.age,
        gender=base.gender,
    )


def replace_primary_symptoms(
    base: UserInput,
    new_symptoms: List[str],
    *,
    user_text: str = "",
) -> UserInput:
    """대화 중 주 증상이 바뀌었을 때 증상 목록을 교체합니다."""
    picked = pick_primary_symptoms(new_symptoms, user_text)
    if not picked:
        return base
    return UserInput(
        symptoms=picked,
        current_drug_ids=list(base.current_drug_ids),
        current_drug_names=list(base.current_drug_names),
        allergies=list(base.allergies),
        conditions=list(base.conditions),
        age=base.age,
        gender=base.gender,
    )


def _apply_inline_declarations(text: str, patch: UserInput) -> None:
    """한 문장에 '알레르기 없음' 등 복합 진술을 반영 (pending_slot 없이)."""
    if not (text or "").strip():
        return
    if re.search(r"복용[^,.]{0,24}없", text) or re.search(r"먹[^,.]{0,12}없", text):
        patch.current_drug_ids = ["없음"]
        patch.current_drug_names = ["없음"]
    if re.search(r"알레르기[^,.]{0,16}없", text):
        patch.allergies = ["없음"]
    if re.search(r"기저[^,.]{0,24}없", text):
        patch.conditions = ["없음"]


def extract_slots_from_message(
    message: str,
    drugs: List[Drug],
    symptoms: List[Symptom],
    pending_slot: str | None = None,
) -> SlotExtractionResult:
    """자유 발화에서 증상/약물/알레르기/기저질환 슬롯을 추출합니다."""
    text = (message or "").strip()
    negative = _is_negative(text)

    extracted_symptoms = pick_primary_symptoms(
        _extract_symptoms(text, symptoms),
        text,
    )
    drug_ids, drug_names = _extract_drugs(text, drugs)
    extracted_allergies = _extract_allergies(text)
    extracted_conditions = _extract_conditions(text)

    patch = UserInput(symptoms=[])

    if extracted_symptoms:
        patch.symptoms = extracted_symptoms

    if drug_ids or drug_names:
        patch.current_drug_ids = drug_ids
        patch.current_drug_names = drug_names
    elif pending_slot == "current_meds" and not negative and len(text) >= 2:
        if any(cue in _normalize(text) for cue in CURRENT_MED_CUES) or extracted_symptoms:
            patch.current_drug_names = [text[:80]]

    if extracted_allergies:
        patch.allergies = extracted_allergies
    elif pending_slot == "allergies" and negative:
        patch.allergies = ["없음"]

    if extracted_conditions:
        patch.conditions = extracted_conditions
    elif pending_slot == "conditions" and negative:
        patch.conditions = ["없음"]
    elif pending_slot == "conditions" and not negative and len(text) >= 2:
        patch.conditions = [text[:80]]

    if pending_slot == "current_meds" and negative:
        patch.current_drug_ids = ["없음"]
        patch.current_drug_names = ["없음"]

    _apply_inline_declarations(text, patch)

    messages: List[str] = []
    if extracted_symptoms:
        messages.append(f"증상 추출: {', '.join(extracted_symptoms)}")
    if drug_names or drug_ids:
        messages.append(
            f"복용약 추출: {', '.join(drug_names + drug_ids)}"
        )
    if patch.allergies:
        messages.append(f"알레르기 반영: {', '.join(patch.allergies)}")
    if patch.conditions:
        messages.append(f"기저상태 반영: {', '.join(patch.conditions)}")

    return SlotExtractionResult(
        user_input=patch,
        extracted_symptoms=extracted_symptoms,
        extracted_drugs=drug_names + drug_ids,
        extracted_allergies=patch.allergies,
        extracted_conditions=patch.conditions,
        is_negative_answer=negative,
        wants_recommendation=_wants_recommendation(text),
        messages=messages,
    )
