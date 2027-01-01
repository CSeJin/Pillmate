"""질환 문서 분류 (#202, symptom-kind-v1)

국가건강정보포털 수집본에는 질환 설명 말고도 검사·시술 안내(폐기능검사·발치 등)와
생활·건강정보 글(「신체활동! 알려드리겠습니다!」·식사요법·환경 유해인자 등)이 섞여 있다.
신체계통이 지정되지 않은 전체 목록(ETC)까지 모으면서 늘어났다(#190 벡터 비교 Q11).

판단은 제목(질환명)과 본문 구간 이름으로만 한다. S3·DB에 닿지 않는 순수 함수.
질환이 아니라는 신호가 있을 때만 뺀다. 구간이 적은 질환·응급 페이지(동상·독극물 섭취·심낭염 등)는
질환 구간(증상·원인…)이 없어도 남긴다 (docs/symptom_docs.md 점검 결과).

  1. 특별 페이지(심근경색증·뇌졸중 등 메뉴 링크로만 있는 심뇌혈관·응급 페이지) → 질환
  2. 이름이 검사 꼴(…검사·검진·촬영·조영술·생검·내시경·스캔) → 검사·시술
  3. 구간 '치료의 적응증'(시술·치료 안내 양식: 발치·전신마취·항생제 등) → 검사·시술
  4. 생활 실천·행정 안내 구간(실천 방법·도움 및 지지·제공 절차·세부 내용·접종 대상/시기) → 생활·건강정보
  5. 이름이 생활·건강정보 꼴(…알려드리겠습니다!·…요법·식이영양·정상…·건강수칙·예방요령·접종·백신·
     흡연·음주·환경 유해인자 등) → 생활·건강정보
  6. 증상 구간 없이 검사 안내 구간(검사 목적·검사 준비 등) → 검사·시술
  7. 나머지 → 질환

약학정보원 질병정보는 원천 자체가 질병 목록이라 분류하지 않고 질환으로 둔다.
"""
from __future__ import annotations

import re

KIND_VERSION = "symptom-kind-v1"

DISEASE = "disease"
EXAM = "exam"
HEALTH_INFO = "health_info"
KIND_LABELS = {DISEASE: "질환", EXAM: "검사·시술", HEALTH_INFO: "생활·건강정보"}

# 근거 표시용: 구간 이름에 든 질환 구간 종류
DISEASE_SECTION_KEYS = ("증상", "원인", "진단", "치료", "합병증", "경과")

EXAM_NAME_RE = re.compile(r"(검사|검진|촬영|조영술|생검|내시경|스캔)(\s*\(.*\))?$")
EXAM_SECTION_RE = re.compile(r"검사\s*(방법|목적|과정|절차|전|후|결과|종류|대상|준비|적응증|검체|항목|장비)")
PROCEDURE_SECTION_RE = re.compile(r"치료의\s*적응증")
LIFE_SECTION_RE = re.compile(r"(실천\s*방법|도움\s*및\s*지지|제공\s*절차|세부\s*내용|접종\s*(대상|시기))")
LIFE_NAME_RE = re.compile(
    r"(알려드리겠습니다|요법$|식이영양|영양제|건강기능식품|^정상|건강수칙|예방요령|예방접종|백신|건강노화"
    r"|흡연|음주|전자담배|오염|미세먼지|라돈|중금속|수은|전자파|소음$|다이옥신|석면|환경|연소가스|배출물질"
    r"|화학물질|디지털|화장품|음료|다이어트\s*보조제|약물\s*복용)")

# 본문 '[구간] 내용' 에서 구간 이름만 ("| [위험 신호] [증상] …" 꼴의 위험 신호 문서 포함)
_SECTION_RE = re.compile(r"(?:^|\|)\s*(?:\[위험 신호\]\s*)?\[([^\[\]|]{1,40})\]")


def section_titles(text: str) -> list[str]:
    """ETL 문서 본문('질환명: X | [개요] … | [증상] …')에서 구간 이름을 순서대로"""
    seen, out = set(), []
    for t in _SECTION_RE.findall(text or ""):
        t = t.strip()
        if t and t != "위험 신호" and t not in seen:
            seen.add(t)
            out.append(t)
    return out


def disease_sections(titles) -> list[str]:
    """구간 이름에 든 질환 구간 종류 (DISEASE_SECTION_KEYS 순서)"""
    joined = " ".join(titles or [])
    return [k for k in DISEASE_SECTION_KEYS if k in joined]


def _first(regex, titles):
    return next((t for t in titles if regex.search(t)), None)


def classify(name: str, titles, brd_sid: str = "") -> tuple[str, str]:
    """(분류, 근거) — 분류는 DISEASE / EXAM / HEALTH_INFO"""
    name = (name or "").strip()
    titles = [t for t in (titles or []) if t]
    if str(brd_sid or "").startswith("special_"):
        return DISEASE, "특별 페이지"
    if EXAM_NAME_RE.search(name):
        return EXAM, "이름이 검사 꼴"
    if t := _first(PROCEDURE_SECTION_RE, titles):
        return EXAM, f"시술·치료 안내 구간({t})"
    if t := _first(LIFE_SECTION_RE, titles):
        return HEALTH_INFO, f"생활·안내 구간({t})"
    if m := LIFE_NAME_RE.search(name):
        return HEALTH_INFO, f"이름이 생활·건강정보 꼴({m.group(1)})"
    found = disease_sections(titles)
    if "증상" not in found and (t := _first(EXAM_SECTION_RE, titles)):
        return EXAM, f"검사 안내 구간({t})"
    return DISEASE, ("질환 구간 " + "·".join(found)) if found else "비질환 신호 없음"
