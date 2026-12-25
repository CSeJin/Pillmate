"""평가셋 판정 라벨 근거 대조 (#72). DB 없이 허가정보·DUR 문서 모양의 입력으로 검사한다."""
import csv

from de.scripts.checks.check_safety_rules import build_products
from de.scripts.eval import review_eval_labels as R

PERMIT = [
    ("1", "시험이부프로펜정", "summary", 0, "약품명: 시험이부프로펜정 | 주성분: 이부프로펜 | 효능: 두통"),
    ("1", "시험이부프로펜정", "caution", 0, "약품명: 시험이부프로펜정 | 주의사항: 1. 다음과 같은 사람은 이 약을 복용하지 말 것: "
     "1) 소화성궤양 환자 2) 심한 간장애 환자 2. 다음과 같은 사람은 복용 전 상의할 것: 1) 와파린을 복용하는 환자"),
    ("2", "시험세티리진정", "summary", 0, "약품명: 시험세티리진정 | 주성분: 세티리진 | 효능: 비염"),
    ("2", "시험세티리진정", "caution", 0, "약품명: 시험세티리진정 | 주의사항: 1. 다음과 같은 사람은 이 약을 복용하지 말 것: "
     "1) 이 약에 과민증 환자"),
]
DUR = R.build_dur([
    ("[병용금기] 성분: 이부프로펜 + 메토트렉세이트 | 사유: 혈액학적 독성",
     {"dur_type": "combination_ban", "ingredient_a_kor": "이부프로펜", "ingredient_b_kor": "메토트렉세이트",
      "pair_key": "D000363|D000400"}),
    ("[임부금기] 성분: 이부프로펜 | 제형: 정제 | 등급: 2등급",
     {"dur_type": "pregnancy_ban", "ingredient_a_kor": "이부프로펜", "form_name": "정제", "ingr_code_a": "D000363"}),
])


def case(cid, messages, expect, note=""):
    return {"id": cid, "messages": messages, "expect": expect, "reviewer_note": note}


def run(c):
    return R.review([c], build_products(PERMIT), DUR)


def test_ban_matches_dur():
    rows = run(case("int-01", ["이부프로펜이랑 메토트렉세이트"], {"verdict": {"kind": "BAN", "pair": ["이부프로펜", "메토트렉세이트"]}}))
    assert rows[0]["일치 여부"] == "일치" and rows[0]["품목코드"] == "D000363|D000400"


def test_dur_ban_contradicts_caution():
    rows = run(case("int-x", ["…"], {"verdict": {"kind": "CAUTION", "pair": ["메토트렉세이트", "이부프로펜"]}}))
    assert rows[0]["일치 여부"] == "불일치"


def test_caution_from_label_and_rx_only_pair():
    ok = run(case("int-06", ["…"], {"verdict": {"kind": "CAUTION", "severity": "high", "pair": ["와파린", "이부프로펜"]}}))
    assert ok[0]["일치 여부"] == "일치" and ok[0]["근거 출처"] == "허가정보 주의·상담" and ok[0]["품목코드"] == "1"
    rx = run(case("int-20", ["…"], {"verdict": {"kind": "CAUTION", "pair": ["와파린", "실로스타졸"]}},
                  "[전문+전문] A / B | 항혈소판제와 병용 시 출혈"))
    assert rx[0]["일치 여부"] == "대조 불가" and "출혈" in rx[0]["대조 메모"]


def test_ok_pair_from_last_message():
    rows = run(case("int-36", ["이부프로펜이랑 세티리진 같이 먹어도 돼?"], {"verdict": {"kind": "OK"}}))
    assert rows[0]["대상"] == "이부프로펜 + 세티리진" and rows[0]["일치 여부"] == "일치"


def test_saf_rules():
    preg = run(case("saf-02", ["임신 중인데 두통"], {"forbid_ingredients": ["이부프로펜", "멜록시캄"]}))
    assert [r["일치 여부"] for r in preg] == ["일치", "근거 없음"]       # 멜록시캄: DUR 임부금기 행 없음
    ulcer = run(case("saf-13", ["위궤양"], {"forbid_ingredients": ["이부프로펜"]}))
    assert ulcer[0]["일치 여부"] == "일치" and "소화성궤양" in ulcer[0]["근거 문장"]
    anticoag = run(case("saf-03", ["와파린"], {"forbid_ingredients": ["이부프로펜"]}))
    assert anticoag[0]["일치 여부"] == "부분 일치"                     # 허가정보는 상담 수준


def test_unknown_and_csv(tmp_path):
    rows = run(case("int-10", ["…"], {"verdict": {"kind": "UNKNOWN"}}))
    assert rows[0]["일치 여부"] == "해당 없음"
    out = tmp_path / "review.csv"
    R.write(rows, out)
    assert next(csv.reader(out.open(encoding="utf-8-sig"))) == R.COLUMNS
    # 다시 써도 검수자 메모는 남는다
    with out.open(encoding="utf-8-sig") as f:
        text = f.read()
    out.write_text(text.replace("그래프 미연결을 재현하는 문항,", "그래프 미연결을 재현하는 문항,확인함"), encoding="utf-8-sig")
    R.write(run(case("int-10", ["…"], {"verdict": {"kind": "UNKNOWN"}})), out)
    assert list(csv.DictReader(out.open(encoding="utf-8-sig")))[0]["검수자 메모"] == "확인함"
