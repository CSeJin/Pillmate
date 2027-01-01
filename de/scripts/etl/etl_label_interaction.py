"""
[ETL 6] 허가정보 '사용상의 주의사항' → 성분 간 상호작용 후보 (규칙 기반)

목적
  DUR 병용금기(CONTRAINDICATED_WITH)에 없는 '병용 주의' 수준 상호작용(예: 이부프로펜 + 와파린)을
  허가 문서에서 추출해, 검수 후 Neo4j (:Ingredient)-[:INTERACTS_CAUTION]-(:Ingredient)로 적재하기 위한 중간 산출물.

입력 (load_graph.py와 같은 silver, 최신 날짜 또는 RUN_DATE)
  silver/drugs/drug_permit/        제품 + sections.caution (NB_DOC 평문)
  silver/drug_ingredients/         제품-주성분
  silver/dur_ingredient/{type}/    DUR 성분 (성분 코드·이름)
  silver/dur_ingredient/code_map/  원료코드 → DUR 성분코드
  → load_graph.GraphData로 성분 코드를 계산하므로 그래프의 Ingredient.code와 정확히 일치

규칙 (check_label_interactions.py 실행 결과로 확인한 문서 구조 기준)
  1) 주의사항을 조항('4. …상의할 것: ')으로 나누고, 조항 안을 번호 항목('5) …')으로 나눔
  2) 조항 제목으로 종류 판정
       복용/투여하지 말 것            → contra   (항목에 '투여 중/병용' 표현 + 상대 성분 필요)
                                     단, 금지 표현 없이 기전·결과만 적은 설명형 문장은 caution (#138, contra_form)
       상호작용 / 약물상호작용        → caution  (상대 성분만 있으면 됨)
       상의할 것 / 기타 주의 / 일반적 주의 / 제목 없음 → caution (항목에 '병용·작용 증강·농도 상승' 등 상호작용 표현 필요)
       경고·이상반응·임부·저장·행위 금지 등 → 사용 안 함
     ※ '(당뇨약, 항응고제 등 다른 약물을 투여 받고 있는 사람)' 같은 상담 권고 목록은
        상호작용 표현이 없으므로 제외됨 (아세트아미노펜 오탐의 원인)
  3) 항목의 단어를 그래프 성분명(염 이름 제거 별칭 포함)에 연결. '쿠마린계 항응혈제(와파린 등)'는 괄호 속 와파린으로 연결
  4) 같은 제품의 성분(자기 자신·복합제 동반 성분)은 상대에서 제외
  5) 주어 성분이 하나인 제품(단일제)만 지지 수로 셈. 복합제는 어느 성분의 문장인지 알 수 없어 참고 수로만 집계
  6) (주어 성분, 상대 성분, 관계)로 모아 지지 제품 수 / 단일제 수 = 비율 계산.
     일반·전문의약품 문서를 따로 계산해 한쪽이라도 기준 이상이면 candidate

출력
  --csv   검수용 CSV (기본 label_interactions_review.csv). review 열에 O/X를 적어 검수
  --upload  silver/label_interactions/<날짜>/batch_*.json 업로드 (적재 단계 입력)
  계열 사전은 silver/drug_classes(build_drug_classes.py --upload)를 읽음. --classes-file data/drug_classes.json이면 파일 (업로드 안 할 때만, #191)

사용법 (de/scripts/etl 에서)
  python etl_label_interaction.py                         # CSV만 생성 (S3 쓰기 없음)
  python etl_label_interaction.py --subject 이부프로펜     # 특정 주어 성분만 (규칙 점검용)
  python etl_label_interaction.py --min-support 3 --min-ratio 0.2 --review reviews.csv --upload
  검수 기록 reviews.csv와 검수 화면·빠른 그래프 반영은 docs/REVIEW.md (#145)

규칙 버전
  v6: '영향은 없었다·변화가 없었다·차이가 없었다'형 부정문 제외 (#137, 전후 차이는 ../checks/check_label_negation.py)
  v7: '복용하지 말 것' 조항의 설명형 문장(금지 표현 없이 기전·결과만)은 caution, 심각도는 문장 내용으로 (#138, ../checks/check_label_contra_form.py)
  v8: 근거 문장 선택 — 주장 없는 문장('일관된 증거는 없다') 뒤로, 결과·위험 표현과 주어 성분이 함께 있는 문장 우선 (#139, ../checks/check_label_evidence.py). 판정 변화 없음
  v9: 계열 표현('항응고제'·'비스테로이드성 소염진통제')을 data/drug_classes.json 별칭으로 계열 코드(C:계열)에 연결 (#142,
      ../checks/check_class_pairs.py). '(… 제외)' 괄호 속 성분은 계열의 제외 성분. 상호작용 표현 없는 상담 권고 목록은
      계열만 relation=consult로. 직접 성분 관계는 변화 없음. (계열 사전 업로드는 #191부터 build_drug_classes.py)
  v10: 주장 없는 문장('일관된 증거는 없다'·'함께 처방되었던 약물'·'투여량 조절은 필요하지 않다')은 부정으로, 중대한 결과 표현
       (근육병증·횡문근융해·QT 연장·토르사드·세로토닌 증후군·발작 역치)은 high, '섭취하지 않는다'는 금지 (#144, ../checks/check_label_v10.py)
  v11: 표본 검수(#144)의 X 원인 — 부정 표현 추가('영향은 예상되지 않는다'·'변하지 않았다'·'연구된 바 없다'·'유의하지는 않다'·
       '생각되지 않는다'·'평가된 적은 없다'·'임상시험이 있었다'·'유의한 상호작용 없이'), 같은 성분의 두 코드 제외,
       주어가 소속인 계열은 '다른 …'일 때만, 약이 아닌 말(ALT·글루쿠로노실트랜스퍼라제·체내 탄산수소염) 제외
       (../checks/check_label_v10.py --rules v11)
"""
import argparse
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from loguru import logger

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from load_graph import GraphData, TYPE_TO_GROUP, canon_ingredient, latest_items  # noqa: E402
from utils_s3 import silver_key, upload_json  # noqa: E402

SOURCE = "식약처 의약품 제품 허가정보 사용상의 주의사항 (규칙 추출)"
SOURCE_URL = "https://www.data.go.kr/data/15095677/openapi.do"
RULE_VERSION = "label-rules-v11"

# ─────────────────────────────────────
# 1. 조항 / 항목 분리
# ─────────────────────────────────────
# 'N. 제목: ' / '가. 제목: ' / '다른 약물과의 상호작용: '   ([가-하]는 한글 전체라 쓰면 안 됨)
ARTICLE_RE = re.compile(
    r"(?:^|\s)("
    r"(?:\d{1,2}|[가나다라마바사아자차카타파하])\.\s*[^:]{1,100}?"
    r"|(?:다른\s*)?(?:약물|의약품)?\s*(?:과의|와의)?\s*상호\s*작용[^:.]{0,10}"
    r")\s*:\s"
)
# 번호 항목 '1) ', '12) '  (날짜·용량 속 괄호와 구분하려고 앞이 공백/시작일 때만)
ITEM_RE = re.compile(r"(?:^|(?<=\s))(\(?\d{1,2}\))\s*")   # '1) ', '(1) '  ('①'은 한 약물 항목 안의 하위 설명이라 자르지 않음)

