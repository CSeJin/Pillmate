"""증상 문항의 검색 정답 후보 추출 (2단계 #3).

검색 결과와 무관하게, PostgreSQL의 허가정보로 정답 집합을 만든다.
정답 = 효능·효과에 증상이 있고, 제형이 맞고, 대표 성분이 하나 이상 든 유효 일반의약품 전부.
증상당 정답이 수백 개라 일부만 고르면 맞게 찾은 약이 오답이 된다. 검수는 규칙(SPECS)을 고치는 방식으로 한다.

    PILLMATE_ENV=local python de/scripts/eval/label_symptom_candidates.py --out evaluation/qrels-v3.json \
        --base evaluation/qrels-v2.json --only sym-18,sym-24,sym-39

결과: --out (정답, 버전 관리. 기본 qrels-v1.json) / evaluation/drafts/symptom_candidates.json (검수용)
--base·--only: 고정된 이전 버전 정답에서 지정 문항만 다시 만든다 (#136 eval-v3: 다른 문항은 DB가 바뀌어도 그대로)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for p in (ROOT, ROOT / "de" / "scripts"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

QRELS_PATH = ROOT / "evaluation" / "qrels-v1.json"
OUT_PATH = ROOT / "evaluation" / "drafts" / "symptom_candidates.json"
SYMPTOMS_PATH = ROOT / "data" / "symptoms.json"

_TOPICAL = re.compile(r"연고|크림|겔|로션|외용|패취|패치|플라스타|카타플라스마|첩부|파프|스프레이|에어로솔|점안|점비|비강|가글|함수|트로키|좌제|틴크")
_ORAL = re.compile(r"(정|캡슐|캅셀|시럽|과립|현탁액|환|산|내복액)(?=\d|$|\s)")

_PAIN = "아세트아미노펜 이부프로펜 덱시부프로펜 나프록센 아스피린 메페남산 클로닉신"
_NSAID = f"{_PAIN} 케토프로펜 디클로페낙 록소프로펜 피록시캄 펠비낙 플루르비프로펜 인도메타신"
_SALICYL = "살리실산메틸 살리실산글리콜"        # 관절·허리 통증 외용 진통제
_ANTIHIST = "세티리진 로라타딘 펙소페나딘 클로르페니라민 트리프롤리딘 메퀴타진 클레마스틴"
_ACID = "파모티딘 알긴산 탄산칼슘 수산화마그네슘 시메티딘 수산화알루미늄 알마게이트 탄산수소나트륨 니자티딘 히드로탈시트 산화마그네슘"
_DIGEST = "판크레아틴 판크레아스 디아스타제 우루소데옥시콜산 우르소데옥시콜산 트리메부틴"
_LAX = "비사코딜 락툴로오스 차전자피 센노사이드 산화마그네슘 수산화마그네슘 도큐세이트"
_DIARRHEA = "로페라미드 디옥타헤드랄스멕타이트 베르베린 타닌산알부민 니푸록사지드"
_DRY = "덱스트로메토르판 노스카핀 레보드로프로피진 벤프로페린 디히드로코데인"
_SPUTUM = "아세틸시스테인 암브록솔 카르보시스테인 브롬헥신 구아이페네신 에르도스테인"
_MOTION = "디멘히드리네이트 메클리진 스코폴라민 디펜히드라민"

# (id, 질문, 효능 문장 정규식, 대표 성분, 제형 'oral'|'topical'|None)
SPECS = [
    ("sym-01", "어제부터 머리가 아파요", r"두통", _PAIN, "oral"),
    ("sym-02", "콧물이랑 재채기가 계속 나요", r"콧물|재채기|비염", _ANTIHIST, None),
    ("sym-03", "밥 먹고 나면 속이 쓰려요", r"속\s*쓰림|위산\s*과다|신트림", _ACID, "oral"),
    ("sym-04", "오늘 아침부터 설사를 해요", r"설사", _DIARRHEA, "oral"),
    ("sym-05", "며칠째 변비가 있어요", r"변비", _LAX, None),
    ("sym-06", "마른기침이 계속 나요", r"기침|진해", _DRY, "oral"),
    ("sym-07", "운동하고 나서 허벅지 근육이 아파요", r"근육통|타박상|삠", _NSAID, None),
    ("sym-08", "차만 타면 멀미가 나요", r"멀미", _MOTION, None),
    ("sym-09", "열이 나고 몸살 기운이 있어요", r"해열|발열|오한", _PAIN, "oral"),
    ("sym-10", "생리통이 심해요", r"생리통|월경통", _PAIN, "oral"),
    ("sym-11", "이가 욱신거리고 아파요", r"치통", _PAIN, "oral"),
    ("sym-12", "목이 따갑고 침 삼킬 때 아파요", r"인후통|인후염|목\s*(안)?의?\s*아픔", f"{_PAIN} 세틸피리디늄 플루르비프로펜 벤지다민", None),
    ("sym-13", "코가 꽉 막혀서 답답해요", r"코\s*막힘|비충혈", "슈도에페드린 페닐레프린 자일로메타졸린 옥시메타졸린", None),
    ("sym-14", "가래가 끓고 잘 안 뱉어져요", r"가래|객담|거담", _SPUTUM, "oral"),
    ("sym-15", "감기 걸린 것 같아요, 콧물 기침 열 다 나요", r"감기", f"{_PAIN} 클로르페니라민 덱스트로메토르판", "oral"),
    ("sym-16", "꽃가루 때문에 재채기하고 눈이 가려워요", r"알레르기", _ANTIHIST, None),
    ("sym-17", "두드러기가 올라와서 가려워요", r"두드러기", _ANTIHIST, "oral"),
    ("sym-18", "눈이 뻑뻑하고 건조해요", r"눈의?\s*건조|안구\s*건조", "히알루론산 카르복시메틸셀룰로오스 포비돈 히프로멜로오스 트레할로스 폴리에틸렌글리콜 카보머", None),   # v3: 카보머(인공눈물 S01XA20)
    ("sym-19", "체한 것처럼 속이 더부룩해요", r"소화\s*불량|체함|과식", _DIGEST, "oral"),
    ("sym-20", "배에 가스가 차서 빵빵해요", r"가스|복부\s*팽만", "시메티콘 디메티콘", "oral"),
    ("sym-21", "속이 메스껍고 토할 것 같아요", r"구역|구토|메스꺼움", f"{_MOTION} 돔페리돈 트리메부틴", "oral"),
    ("sym-22", "배가 쥐어짜듯이 아파요", r"위통|복통|경련", "부틸스코폴라민 디시클로민 파파베린 트리메부틴 티로프라미드 피나베륨", "oral"),
    ("sym-23", "입 안이 헐었어요", r"구내염", "트리암시놀론 알록사 세틸피리디늄 폴리크레줄렌 클로르헥시딘 벤지다민 아줄렌", None),
    ("sym-24", "잇몸이 붓고 피가 나요", r"치은염|치주", "옥수수불검화정량추출물 아스코르브산 토코페롤 리소짐 클로르헥시딘 벤지다민 에녹솔론", None),   # v3: 에녹솔론(치은염·치은출혈)
    ("sym-25", "무좀이 생겨서 발가락 사이가 가려워요", r"무좀|백선", "테르비나핀 클로트리마졸 에코나졸 나프티핀 아모롤핀 케토코나졸 톨나프테이트 부테나핀 미코나졸 이소코나졸 비포나졸", "topical"),
    ("sym-26", "벌레에 물려서 부었어요", r"벌레", "디펜히드라민 히드로코르티손 프레드니솔론 크로타미톤", "topical"),
    ("sym-27", "피부가 빨갛고 가려운 습진이 생겼어요", r"습진|피부염", "히드로코르티손 프레드니솔론 베타메타손", "topical"),
    ("sym-28", "여드름이 올라왔어요", r"여드름|좌창", "과산화벤조일 아젤라산 살리실산 클린다마이신 피코놀", None),
    ("sym-29", "살짝 베여서 상처가 났어요", r"상처|창상|열상", "포비돈 퓨시드산 무피로신 네오마이신 센텔라 판테놀 시토스테롤", "topical"),
    ("sym-30", "뜨거운 물에 살짝 데었어요", r"화상", "설파디아진 판테놀 센텔라 퓨시드산 무피로신 시토스테롤", "topical"),
    ("sym-31", "입술에 물집이 잡혔어요", r"헤르페스|단순\s*포진", "아시클로버", "topical"),
    ("sym-32", "손에 사마귀가 났어요", r"사마귀|티눈", "살리실산", "topical"),
    ("sym-33", "비듬이 심하고 두피가 가려워요", r"비듬|지루", "케토코나졸 피리치온 셀레늄 시클로피록스 피리티온", "topical"),
    ("sym-34", "허리가 뻐근하고 아파요", r"요통|허리", f"{_NSAID} {_SALICYL}", None),
    ("sym-35", "무릎 관절이 쑤셔요", r"관절통|관절염", f"{_NSAID} {_SALICYL} 글루코사민", None),
    ("sym-36", "발목을 삐었어요", r"삠|염좌", f"{_NSAID} {_SALICYL}", "topical"),
    ("sym-37", "요즘 잠이 잘 안 와요", r"불면|수면", "디펜히드라민 독실아민 독시라민", "oral"),
    ("sym-38", "치질 때문에 항문이 아파요", r"치질|치핵", "히드로코르티손 리도카인 디오스민 프라목신 플라보노이드", None),
    ("sym-39", "눈이 충혈됐어요", r"(?<![비코])충혈", "테트라히드로졸린 나파졸린 브리모니딘", None),   # v3: 저용량 브리모니딘(눈 충혈 완화, S01GA07)
    ("sym-40", "요즘 계속 피곤하고 기운이 없어요", r"피로", "푸르설티아민 벤포티아민 티아민 우르소데옥시콜산", "oral"),
]


def parse_summary(text: str) -> tuple[list[str], str]:
    """제품 요약 본문 → (주성분 목록, 효능 문장)."""
    ingr = re.search(r"주성분:\s*([^|]*)", text)
    eff = re.search(r"효능:\s*(.*?)(?:\|\s*용법:|$)", text, re.S)
    names = [re.sub(r"\s+", "", x) for x in (ingr.group(1).split(",") if ingr else []) if x.strip()]
    return names, (eff.group(1).strip() if eff else "")


def form_ok(name: str, form: str | None) -> bool:
    base = re.sub(r"\(.*?\)", "", name or "").strip()
    if form == "topical":                       # 액·밴드처럼 이름에 외용 표시가 없는 제품이 있어 '먹는 제형이 아닌 것'으로 본다
        return bool(_TOPICAL.search(base)) or not _ORAL.search(base)
    if form == "oral":
        return bool(_ORAL.search(base)) and not _TOPICAL.search(base)
    return True


def candidates(products: list[dict], pattern: str, targets: str, form: str | None) -> list[dict]:
    """효능 문장이 맞는 제품을 성분 조합별로 묶는다. target=True: 대표 성분이 하나 이상 든 조합."""
    want = targets.split()
    groups: dict[tuple, list] = defaultdict(list)
    for p in products:
        if re.search(pattern, p["efficacy"]) and form_ok(p["name"], form):
            groups[tuple(sorted(p["ingredients"]))].append(p)
    out = []
    for ingr, items in groups.items():
        hit = re.search(pattern, items[0]["efficacy"])
        out.append({"ingredients": list(ingr), "target": any(t in i for t in want for i in ingr),
                    "n": len(items), "item_seqs": sorted(p["item_seq"] for p in items),
                    "names": [p["name"] for p in items[:3]],
                    "sentence": items[0]["efficacy"][max(hit.start() - 60, 0):hit.end() + 60]})
    return sorted(out, key=lambda g: (not g["target"], -g["n"]))


def load_products() -> list[dict]:
    from vector_tools import TABLE, DrugVectorDB, _join_chunks, _strip_header

    with DrugVectorDB() as db:
        rows = db._rows(f"SELECT item_seq, name, text FROM {TABLE} WHERE doc_type = 'drug_permit' "
                        f"AND section = 'summary' AND is_otc IS TRUE AND is_active IS TRUE "
                        f"ORDER BY item_seq, chunk_index", [])
    chunks: dict[tuple, list] = defaultdict(list)
    for r in rows:
        chunks[(r["item_seq"], r["name"])].append(_strip_header(r["text"]))
    out = []
    for (seq, name), texts in chunks.items():
        ingredients, efficacy = parse_summary(_join_chunks(texts))
        out.append({"item_seq": seq, "name": name, "ingredients": ingredients, "efficacy": efficacy})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="증상 문항 검색 정답")
    ap.add_argument("--out", type=Path, default=QRELS_PATH)
    ap.add_argument("--base", type=Path, help="이 정답 파일에서 시작하고 --only 문항만 바꾼다")
    ap.add_argument("--only", help="쉼표로 구분한 문항 id")
    args = ap.parse_args(argv)
    only = set(filter(None, (args.only or "").split(",")))
    from agents.core.config import load_project_env

    load_project_env()
    products = load_products()
    db_text = " ".join(f"{s.get('name', '')} {s.get('context', '')}"
                       for s in json.loads(SYMPTOMS_PATH.read_text(encoding="utf-8")))
    result = []
    qrels = json.loads(args.base.read_text(encoding="utf-8")) if args.base else {}
    for cid, message, pattern, targets, form in SPECS:
        if only and cid not in only:
            continue
        groups = candidates(products, pattern, targets, form)
        hit = [g for g in groups if g["target"]]
        if hit:
            qrels[cid] = sorted({s for g in hit for s in g["item_seqs"]})
        result.append({"id": cid, "message": message, "targets": targets.split(), "form": form,
                       "in_symptom_db": bool(re.search(pattern, db_text)), "groups": groups})
        print(f"{cid}  제품 {sum(g['n'] for g in hit):5d}  조합 {len(hit):4d}  "
              f"(대표 성분 밖 {sum(g['n'] for g in groups) - sum(g['n'] for g in hit)})  {message}")
    lines = ",\n".join(f'  "{k}": {json.dumps(v)}' for k, v in qrels.items())     # 문항당 한 줄
    args.out.write_text("{\n" + lines + "\n}\n", encoding="utf-8")
    print(f"정답 {len(qrels)}/{len(SPECS)}문항 → {args.out}")
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    if only and OUT_PATH.is_file():   # 검수용 목록도 지정 문항만 바꾼다
        new = {c["id"]: c for c in result}
        result = [new.pop(c["id"], c) for c in json.loads(OUT_PATH.read_text(encoding="utf-8"))["cases"]] + list(new.values())
    OUT_PATH.write_text(json.dumps({"n_products": len(products), "cases": result}, ensure_ascii=False), encoding="utf-8")
    print(f"일반의약품 {len(products)}개 → {OUT_PATH.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