# 허가 원료명의 옛 표기·변형 → 현재 표기 (같은 성분이 다른 코드로 갈리는 것 방지)
SPELLING_VARIANTS = {
    "와르파린": "와파린", "아세타미노펜": "아세트아미노펜", "후로세미드": "푸로세미드",
    "아세틸살리실산": "아스피린",
}
_VARIANT_RE = re.compile("|".join(sorted(map(re.escape, SPELLING_VARIANTS), key=len, reverse=True)))


def normalize_spelling(text: str) -> str:
    return _VARIANT_RE.sub(lambda m: SPELLING_VARIANTS[m.group(0)], text or "")


def split_articles(text: str) -> list[tuple[str, str]]:
    marks = list(ARTICLE_RE.finditer(text or ""))
    if not marks:
        return [("", text or "")]
    out = [("", text[: marks[0].start()])] if marks[0].start() > 0 else []
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        out.append((m.group(1).strip(), text[m.end():end]))
    return out


def split_items(body: str) -> list[str]:
    parts = ITEM_RE.split(body or "")
    # split 결과: [앞부분, 번호, 본문, 번호, 본문, ...]
    items = [parts[0]] + [parts[i + 1] for i in range(1, len(parts) - 1, 2)]
    return [it.strip() for it in items if it and it.strip()]


def classify_article(title: str) -> str:
    t = re.sub(r"\s+", "", title)
    if "상호작용" in t:
        return "interaction"
    if "행위" in t:                                   # '…다음의 행위를 하지 말 것' (음주 등)
        return "skip"
    if re.search(r"(복용|투여|사용)하지말것|투여하지말|복용하지말", t):
        return "contra"
    if "상의" in t or "상담" in t:
        return "consult"
    if "일반적주의" in t or ("기타" in t and "주의" in t):
        return "other"
    if not t:
        return "untitled"
    return "skip"                                     # 경고·이상반응·임부·소아·고령자·저장·과량투여 등


# ─────────────────────────────────────
# 2. 항목 판정 표현
# ─────────────────────────────────────
INTERACTION_CUE = re.compile(
    r"병용|함께\s*(복용|투여|사용)|같이\s*(복용|투여|사용)|동시\s*(복용|투여)|상승\s*작용|상호\s*작용"
    r"|작용[을이가]?\s*(증강|증가|강화|감소|저하|감약|억제|약화)"
    r"|(혈중\s*)?농도[가를이]?\s*(증가|상승|감소|저하)"
)
TAKING_CUE = re.compile(r"(투여|복용|사용|치료)\s*(중|받고|하고)|병용")
# '출혈'만으로는 높음으로 보지 않음: 아세트아미노펜–와파린처럼 'INR 증가 보고, 정기 평가'인 문장까지 높음이 되므로
# 중증·위장관 출혈처럼 정도가 적힌 경우만 높음
HIGH_CUE = re.compile(r"독성|중증|중대한|치명|사망|심각|투여하지\s*않|금기|위험이\s*높|위험성이\s*높"
                      r"|위장관?\S{0,3}\s*출혈|(?:심한|대량)\s*출혈"
                      # 출혈 위험을 직접 경고하는 표현. 아세트아미노펜의 출혈의 위험도 증가될 수는 보통으로 둠
                      r"|출혈[의을이]?\s*(?:위험[을이]|위험성[을이]|조장|발생할\s*위험)|출혈을\s*(?:증가|증강)"
                      r"|항응고제의?\s*용량을\s*(?:줄|감량)")
# v10 (#144): 금지 조항 위치로 high였다가 #138 뒤 moderate가 된 중대한 결과 표현
#   심바스타틴+아미오다론(근육병증·횡문근융해), 포사코나졸+퀴니딘(QTc 연장·토르사드), 에스시탈로프람+트라마돌(발작 역치)
HIGH_CUE_V10 = re.compile(r"횡문근\s*융해|근육?\s*병증|근병증|토르사드|torsade|QTc?\s*(?:간격\s*)?(?:의\s*)?연장"
                          r"|세로토닌\s*증후군|생명을\s*위협|발작\s*역치|(?:경련성?\s*)?발작의?\s*위험", re.I)
V10_ENABLED = True             # check_label_v10.py가 v9 결과를 내려고 끔


def high_cue(text: str) -> bool:
    return bool(HIGH_CUE.search(text) or (V10_ENABLED and HIGH_CUE_V10.search(text)))


# '복용·투여하지 말 것' 조항 안 문장 모양 (#138). 조항 위치만으로 금지로 보지 않는다
#   ban      금지 표현이 있음            '…감소할 수 있으므로 함께 투여하지 않는다'          → contra
#   list     환자·약 목록                '아미오다론을 투여중인 환자', '항히스타민제: 아스테미졸, …' → contra
#   explain  금지 표현 없이 기전·결과만  '시클로스포린 : … 병용 투여로 신독성이 증가할 수 있다' → caution (심각도는 문장 내용)
CONTRA_BAN_CUE = re.compile(
    r"(?:투여|복용|사용|병용|투약)\s*(?:하|투여하)?지\s*(?:않|말)|(?:투여|복용|사용|병용)(?:투여)?(?:해서는|하여서는|하면)\s*안"
    r"|함께\s*(?:투여|복용|사용)하지|금기|병용\s*금"
)
CONTRA_BAN_CUE_V10 = re.compile(r"섭취하지\s*(?:않|말)")   # v10: 세인트존스워트 함유 식품을 섭취하지 않는다
CONTRA_PATIENT_CUE = re.compile(
    r"(?:투여|복용|사용|치료|병용|투약)\s*(?:중인|중의|중|받고\s*있는|하고\s*있는|받는|하는)\s*(?:환자|사람)"
    r"|병용\s*(?:투여|치료|요법)?\s*(?:환자|중인)"
)
CONTRA_EXPLAIN_CUE = re.compile(
    r"(?:증가|상승|감소|저하|억제|유발|연장|증강|강화|약화|감약|초래|야기)"
    r"(?:할|될|시킬|시키|하며|하고|되며|되고|한다|된다|하였|되었|시켰|시켜|하여|되어|하는|되는|하므로|되므로|함\.|됨\.)"
    r"|(?:위험|가능성)(?:이|을|성이|성을)?\s*(?:있|증가|높|커)|나타날\s*수|일으킬\s*수|보고되었|보고된|관찰되었|배\s*(?:더|증가|높)"
)
CONTRA_LIST_TERMS = 5          # 한 문장에 약이 이만큼 연결되면 금기 표·목록 (리토나비르 금기 표, QT 연장 약물 목록)
CONTRA_FORM_ENABLED = True     # check_label_contra_form.py가 v6 결과를 내려고 끔


def contra_form(sent: str, n_terms: int = 1) -> str:
    """'복용하지 말 것' 조항 안 문장 → 'ban' / 'list' / 'explain'. 애매하면 list(금지 유지)"""
    if CONTRA_BAN_CUE.search(sent) or (V10_ENABLED and CONTRA_BAN_CUE_V10.search(sent)):
        return "ban"
    if CONTRA_PATIENT_CUE.search(sent) or n_terms >= CONTRA_LIST_TERMS:
        return "list"
    return "explain" if CONTRA_EXPLAIN_CUE.search(sent) else "list"


EFFECT_TAGS = [
    ("출혈", r"출혈|항응고\s*작용|INR|프로트롬빈"),
    ("독성 증가", r"독성"),
    ("작용 증강", r"작용[을이가]?\s*(증강|증가|강화)|상승\s*작용"),
    ("작용 감소", r"작용[을이가]?\s*(감소|저하|감약|억제|약화)"),
    ("혈중농도 상승", r"농도[가를이]?\s*(증가|상승)"),
    ("혈중농도 저하", r"농도[가를이]?\s*(감소|저하)"),
    ("신장", r"신장|신기능|신독성"),
    ("위장관", r"위장|궤양"),
    ("저혈당", r"저혈당"),
    ("QT·부정맥", r"QT|부정맥"),
    ("세로토닌 증후군", r"세로토닌"),
    ("중추신경", r"경련|진정|졸음|중추"),
]
EFFECT_RES = [(name, re.compile(p)) for name, p in EFFECT_TAGS]

# ─────────────────────────────────────
# 3. 성분명 사전 (그래프 성분 → 텍스트 단어)
# ─────────────────────────────────────
SALT_WORDS = sorted([
    "염산염", "황산염", "질산염", "인산염", "초산염", "아세트산염", "말레산염", "메실산염", "베실산염", "토실산염",
    "타르타르산염", "시트르산염", "구연산염", "푸마르산염", "숙신산염", "브롬화수소산염", "브롬화물", "염화물",
    "트로메타민", "나트륨", "칼륨", "칼슘", "마그네슘", "아연", "리신", "아르기닌", "메글루민", "수화물", "무수물",
    "이수화물", "삼수화물", "일수화물", "에스테르", "염",
], key=len, reverse=True)
# 성분이지만 주의사항 문장에서 흔히 일반 단어로 쓰여 오연결되는 것
STOP_TERMS = {"에탄올", "알코올", "정제수", "포도당", "유당", "염화나트륨", "카페인무수물", "비타민", "칼슘", "마그네슘",
              "나트륨", "칼륨", "아연", "철", "산소", "물", "이소프로판올", "글리세린", "전분", "설탕", "젤라틴",
              "프로테아제", "주사침", "암모니아"}          # 'HIV 프로테아제 억제제', 기구·검사 단어
# 염 이름을 떼면 남는 무기 화합물 앞부분 → 성분명으로 쓰면 다른 문장에 오연결 ('수산화마그네슘' → '수산화')
INORGANIC_BASES = {"수산화", "탄산", "탄산수소", "산화", "과산화", "염화", "황산", "질산", "인산", "초산", "구연산",
                   "시트르산", "젖산", "글루콘산", "아세트산", "규산", "브롬화", "요오드화", "불화"}
JOSA = sorted(["과의", "와의", "과는", "와는", "으로", "과", "와", "을", "를", "은", "는", "이", "가", "의", "에", "로",
               "등", "만", "도", "제제", "함유", "투여", "복용", "병용"], key=len, reverse=True)
TOKEN_RE = re.compile(r"[가-힣A-Za-z0-9]+")
MIN_TERM = 3


def strip_salt(name: str) -> str:
    for s in SALT_WORDS:
        if name.endswith(s) and len(name) - len(s) >= MIN_TERM:
            base = name[: -len(s)]
            return name if base in INORGANIC_BASES else base
    return name


def build_term_index(g: GraphData) -> dict[str, set]:
    """한글 성분명(정규화) + 염 제거 이름 → 성분 코드. DUR 코드(D…)가 있으면 그 이름은 D코드만 가리킴"""
    raw: dict[str, set] = defaultdict(set)
    for code, e in g.ingredients.items():
        for n in {e["name_kor"], *e["aliases"]}:
            if not n or not re.search(r"[가-힣]", n):
                continue
            c = normalize_spelling(canon_ingredient(n))
            for term in {c, strip_salt(c)}:
                if len(term) >= MIN_TERM and term not in STOP_TERMS and term not in INORGANIC_BASES:
                    raw[term].add(code)
    index = {}
    for term, codes in raw.items():
        d = {c for c in codes if not c.startswith(("M:", "N:"))}
        index[term] = d or codes
    return index


def token_candidates(tok: str) -> list[str]:
    out, cur = [tok], tok
    for _ in range(3):                                  # 조사·접미어를 최대 3번 떼어 봄: '메토트렉세이트와는' → '메토트렉세이트'
        for j in JOSA:
            if cur.endswith(j) and len(cur) - len(j) >= MIN_TERM:
                cur = cur[: -len(j)]
                out.append(cur)
                break
        else:
            break
    return out


def link_terms(text: str, index: dict[str, set]) -> dict[str, set]:
    """문장 → {문장 속 단어: 성분 코드들}"""
    found: dict[str, set] = {}
    for tok in TOKEN_RE.findall(normalize_spelling(text)):
        for cand in token_candidates(tok):
            if cand in index:
                found[cand] = index[cand]
                break
    return found


# ─────────────────────────────────────
# 계열 표현 (label-rules-v9, #142): '항응고제(와파린 등)'의 '항응고제' → 계열 C:항응고제
# ─────────────────────────────────────
CLASS_PATH = Path(__file__).resolve().parents[3] / "data" / "drug_classes.json"
# 계열 사전 출처: 명령줄 실행(main)은 silver/drug_classes (build_drug_classes.py --upload, #191),
# 모듈을 가져다 쓰는 점검 스크립트·테스트는 저장소 파일. main의 --classes-file로 파일을 지정할 수 있음
CLASS_SOURCE: str | Path = CLASS_PATH
CLASS_PREFIX = "C:"
CLASS_LINKING = True           # check_class_pairs.py가 v8 결과(계열 없음)를 내려고 끔
_class_data: dict | None = None


def class_data() -> dict:
    """계열 사전 (build_drug_classes.py 결과). CLASS_SOURCE가 "silver"면 silver/drug_classes(RUN_DATE 폴더 우선),
    아니면 그 파일. 없으면 계열 인식 안 함"""
    global _class_data
    if _class_data is None:
        if CLASS_SOURCE == "silver":
            _class_data = {"version": "silver/drug_classes", "classes": latest_items("silver/drug_classes/")}
        else:
            path = Path(CLASS_SOURCE)
            _class_data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"classes": []}
        if not _class_data["classes"]:
            logger.warning(f"  계열 사전 없음({CLASS_SOURCE}) → 계열 표현을 인식하지 않음")
        else:
            logger.info(f"  계열 사전 {CLASS_SOURCE}: 계열 {len(_class_data['classes'])}개")
    return _class_data


def class_aliases(classes: list[dict]) -> list[tuple[str, str]]:
    """(공백 지운 소문자 별칭, 계열 코드), 긴 별칭 먼저 (build_drug_classes.alias_keys와 같은 정규화)"""
    keys = [(re.sub(r"\s+", "", normalize_spelling(a)).lower(), CLASS_PREFIX + c["name"]) for c in classes for a in c["aliases"]]
    return sorted({k for k in keys if k[0]}, key=lambda x: -len(x[0]))


_alias_cache: list | None = None


def class_terms(text: str, aliases: list[tuple[str, str]] | None = None) -> dict[str, set]:
    """문장 → {별칭: {계열 코드}}. 공백을 지운 문장에서 긴 별칭부터, 이미 잡힌 자리와 겹치지 않게
    ('티아지드계 이뇨제'는 티아지드계만, '경구용 항응고제'는 항응고제)"""
    global _alias_cache
    if aliases is None:
        if _alias_cache is None:
            _alias_cache = class_aliases(class_data()["classes"])
        aliases = _alias_cache
    flat = re.sub(r"\s+", "", normalize_spelling(text)).lower()
    taken = [False] * len(flat)
    found: dict[str, set] = {}
    for alias, code in aliases:
        start = flat.find(alias)
        while start >= 0:
            end = start + len(alias)
            if not any(taken[start:end]):
                taken[start:end] = [True] * len(alias)
                found.setdefault(alias, set()).add(code)
            start = flat.find(alias, end)
    return found


def is_class(code: str) -> bool:
    return code.startswith(CLASS_PREFIX)


_class_members: dict[str, set] | None = None


def class_members() -> dict[str, set]:
    """C:계열 → 소속 성분 코드"""
    global _class_members
    if _class_members is None:
        _class_members = {CLASS_PREFIX + c["name"]: {m["code"] for m in c.get("members", [])} for c in class_data()["classes"]}
    return _class_members


def base_names(name: str) -> set[str]:
    """'피페라실린나트륨·타조박탐나트륨(8:1)' → {피페라실린, 타조박탐} (염·수화물·괄호를 뗀 성분 이름)"""
    parts = re.split(r"[·/+,]", re.sub(r"\([^)]*\)", "", name or ""))
    return {strip_salt(normalize_spelling(canon_ingredient(p))) for p in parts if p.strip()}


SELF_OTHER_RE = re.compile(r"다른|기타")
# 여러 계열을 묶은 계열은 주어가 소속이어도 경고가 다른 소속 약을 가리킴 ('가바펜틴과 마약류를 포함한 중추신경계 억제제의 병용투여')
SELF_OK_CLASSES = {CLASS_PREFIX + "중추신경억제제"}


def skip_self(g, subj: str, partner: str, evidence: str) -> bool:
    """v11: 자기 자신 관계. ① 같은 성분의 다른 코드('수크랄페이트수화물' → '수크랄페이트')
    ② 주어가 그 계열 소속인데 문장이 '다른 …'·'기타 …'를 말하지 않음 ('이 약을 포함한 비스테로이드성 소염진통제를 …')"""
    if is_class(partner):
        return partner not in SELF_OK_CLASSES and subj in class_members().get(partner, set()) \
            and not SELF_OTHER_RE.search(evidence or "")
    name = lambda c: g.ingredients.get(c, {}).get("name_kor", "")  # noqa: E731
    a, b = base_names(name(subj)), base_names(name(partner))
    return bool(a and b and (a & b))


# '…등과의 시험에서 임상적으로 유의한 약물상호작용은 발견되지 않았다' 처럼 상호작용이 '없다'고 확인된 약 목록
NEGATION_RE = re.compile(
    r"상호\s*작용[은이을]?\s*(?:[가-힣]{0,6}\s*)?(?:없|발견되지\s*않|관찰되지\s*않|나타나지\s*않|보이지\s*않|밝혀진\s*바가?\s*없|확인되지\s*않)"
    r"|영향을\s*(?:[가-힣]{0,4}\s*)?(?:주지|미치지|끼치지|받지)(?:는|도)?\s*않"
    r"|영향[은을]?\s*받지(?:는|도)?\s*않"
    r"|저해(?:하지|시키지)(?:는|도)?\s*않"   # 대사를 저해하지 않으며
    r"|유의한\s*(?:변화|차이|영향)[가는이은]?\s*(?:없|관찰되지\s*않|나타나지\s*않)"
    r"|임상적으로\s*(?:유의하지|의미\s*있지|중요하지)\s*않"
    r"|(?:증가|감소|연장|변화|저하|상승)(?:시키지|하지)\s*않(?!도록|게|아야)"   # '…증가시키지 않았다' ('않도록' 지시문은 제외)
    r"|(?:확률|가능성)이\s*낮"                                       # '중요한 경쟁을 할 확률이 낮다'
)
# v6 (#137): '…AUC 또는 Cmax에 영향은 없었습니다'(아픽사반–파모티딘), '변화가 없었다', '차이가 없었다' 처럼 '없다'로 끝나는 부정.
# 한 문장에 다른 약의 증가·위험이 섞이거나('A는 1.3배 증가, B는 차이가 없었다', '변화가 없거나 40%까지 증가')
# 표를 펼친 문장(↔ ↑ ↓)이면 부정으로 보지 않는다 (애매하면 주의로 남김). '없는지 확인'·'없도록'·'없으면'은 지시문
_NOT_DIRECTIVE = r"(?!는지|도록|으면|거나)"
NEGATION_V6_RE = re.compile(
    r"영향[은이을도]?\s*(?:[가-힣]{0,4}\s*)?(?:없" + _NOT_DIRECTIVE + r"|(?:관찰|확인)되지\s*않|나타나지\s*않|보이지\s*않)"
    r"|(?:변화|차이)[가는이은도]?\s*(?:[가-힣]{0,4}\s*)?(?:없" + _NOT_DIRECTIVE + r"|관찰되지\s*않|나타나지\s*않|보이지\s*않)"
)
V6_MIXED_RE = re.compile(r"[↔↑↓]|없거나")
V6_ENABLED = True                                       # check_label_negation.py가 v5 결과를 내려고 끔
# 부정 뒤에 반전되어 경고가 이어지면 (영향을 주지는 않았지만, … 출혈의 위험을 증가) 부정문으로 보지 않음
CONTRAST_RE = re.compile(r"(?:지만|으나|었으나|았으나|그러나|하지만|반면)")
RISK_AFTER_RE = re.compile(r"증가|위험|출혈|주의|모니터링|조절|감소|저하|나타날\s*수|현저|독성")
# 성분 이름이지만 검사·기전 용어로 쓰인 경우 (내인적 트롬빈 잠재성, 트롬빈 시간, 직접 트롬빈 억제제)
CONTEXT_STOP_RE = re.compile(r"(?:내인적\s*)?트롬빈\s*(?:잠재성|생성|시간|활성|억제|수용체|길항)")
# v11: 약 이름과 같은 말이 검사 수치·효소·체내 물질로 쓰인 경우 ('알라닌 아미노전이효소', '우리딘 5\'-디포스포-글루쿠로노실트랜스퍼라제')
CONTEXT_STOP_V11_RE = re.compile(r"(?:알라닌|아스파라긴산)\s*아미노\s*전이\s*효소|우리딘\s*5\S{0,3}\s*-?\s*디포스포"
                                 r"|(?:분비된|내인성|체내의?)\s*탄산수소염")


# v10 (#144): 주의를 주장하지 않는 문장 → 상대 약을 지지로 세지 않음
#   '아스피린과의 병용이 … 위험을 감소시킬 수 있다는 일관된 증거는 없다' (#139 주장 없는 근거 188행)
#   '임상시험시에 함께 처방되었던 약물로는 … 비스테로이드성 소염제 …' (몬테루카스트 → NSAIDs, #142)
#   '이뇨제를 병용하는 환자에서 이 약의 투여량 조절은 필요 하지 않다' (플루코나졸 → 이뇨제, #142)
#   '… 기타 중추신경억제제와의 병용투여에 대해서는 평가 분석되지 않았다' (토피라메이트)
# 같은 문장에서 대조(…지만·…나) 뒤에 위험 표현이 오면 부정으로 보지 않음 (v5와 같은 예외)
NEGATION_V10_RE = re.compile(
    r"(?:증거|근거|자료)[는가]?\s*(?:없|부족|불충분)|알려져\s*있지\s*않|확립되지\s*않|밝혀지지\s*않|연구되지\s*않"
    r"|함께\s*(?:처방|투여|사용)\s*되었던\s*약"
    r"|(?:용량|투여량|용량의)\s*조절[은이]?\s*(?:필요\s*하지\s*않|필요하지\s*않|필요\s*없|요구되지\s*않)"
    r"|평가\s*(?:분석)?\s*되지\s*않"
    r"|(?:연구|시험)[은는이가]?\s*(?:수행된\s*바\s*(?:가\s*)?없|수행되지\s*않|실시되지\s*않)"   # '상호작용 연구는 수행된 바 없다'
)
# v11 (#144 표본 X 원인): 놓친 부정 표현
NEGATION_V11_RE = re.compile(
    r"(?:영향|상호\s*작용)[은이을]?\s*(?:[가-힣]{0,6}\s*)?예상되지\s*않|(?:약동학|약물동태)[은이]?\s*[^.]{0,80}?변하지\s*않"
    r"|연구된\s*바\s*(?:가\s*)?없|영향을\s*나타내지\s*않|유의하지(?:는|도)\s*않|(?:것으로|하는\s*것으로)\s*생각되지\s*않"
    r"|평가된\s*적[은이]?\s*없|상호\s*작용에\s*대한\s*임상\s*시험이\s*있었|유의한\s*(?:유해\s*)?상호\s*작용\s*(?:없|은\s*없|이\s*없)"
)
V11_ENABLED = True             # check_label_v10.py --rules v11 이 v10 결과를 내려고 끔


V10_CLAIM_AFTER_RE = re.compile(RISK_AFTER_RE.pattern + r"|안\s*된|않는다|않아야|말\s*것|권장되지|피해야|피한다|금기")


def negation_kind(sent: str) -> str | None:
    """'v5' (v5 규칙의 부정) / 'v6' (v6에서 추가된 '없다'형 부정) / 'v10' (주장 없는 문장) / None"""
    last = None
    for last in NEGATION_RE.finditer(sent):
        pass
    if last:
        rest = sent[last.end():]
        c = CONTRAST_RE.search(rest)
        if not (c and RISK_AFTER_RE.search(rest[c.end():])):
            return "v5"
    if V6_ENABLED and NEGATION_V6_RE.search(sent) and not RISK_AFTER_RE.search(sent) and not V6_MIXED_RE.search(sent):
        return "v6"
    if V10_ENABLED and not V6_MIXED_RE.search(sent):           # 표(↔↑↓)는 제외 (토피라메이트 상호작용 표)
        last = None
        for last in NEGATION_V10_RE.finditer(sent):
            pass
        if V11_ENABLED:
            for m in NEGATION_V11_RE.finditer(sent):
                if last is None or m.end() > last.end():
                    last = m
        # 걸린 표현 뒤에 위험·금지 표현이 오면 주장 있는 문장 ('…알려져 있지 않기 때문에 이 약은 … 투여해서는 안 된다').
        # '확립되지 않았다'류는 '…복용하는 환자' 목록 문장이면 금기 목록 (실데나필 '질산염 제제를 복용하는 환자')
        if last and not V10_CLAIM_AFTER_RE.search(sent[last.end():]) \
                and not (NO_CLAIM_RE.fullmatch(last.group(0)) and CONTRA_PATIENT_CUE.search(sent)):
            return "v10"
    return None


def is_negated(sent: str) -> bool:
    return negation_kind(sent) is not None


EXCLUDE_PAREN_RE = re.compile(r"\(([^()]{1,60}?)\s*제외\s*\)")       # '비스테로이드소염제(아세틸살리실산 제외)'
LIST_START_RE = re.compile(r"^[:\-·•①-⑳]")                            # 앞 문장에 이어지는 목록
PHARMACEUTICAL_RE = re.compile(r"배합\s*(?:주의|변화|금기)|약포지|변색")   # 조제(배합) 주의: 복용 상호작용 아님
SENTENCE_SPLIT_RE = re.compile(r"(?<=다\.)\s*|(?<=\.)\s+(?=[가-힣A-Z(])|[;•●]")


def sentences(item: str) -> list[str]:
    return [x.strip() for x in SENTENCE_SPLIT_RE.split(item) if x and x.strip()]


TABLE_CELL_RE = re.compile(r"^[^.:*]{1,30}?\s*\*\s*[^.:*]{1,15}:\s*")      # 표를 펼친 '와파린 * 임상적 영향: ' 머리
TABLE_MARK_RE = re.compile(r"\s*\*\s*[^.:*]{1,15}:\s*")                      # 문장 중간의 '* 중재: '


def tidy_evidence(text: str) -> str:
    """근거 문장 정리: 표 머리·별표 칸 표시·앞 번호를 걷어 읽히는 문장으로"""
    t = re.sub(r"\s+", " ", text or "").strip()
    t = TABLE_CELL_RE.sub("", t)
    t = TABLE_MARK_RE.sub(" ", t)
    t = re.sub(r"^(?:[-·•]|\(?\d{1,2}\)|[①-⑳])\s*", "", t)
    return t.strip()


def evidence_around(sentence: str, term: str, width: int = 250) -> str:
    """근거: 상대 약이 나오는 문장. 길면 약 이름 주변만"""
    s = tidy_evidence(sentence)
    if len(s) <= width:
        return s
    i = normalize_spelling(s).find(term)
    if i < 0:
        return s[:width] + "…"
    lo = max(0, i - width // 2)
    return ("…" if lo else "") + s[lo: lo + width] + ("…" if lo + width < len(s) else "")


def link_item(item: str, index: dict[str, set]) -> tuple[dict[str, tuple[set, str, str, set]], int]:
    """항목 → ({단어: (성분·계열 코드들, 근거 문장, 금지 조항 문장 모양, 제외 성분)}, 부정문으로 제외한 단어 수)
    계열('항응고제' → C:항응고제)의 제외 성분은 같은 문장의 '(… 제외)' 괄호 속 성분 ('비스테로이드소염제(아세틸살리실산 제외)')"""
    found: dict[str, tuple[set, str]] = {}
    negated = 0
    prev_negated = False
    for sent in sentences(item):
        kind = negation_kind(sent)
        is_neg = bool(kind) or (prev_negated and bool(LIST_START_RE.match(sent)))
        prev_negated = is_neg and kind not in ("v6", "v10")   # v6·v10 부정은 다음 목록 항목(① 항응고제 …)으로 넘기지 않음
        # '(… 제외)' 안의 약과 검사 용어로 쓰인 성분명('트롬빈 잠재성')은 상대에서 뺌
        clean = CONTEXT_STOP_RE.sub(" ", EXCLUDE_PAREN_RE.sub(" ", sent))
        if V11_ENABLED:
            clean = CONTEXT_STOP_V11_RE.sub(" ", clean)
        terms = link_terms(clean, index)
        n_direct = len(terms)                       # 금기 표·목록 판단(contra_form)은 v8과 같게 성분 수로만
        excluded: set = set()
        if CLASS_LINKING:
            cls = class_terms(clean)
            if cls:
                # 계열 키는 'C:별칭' → 같은 말이 성분 이름이기도 할 때('리튬'·'인슐린') 다른 문장의 성분 관계를 가리지 않음
                terms = {**terms, **{CLASS_PREFIX + k: v for k, v in cls.items() if k not in terms}}
                for inner in EXCLUDE_PAREN_RE.findall(sent):
                    for codes in link_terms(inner, index).values():
                        excluded |= codes
        if not terms:
            continue
        if is_neg:
            negated += len(terms)
            continue
        for t, codes in terms.items():
            ex = excluded if any(is_class(c) for c in codes) else set()
            shown = t[len(CLASS_PREFIX):] if is_class(t) else t
            found.setdefault(t, (codes, evidence_around(sent, shown), contra_form(sent, max(n_direct, 1)), ex))
    return found, negated


# ─────────────────────────────────────
# 4. 추출
# ─────────────────────────────────────
def extract(products: list[dict], g: GraphData, index: dict[str, set], include_inactive: bool,
            subject_filter: str | None):
    seq_codes: dict[str, set] = defaultdict(set)
    for (seq, code) in g.contains:
        seq_codes[seq].add(code)

    pairs: dict[tuple, dict] = {}
    single_total: Counter = Counter()          # (주어 성분, 문서 구분)별 '주의사항이 있는 단일제' 수 (비율 분모)
    combo_total: Counter = Counter()           # 주어 성분별 '주의사항이 있는 복합제' 수 (복합제 지지 비율 분모)
    unlinked: Counter = Counter()
    stats: Counter = Counter()
    term_cache: dict[str, dict] = {}

    for p in products:
        m = p.get("metadata", {})
        seq = m.get("item_seq")
        caution = (p.get("sections") or {}).get("caution") or ""
        if not seq or not caution:
            stats["주의사항 없음"] += 1
            continue
        if not include_inactive and not (m.get("is_active") and m.get("is_finished_drug")):
            stats["취소·원료 제외"] += 1
            continue
        subjects = seq_codes.get(seq, set())
        if not subjects:
            stats["성분 매핑 없음"] += 1
            continue
        single = len(subjects) == 1
        label = "rx" if "전문" in (m.get("etc_otc") or "") else "otc"   # 일반/전문의약품 문서는 형식·내용 범위가 달라 따로 셈
        if subject_filter:
            wanted = {c for c in subjects if subject_filter in g.ingredients.get(c, {}).get("name_kor", "")}
            if not wanted:
                continue
        else:
            wanted = subjects
        if single:
            for c in wanted:
                single_total[(c, label)] += 1
        else:
            for c in wanted:
                combo_total[(c, label)] += 1
        stats["처리 제품"] += 1

        for title, body in split_articles(caution):
            kind = classify_article(title)
            if kind == "skip":
                continue
            for item in split_items(body):
                if PHARMACEUTICAL_RE.search(item):
                    stats["조제(배합) 주의 제외"] += 1
                    continue
                has_cue = bool(INTERACTION_CUE.search(item))
                if kind == "contra" and not TAKING_CUE.search(item):
                    continue
                # 상호작용 표현 없는 상담 권고 목록('항응고제 등 다른 약물을 투여 받고 있는 사람')은 계열만, 관계 consult (#142)
                class_only = kind in ("consult", "other", "untitled") and not has_cue
                if class_only and not (CLASS_LINKING and TAKING_CUE.search(item)):
                    continue
                if item not in term_cache:
                    term_cache[item] = link_item(item, index)
                found, negated = term_cache[item]
                # 복합제에서 항목이 주어 성분을 직접 부르는지 (예: '아세트아미노펜을 장기간 복용시 와파린과…')
                named = {c for cs, *_ in found.values() for c in cs & subjects}
                stats["부정문으로 제외한 언급"] += negated
                linked = {t: (cs - subjects, ev, form, ex) for t, (cs, ev, form, ex) in found.items()}
                if class_only:
                    linked = {t: ({c for c in v[0] if is_class(c)}, *v[1:]) for t, v in linked.items()}
                linked = {t: v for t, v in linked.items() if v[0]}
                if not linked:
                    if has_cue and not class_only:
                        for w in re.findall(r"[가-힣]{2,12}(?:제|약)(?=[\s,.(·)]|$)", item):
                            unlinked[w] += 1
                    continue
                for term, (partner_codes, evidence, form, excluded) in linked.items():
                    # 금지 조항이라도 설명형 문장(금지 표현 없이 기전·결과만)은 주의로 (#138)
                    relation = "contra" if kind == "contra" and not (CONTRA_FORM_ENABLED and form == "explain") else "caution"
                    if class_only:
                        relation = "consult"
                    if kind == "contra" and relation == "caution":
                        stats["금지 조항 설명형 → 주의"] += 1
                    # 심각도·효과는 그 약이 나온 문장 기준 (긴 표에서 다른 약의 '출혈'이 옮겨붙지 않게)
                    severity = "high" if relation == "contra" or high_cue(evidence) else "moderate"
                    effects = [name for name, rx in EFFECT_RES if rx.search(evidence)]
                    for subj in wanted:
                        for partner in partner_codes:
                            if V11_ENABLED and skip_self(g, subj, partner, evidence):
                                stats["자기 자신 관계 제외 (v11)"] += 1
                                continue
                            key = (subj, partner, relation)
                            e = pairs.setdefault(key, {
                                "single": set(), "single_by": defaultdict(set), "combo": set(), "combo_named": set(),
                                "combo_named_by": defaultdict(set), "named_effects": Counter(),
                                "named_severity": "moderate", "evidence_seq": {},
                                "named_evidence": Counter(), "terms": Counter(), "evidence": Counter(),
                                "effects": Counter(), "severity": "moderate", "articles": Counter(),
                                "excluded": Counter(), "mentions": 0,
                            })
                            if is_class(partner):
                                e["mentions"] += 1
                                e["excluded"].update(excluded)
                                stats["계열 언급"] += 1
                            (e["single"] if single else e["combo"]).add(seq)
                            if single:
                                e["single_by"][label].add(seq)
                            elif subj in named:
                                # 복합제는 다른 성분 때문에 적힌 문장일 수 있어, 주어 성분 이름이 같은 항목에 있을 때만 근거로 셈
                                e["combo_named"].add(seq)
                                e["combo_named_by"][label].add(seq)
                                e["named_effects"].update(effects)
                                if severity == "high":
                                    e["named_severity"] = "high"
                                e["named_evidence"][evidence] += 1
                            e["terms"][term] += 1
                            e["evidence"][evidence] += 1
                            e["evidence_seq"].setdefault(evidence, seq)     # 이 문장이 나온 문서 (출처 표시용)
                            e["effects"].update(effects)
                            e["articles"][kind] += 1
                            if severity == "high":
                                e["severity"] = "high"
                stats["추출 항목"] += 1
    return pairs, (single_total, combo_total), unlinked, stats


# 근거 문장 선택 (#139). 판정(관계·심각도·candidate)에는 쓰지 않고 표시용으로만 고른다
# 주장이 없는 문장: '아스피린과의 병용이 … 위험을 감소시킬 수 있다는 일관된 증거는 없다'(소염진통제 공통 문장)
NO_CLAIM_RE = re.compile(r"(?:증거|근거|자료)[는가]?\s*(?:없|부족|불충분)|알려져\s*있지\s*않|확립되지\s*않|밝혀지지\s*않|연구되지\s*않")
EVIDENCE_CONTENT_RE = re.compile(
    r"증가|상승|감소|저하|증강|강화|약화|억제|연장|유발|초래|위험|독성|출혈|주의|감량|조절|모니터|나타날\s*수|일으킬\s*수"
)
SUBJECT_SELF_RE = re.compile(r"이\s*약|본\s*제|이\s*제제")
EVIDENCE_RANKING = True        # check_label_evidence.py가 v7 결과(가장 많이 나온 문장)를 내려고 끔


def evidence_score(ev: str, n: int, subject_terms=frozenset(), effects=frozenset()) -> tuple:
    """근거 후보 순위 (클수록 앞)
    ① 주장이 있음 ② 그 쌍의 주된 효과(출혈 등)를 말함 ③ 심각 표현 ④ 결과·위험 표현
    ⑤ 표 머리·잘린 조각이 아님 ⑥ 결과 표현과 함께 주어 성분(또는 '이 약')이 나옴 ⑦ 나온 횟수"""
    norm = normalize_spelling(ev)
    content = bool(EVIDENCE_CONTENT_RE.search(ev))
    return (not NO_CLAIM_RE.search(ev),
            any(rx.search(ev) for name, rx in EFFECT_RES if name in effects),
            high_cue(ev),
            content,
            not (ev.startswith("…") or "<표" in ev),
            content and bool(SUBJECT_SELF_RE.search(ev) or any(t in norm for t in subject_terms)),
            len(ev) >= 20,
            n)


def evidence_rank(ev: str, subject_terms=frozenset(), effects=frozenset()) -> int:
    """evidence_score의 횟수 앞부분을 정수로 (load_graph가 두 방향 근거 중 앞에 둘 문장을 고를 때 씀)"""
    return int("".join("1" if x else "0" for x in evidence_score(ev, 0, subject_terms, effects)[:-1]), 2)


def pick_evidence(*counters: Counter, subject_terms=frozenset(), effects=frozenset()) -> str:
    """근거 문장. 앞 counter부터 보고, 20자 이상 문장이 있는 첫 counter에서 evidence_score가 가장 큰 문장.
    v7(EVIDENCE_RANKING 끔): 가장 많이 나온 문장"""
    for c in counters:
        long = [(ev, n) for ev, n in c.most_common() if len(ev) >= 20]
        if not long:
            continue
        if not EVIDENCE_RANKING:
            return long[0][0]
        return max(long, key=lambda x: evidence_score(x[0], x[1], subject_terms, effects))[0]
    for c in counters:
        if c:
            return c.most_common(1)[0][0]
    return ""


def subject_terms_of(g: GraphData, code: str) -> set[str]:
    """주어 성분이 문장에 나올 때의 이름 (build_term_index와 같은 정규화)"""
    e = g.ingredients.get(code, {})
    out = set()
    for n in {e.get("name_kor"), *(e.get("aliases") or [])}:
        if n and re.search(r"[가-힣]", n):
            c = normalize_spelling(canon_ingredient(n))
            out |= {t for t in (c, strip_salt(c)) if len(t) >= MIN_TERM}
    return out


def summarize(pairs, totals, g: GraphData, min_support: int, min_ratio: float) -> list[dict]:
    single_total, combo_total = totals if isinstance(totals, tuple) else (totals, Counter())
    rows = []
    sterms: dict[str, set] = {}
    for (subj, partner, relation), e in pairs.items():
        if subj not in sterms:
            sterms[subj] = subject_terms_of(g, subj)
        st = sterms[subj]
        top_effects = {k for k, _ in (e["effects"] if e["single"] else e["named_effects"]).most_common(2)}
        total = single_total.get((subj, "otc"), 0) + single_total.get((subj, "rx"), 0)
        support = len(e["single"])
        ratio = support / total if total else 0.0
        # 일반/전문 문서 중 한쪽이라도 기준을 넘으면 candidate
        # (전문의약품 '상호작용' 조항에만 있는 내용은 전체 분모로 나누면 구조적으로 비율이 낮게 나옴)
        by = {}
        for label in ("otc", "rx"):
            t = single_total.get((subj, label), 0)
            sup = len(e["single_by"].get(label, ()))
            by[label] = (sup, t, sup / t if t else 0.0)
        cand = any(sup > 0 and sup >= min(min_support, t) and r >= min_ratio for sup, t, r in by.values())
        # 단일제가 없거나 단일제 문서엔 없는 성분(아세트아미노펜–와파린 등): 주어 성분을 직접 부른 복합제 문장으로 판단
        # 일반/전문 복합제도 따로 계산 (전문 복합제는 대부분 적고 일반 복합제는 대부분 안 적어, 합치면 비율이 묻힘)
        named = len(e["combo_named"])
        ct = combo_total.get((subj, "otc"), 0) + combo_total.get((subj, "rx"), 0)
        combo_cand = named >= min_support and any(
            (t := combo_total.get((subj, label), 0)) > 0
            and len(e["combo_named_by"].get(label, ())) / t >= min_ratio
            for label in ("otc", "rx"))
        cand = cand or combo_cand
        lo, hi = sorted([subj, partner])
        name = lambda c: c[len(CLASS_PREFIX):] if is_class(c) else (g.ingredients.get(c, {}).get("name_kor", "") or c)  # noqa: E731
        # 계열의 제외 성분: 그 계열을 언급한 문장 중 절반 이상에서 '(… 제외)'로 뺀 성분
        excl = sorted(c for c, n in e.get("excluded", Counter()).items() if n * 2 >= max(e.get("mentions", 0), 1))
        rows.append({
            "subject_code": subj, "subject": name(subj),
            "partner_code": partner, "partner": name(partner),
            # 단일제 근거가 없으면 심각도·효과도 주어 성분을 부른 복합제 문장만으로 (다른 성분 문장의 '중증 출혈'이 옮겨붙지 않게)
            "relation": relation, "severity": e["severity"] if support else e["named_severity"],
            "effects": ", ".join(k for k, _ in (e["effects"] if support else e["named_effects"]).most_common(4)),
            "support": support, "total": total, "ratio": round(ratio, 3),
            "combo_support": len(e["combo"]),
            "combo_named": f"{named}/{ct}",
            "candidate": cand,
            "otc": f"{by['otc'][0]}/{by['otc'][1]}", "rx": f"{by['rx'][0]}/{by['rx'][1]}",
            "in_dur_contra": (lo, hi) in g.pairs,
            "terms": ", ".join(k for k, _ in e["terms"].most_common(3)),
            "articles": ", ".join(f"{k}:{v}" for k, v in e["articles"].most_common()),
            "evidence": (ev := pick_evidence(e["named_evidence"], e["evidence"], subject_terms=st, effects=top_effects)
                         if not support else pick_evidence(e["evidence"], subject_terms=st, effects=top_effects)),
            "evidence_rank": evidence_rank(ev, st, top_effects) if EVIDENCE_RANKING else 0,
            "evidence_seq": e["evidence_seq"].get(ev, ""),
            "item_seqs": sorted(e["single"] or e["combo_named"] or e["combo"])[:20],
            "review": "", "reviewed": "",
            "is_class": is_class(partner), "exclude_codes": excl,
        })
    rows.sort(key=lambda r: (not r["candidate"], -r["support"], -r["combo_support"]))
    return rows


# ─────────────────────────────────────
# 5. 저장
# ─────────────────────────────────────
CSV_FIELDS = ["review", "reviewed", "candidate", "subject", "partner", "relation", "severity", "effects", "support", "total",
              "ratio", "otc", "rx", "combo_support", "combo_named", "in_dur_contra", "terms", "articles", "evidence", "evidence_seq", "subject_code",
              "partner_code", "item_seqs", "is_class", "exclude_codes"]


def apply_review(rows: list[dict], path: str) -> None:
    """검수 파일 반영. 쉼표로 여러 파일 (review_top.csv,review_sample.csv — 뒤 파일이 우선).
    판정은 review 열(사람) 우선, 비어 있으면 claude 열(1차 판정).
    X → candidate 해제, O → reviewed=O. 같은 성분 쌍이면 방향·관계와 무관하게 적용"""
    decisions: dict[tuple, str] = {}
    for one in [p.strip() for p in str(path).split(",") if p.strip()]:
        with open(one, encoding="utf-8-sig") as f:
            for d in csv.DictReader(f):
                v = (d.get("review") or "").strip().upper() or (d.get("claude") or "").strip().upper()
                if v in ("O", "X"):
                    decisions[tuple(sorted((d["subject_code"], d["partner_code"])))] = v
    n = Counter()
    for r in rows:
        v = decisions.get(tuple(sorted((r["subject_code"], r["partner_code"]))))
        if not v:
            continue
        r["reviewed"] = v
        n[v] += 1
        if v == "X":
            r["candidate"] = False
    logger.info(f"검수 반영 ({path}): 판정 {len(decisions):,}쌍 → 행 O {n['O']:,} / X {n['X']:,}")


def write_csv(rows: list[dict], path: str):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:      # 엑셀 한글 깨짐 방지
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({**r, "item_seqs": " ".join(r["item_seqs"]), "exclude_codes": " ".join(r.get("exclude_codes") or [])})
    logger.info(f"검수 CSV: {path} ({len(rows):,}행, candidate {sum(r['candidate'] for r in rows):,})")


def _put_with_retry(data: dict, key: str, attempts: int = 5) -> None:
    """S3 업로드 + 재시도. 네트워크 오류(DNS 실패·연결 끊김)는 예외로, 권한 오류 등은 False로 옴 → 둘 다 재시도"""
    import time
    for n in range(1, attempts + 1):
        try:
            if upload_json(data, key):
                return
            err = "업로드 실패(권한·버킷 설정 확인)"
        except Exception as exc:                       # botocore EndpointConnectionError 등
            err = f"{type(exc).__name__}: {exc}"
        if n < attempts:
            wait = 2 ** n
            logger.warning(f"  {key} 업로드 실패 ({n}/{attempts}) → {wait}초 후 재시도: {err[:120]}")
            time.sleep(wait)
    raise SystemExit(f"❌ {key} 업로드를 {attempts}번 시도했지만 실패했습니다. 네트워크(와이파이·VPN·DNS)를 확인한 뒤 "
                     f"다시 실행하세요. 같은 파일 이름으로 덮어쓰므로 재실행해도 안전합니다. 마지막 오류: {err[:200]}")


def upload(rows: list[dict], batch_size: int = 500):
    """silver/label_interactions/<날짜>/batch_*.json + _manifest.json
    manifest는 모든 batch가 성공했을 때만 마지막에 씀 → 적재 단계는 manifest에 적힌 batch만 읽음
    (중간에 끊긴 업로드나 이전 실행의 남은 batch 파일을 읽지 않기 위함)"""
    from datetime import datetime
    docs = [{
        "doc_id": f"label_ix_{r['subject_code']}_{r['partner_code']}_{r['relation']}",
        "doc_type": "label_interaction",
        "text": f"{r['subject']} + {r['partner']} ({r['relation']}): {r['evidence']}",
        "metadata": {**{k: v for k, v in r.items() if k != "review"},
                     "source_name": SOURCE, "source_url": SOURCE_URL, "rule_version": RULE_VERSION},
    } for r in rows]
    batches = []
    for i in range(0, len(docs), batch_size):
        name = f"batch_{i // batch_size:04d}.json"
        _put_with_retry({"count": len(docs[i:i + batch_size]), "items": docs[i:i + batch_size]},
                        silver_key("label_interactions", name))
        batches.append(name)
    _put_with_retry({
        "batches": batches, "count": len(docs), "rule_version": RULE_VERSION,
        "reviewed": sum(1 for r in rows if r.get("reviewed") == "O"),
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }, silver_key("label_interactions", "_manifest.json"))
    logger.info(f"silver/label_interactions 업로드: {len(docs):,}건, batch {len(batches)}개 + _manifest.json")
    # 계열 사전은 build_drug_classes.py --upload가 silver/drug_classes에 올린다 (#191, 전에는 여기서 함께 올림)


def load_inputs():
    """silver 로드 → (제품, GraphData, 연결용 단어 사전). check_label_negation.py도 같은 입력을 씀"""
    logger.info("① Silver 로드 (load_graph.py와 같은 입력)")
    dur_types = ["combination_ban", "pregnancy_ban", "age_specific_ban", "elderly_caution",
                 "dose_caution", "dosing_period_caution", "effect_duplicate"]
    by_type = {t: latest_items(f"silver/dur_ingredient/{t}/") for t in dur_types}
    code_map = latest_items("silver/dur_ingredient/code_map/")
    products = latest_items("silver/drugs/drug_permit/")
    ingr_rows = latest_items("silver/drug_ingredients/")

    logger.info("② 성분 코드 구성 (GraphData)")
    g = GraphData()
    g.build_dur(by_type)
    g.build_code_map(code_map)
    g.build_permit(products, ingr_rows)
    index = build_term_index(g)
    logger.info(f"  성분 {len(g.ingredients):,}종, 연결용 단어 {len(index):,}개")
    return products, g, index


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", default="label_interactions_review.csv")
    ap.add_argument("--subject", help="주어 성분명 일부로 제한 (예: 이부프로펜)")
    ap.add_argument("--min-support", type=int, default=3, help="candidate 최소 지지 단일제 수 (단일제가 더 적으면 그 수)")
    ap.add_argument("--min-ratio", type=float, default=0.2, help="candidate 최소 비율 (지지/전체 단일제)")
    ap.add_argument("--include-inactive", action="store_true")
    ap.add_argument("--review", help="검수 파일 경로, 쉼표로 여러 개 (review_top.csv,review_sample.csv). X 판정 쌍은 candidate에서 제외")
    ap.add_argument("--upload", action="store_true", help="silver/label_interactions 에 업로드")
    ap.add_argument("--classes-file", type=Path,
                    help="계열 사전 파일 (기본: silver/drug_classes). 사전을 고친 뒤 올리기 전에 CSV로 확인할 때 data/drug_classes.json")
    args = ap.parse_args()
    global CLASS_SOURCE, _class_data, _alias_cache, _class_members
    CLASS_SOURCE = args.classes_file or "silver"
    _class_data = _alias_cache = _class_members = None      # 출처가 바뀌었으니 캐시를 비움
    if args.upload and args.classes_file:
        ap.error("--upload는 silver 계열 사전으로만 (그래프 적재와 같은 사전). 먼저 build_drug_classes.py --upload")
    products, g, index = load_inputs()

    logger.info("③ 주의사항 항목 추출")
    pairs, single_total, unlinked, stats = extract(products, g, index, args.include_inactive, args.subject)
    for k, v in stats.items():
        logger.info(f"  {k}: {v:,}")
    rows = summarize(pairs, single_total, g, args.min_support, args.min_ratio)
    cand = [r for r in rows if r["candidate"]]
    logger.info(f"  성분 쌍 {len(rows):,}개 → candidate {len(cand):,}개 "
                f"(이 중 DUR 병용금기와 겹침 {sum(r['in_dur_contra'] for r in cand):,}개)")
    if unlinked:
        logger.info("  성분으로 연결 못 한 약물 계열어 (상위 15, 사전 보완 후보): "
                    + ", ".join(f"{w}({n})" for w, n in unlinked.most_common(15)))

    if args.review:
        apply_review(rows, args.review)
    write_csv(rows, args.csv)
    if args.upload:
        upload([r for r in rows if r["candidate"]])          # 적재 단계 입력: candidate(검수 X 제외)만


if __name__ == "__main__":
    main()
