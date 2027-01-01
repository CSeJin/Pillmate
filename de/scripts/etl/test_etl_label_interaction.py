import sys, csv, os, json
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent))
import load_graph
def meta(**k): return {"metadata": k}
DUR = {
 "combination_ban": [meta(ingr_code_a="D001", ingredient_a_kor="이부프로펜", ingr_code_b="D002", ingredient_b_kor="메토트렉세이트", reason="독성 증가"),
                     meta(ingr_code_a="D003", ingredient_a_kor="와파린나트륨", ingr_code_b="D009", ingredient_b_kor="미코나졸", reason="출혈")],
}
CODEMAP = [meta(src_code="M1", dur_code="D001", dur_name_kor="이부프로펜", src_name="이부프로펜"),
           meta(src_code="M2", dur_code="D002", dur_name_kor="메토트렉세이트", src_name="메토트렉세이트"),
           meta(src_code="M3", dur_code="D003", dur_name_kor="와파린나트륨", src_name="와파린나트륨"),
           meta(src_code="M4", dur_code="D004", dur_name_kor="아세트아미노펜", src_name="아세트아미노펜"),
           meta(src_code="M7", dur_code="D007", dur_name_kor="돔페리돈", src_name="돔페리돈"),
           meta(src_code="M10", dur_code="D010", dur_name_kor="트라마돌염산염", src_name="트라마돌염산염"),
           meta(src_code="M11", dur_code="D011", dur_name_kor="클로닉신", src_name="클로닉신"),
           meta(src_code="M12", dur_code="D012", dur_name_kor="타크로리무스", src_name="타크로리무스"),
           meta(src_code="M13", dur_code="D013", dur_name_kor="푸로세미드", src_name="푸로세미드"),
           meta(src_code="M14", dur_code="D014", dur_name_kor="아스피린", src_name="아스피린")]
OTC_IBU = ("1. 경고: 음주 2. 다음과 같은 사람은 이 약을 복용하지 말 것: 11) 임부 12) 항암요법으로 고용량 메토트렉세이트를 투여중인 환자 "
  "3. 이 약을 복용하는 동안 다음의 행위를 하지 말 것: 와파린 복용자는 음주 금지 "
  "4. 다음과 같은 사람은 이 약을 복용하기 전에 의사, 치과의사, 약사와 상의할 것: 1) 고령자 2) 다음의 약물을 복용하고 있는 사람: "
  "1) 다른 이부프로펜 함유 제제와 병용 시 부작용 증가 4) 메토트렉세이트 (이 약과 병용투여 시 메토트렉세이트의 혈중농도가 상승할 수 있다) "
  "5) 쿠마린계 항응혈제(와파린 등) (쿠마린계 항응혈제와 병용투여 시 그 작용을 증강시킬 수 있고, 중증의 위장관계 출혈의 위험이 높아질 수 있다.) "
  "6. 기타 이 약의 복용 시 주의할 사항: 보관 7. 이상반응: 와파린 복용자에서 출혈")
def prod(seq, name, otc, caution, active=True):
    return {"metadata": {"item_seq": seq, "name": name, "etc_otc": "일반의약품" if otc else "전문의약품", "is_otc": otc,
            "is_active": active, "is_finished_drug": True}, "sections": {"caution": caution}}
COMBO_TRA = "5. 약물상호작용: 1) 트라마돌을 장기간 복용시 와파린과 다른 쿠마린제제의 항응고 효과가 증가될 수 있으며, 출혈의 위험도 증가될 수 있다."
# 클로닉신: '복용하지 말 것' 아래에 목록(메토트렉세이트 투여 환자)과 설명(신독성 증가, 이뇨 효과 감소)이 섞임 (#138)
CLONIXIN = ("2. 이 약을 복용하는 동안 다음의 약을 복용하지 말 것: 1) 메토트렉세이트를 투여중인 환자 "
            "2) 시클로스포린 및 타크로리무스 : 비스테로이드성 소염진통제과 병용 투여로 신독성이 증가할 수 있다. "
            "3) 이뇨제 : 이 약과 병용 시 프로스타글란딘 합성 억제에 의해 푸로세미드의 나트륨뇨배설 효과가 감소할 수 있다. "
            "4. 상호작용: 1) 아스피린 : 아스피린과의 병용이 비스테로이드성 소염진통제의 사용과 관련된 중대한 심혈관계 혈전반응의 위험을 "
            "감소시킬 수 있다는 일관된 증거는 없다.")
# 주장 없는 공통 문장(2개 제품)보다 적게 나와도 실제 주의 내용을 말하는 문장을 근거로 (#139)
CLONIXIN_ASA = "4. 상호작용: 1) 아스피린 : 이 약과 아스피린을 병용하면 위장관계 출혈의 위험이 증가할 수 있다."
PRODUCTS = [
 prod("K1", "A클로닉신정", True, CLONIXIN), prod("K2", "B클로닉신정", True, CLONIXIN),
 prod("K3", "C클로닉신정", True, CLONIXIN_ASA),
 prod("C1", "복합정1", False, COMBO_TRA), prod("C2", "복합정2", False, COMBO_TRA), prod("C3", "복합정3", False, "1. 경고: 음주"),
 *[prod(f"O{i}", f"일반복합정{i}", True, "1. 경고: 음주") for i in range(9)],   # 일반 복합제는 대부분 안 적음
 prod("P1", "A이부프로펜정", True, OTC_IBU), prod("P2", "B이부프로펜정", True, OTC_IBU),
 prod("P3", "C이부프로펜정", True, "1. 경고: 음주"),
 prod("P4", "감기약콜드", True, "4. 다음과 같은 사람은 이 약을 복용하기 전에 의사, 치과의사, 약사와 상의할 것: 7) 의사 또는 치과의사의 치료를 받고 있는 사람(당뇨약, 통풍약, 관절염약, 항응고제, 와파린 등 다른 약물을 투여 받고 있는 사람) 8) 고령자"),
 prod("P5", "D아세트아미노펜정", False, "5. 약물상호작용: 1) 와파린과 장기간 병용 시 INR이 증가할 수 있다 2) 알코올과 병용 시 간독성"),
 prod("P6", "E취소정", True, OTC_IBU, active=False),
 prod("P7", "F이부프로펜주", False, "4. 상호작용: 이부프로펜은 아래 약물과 상호작용할 수 있다 (1) 와르파린나트륨: 출혈 위험 증가 (2) 디곡신: 혈중농도가 증가할 수 있다"),
 prod("P8", "G복합감기약", True, OTC_IBU),
 prod("P10", "I이부프로펜정", False, "4. 상호작용: (1) 퀴놀론계 항균제와 일부 비스테로이드소염제(아세트아미노펜 제외)의 병용투여 시 경련을 유발할 수 있다. (2) 다음 약물과는 유의한 상호작용이 없었다. : 메토트렉세이트, 디곡신 (3) 배합주의 : 와르파린나트륨과 같은 약포지에 담으면 변색될 수 있다."),
 prod("P9", "H이부프로펜정", False, "4. 상호작용: (1) 디곡신, 메토트렉세이트 등의 약물과 임상 약물동력학 시험 결과 임상적으로 유의한 약물상호작용은 발견되지 않았다. (2) 수산화알루미늄 함유 제산제와 병용 시 흡수가 감소할 수 있다."),
]
INGR = [meta(item_seq=s, ingr_code=c, ingr_name_kor=n) for s, c, n in
  [("P1","M1","이부프로펜"),("P2","M1","이부프로펜"),("P3","M1","이부프로펜"),("P4","M4","아세트아미노펜"),("P4","M5","클로르페니라민말레산염"),
   ("P5","M4","아세트아미노펜"),("P6","M1","이부프로펜"),("P7","M1","이부프로펜"),
   ("P7x","M9","디곡신"),("P8","M1","이부프로펜"),("P8","M5","클로르페니라민말레산염"),
   ("C1","M10","트라마돌염산염"),("C1","M7","돔페리돈"),("C2","M10","트라마돌염산염"),("C2","M7","돔페리돈"),
   ("C3","M10","트라마돌염산염"),("C3","M7","돔페리돈"),
   *[(f"O{i}", c, n) for i in range(9) for c, n in (("M10","트라마돌염산염"),("M7","돔페리돈"))],
   ("P9","M1","이부프로펜"),("P10","M1","이부프로펜"),("PX","M6","수산화마그네슘"),
   ("K1","M11","클로닉신"),("K2","M11","클로닉신"),("K3","M11","클로닉신")]]
def fake_latest(prefix):
    if prefix.startswith("silver/dur_ingredient/code_map"): return CODEMAP
    for t, rows in DUR.items():
        if prefix == f"silver/dur_ingredient/{t}/": return rows
    if prefix.startswith("silver/drugs/drug_permit"): return PRODUCTS
    if prefix.startswith("silver/drug_ingredients"): return INGR
    if prefix.startswith("silver/drug_classes"):      # main()은 계열 사전을 silver에서 읽음 (#191)
        return json.loads((HERE.parents[2] / "data" / "drug_classes.json").read_text(encoding="utf-8"))["classes"]
    return []
import etl_label_interaction as E  # noqa: E402


def run(tmp_path, *extra):
    E.latest_items = fake_latest
    out = tmp_path / "li.csv"
    sys.argv = ["x", "--csv", str(out), "--min-support", "2", *extra]
    E.main()
    return {(r["subject"], r["partner"], r["relation"]): r for r in csv.DictReader(open(out, encoding="utf-8-sig"))}


def test_otc_consult_format_extracts_warfarin(tmp_path):
    r = run(tmp_path)[("이부프로펜", "와파린나트륨", "caution")]
    assert (r["candidate"], r["severity"], r["support"], r["total"]) == ("True", "high", "3", "6")
    assert "출혈" in r["effects"] and r["in_dur_contra"] == "False"


def test_contra_article_and_dur_flag(tmp_path):
    r = run(tmp_path)[("이부프로펜", "메토트렉세이트", "contra")]
    assert r["in_dur_contra"] == "True" and r["severity"] == "high"


def test_rx_interaction_article(tmp_path):
    assert ("아세트아미노펜", "와파린나트륨", "caution") in run(tmp_path)


def test_false_positives_excluded(tmp_path):
    rows = run(tmp_path)
    # 상담 권고 목록(P4)에서는 성분 관계 없음. 계열만 consult로 (#142)
    assert all("P4" not in r["item_seqs"] for r in rows.values() if r["is_class"] != "True")
    assert all(r["relation"] == "consult" for r in rows.values() if "P4" in r["item_seqs"])
    assert ("이부프로펜", "이부프로펜", "caution") not in rows             # 자기 성분
    assert all("알코올" not in k[1] for k in rows)                      # 일반 단어
    assert ("이부프로펜", "이부프로펜", "contra") not in rows


def test_spelling_variant_merges_into_one_code(tmp_path):
    rows = run(tmp_path)
    assert not any("와르파린" in k[1] for k in rows)              # '와르파린나트륨'(P7)이 와파린 코드로 합쳐짐
    assert rows[("이부프로펜", "와파린나트륨", "caution")]["support"] == "3"


def test_parenthesized_numbering_splits_items(tmp_path):
    r = run(tmp_path)[("이부프로펜", "디곡신", "caution")]
    assert r["evidence"].startswith("디곡신") and "와르파린" not in r["evidence"]


def test_subject_filter_drops_combo_partner_subjects(tmp_path):
    rows = run(tmp_path, "--subject", "이부프로펜")
    assert rows and all(k[0] == "이부프로펜" for k in rows)
    assert rows[("이부프로펜", "와파린나트륨", "caution")]["combo_support"] == "1"   # 복합제 P8은 참고 수로만


def test_rx_only_interaction_uses_rx_denominator(tmp_path):
    rows = run(tmp_path, "--min-support", "1")
    dig = rows[("이부프로펜", "디곡신", "caution")]                 # 전문의약품 문서(P7)에만 있음: 전체 1/5(20%)지만 전문 1/2(50%)
    assert (dig["otc"], dig["rx"], dig["candidate"]) == ("0/3", "1/3", "True")
    war = rows[("이부프로펜", "와파린나트륨", "caution")]
    assert (war["otc"], war["rx"]) == ("2/3", "1/3")


def test_negated_no_interaction_list_excluded(tmp_path):
    rows = run(tmp_path)
    # P9: '디곡신, 메토트렉세이트 … 유의한 약물상호작용은 발견되지 않았다' → P9는 근거가 되면 안 됨
    for key in [("이부프로펜", "디곡신", "caution"), ("이부프로펜", "메토트렉세이트", "caution")]:
        assert "P9" not in rows[key]["item_seqs"]


def test_inorganic_base_not_used_as_term(tmp_path):
    # '수산화마그네슘'에서 염을 떼어 만든 '수산화'가 '수산화알루미늄' 문장에 연결되면 안 됨
    assert not any(k[1] == "수산화마그네슘" for k in run(tmp_path))


def test_evidence_is_partner_sentence(tmp_path):
    r = run(tmp_path)[("이부프로펜", "디곡신", "caution")]
    assert r["evidence"].startswith("디곡신") and "와르파린" not in r["evidence"]


def test_exclusion_list_inheritance_and_pharmaceutical(tmp_path):
    rows = run(tmp_path)
    assert ("이부프로펜", "아세트아미노펜", "caution") not in rows             # '(아세트아미노펜 제외)'
    for key in [("이부프로펜", "디곡신", "caution"), ("이부프로펜", "메토트렉세이트", "caution"),
                ("이부프로펜", "와파린나트륨", "caution")]:
        assert "P10" not in rows[key]["item_seqs"]                             # 부정 목록 이어받기 / 배합주의


def test_review_file_excludes_x_pairs(tmp_path):
    review = tmp_path / "review.csv"
    with open(review, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["claude", "review", "subject_code", "partner_code"])
        w.writeheader()
        w.writerow({"claude": "O", "review": "X", "subject_code": "D003", "partner_code": "D001"})   # 사람 판정 우선, 방향 무관
        w.writerow({"claude": "O", "review": "", "subject_code": "D001", "partner_code": "D002"})
    rows = run(tmp_path, "--review", str(review))
    war = rows[("이부프로펜", "와파린나트륨", "caution")]
    assert (war["candidate"], war["reviewed"]) == ("False", "X")
    assert rows[("이부프로펜", "메토트렉세이트", "contra")]["reviewed"] == "O"


if __name__ == "__main__":
    import pytest
    sys.exit(pytest.main([__file__, "-q"]))


def test_combo_counts_only_when_subject_is_named(tmp_path):
    rows = run(tmp_path)
    tra = rows[("트라마돌염산염", "와파린나트륨", "caution")]       # 단일제는 없지만 복합제 문장이 주어 성분을 직접 부름
    # 전체 2/12(0.17)는 기준 미달이지만 전문 복합제 2/3로 candidate
    assert (tra["support"], tra["combo_named"], tra["candidate"]) == ("0", "2/12", "True")
    assert tra["evidence"].startswith("트라마돌을 장기간") and "C1" in tra["item_seqs"]
    # '출혈의 위험도 증가'만으로는 높음 아님 (중증·위장관 출혈만 높음), 근거 문장이 나온 문서 기록
    assert tra["severity"] == "moderate" and tra["evidence_seq"] in ("C1", "C2")
    dom = rows[("돔페리돈", "와파린나트륨", "caution")]             # 같은 복합제지만 돔페리돈 이야기가 아님
    assert (dom["combo_named"], dom["candidate"]) == ("0/12", "False")


def test_tidy_evidence_strips_table_cells():
    assert E.tidy_evidence("와파린 * 임상적 영향: 이 약과 와파린 병용 시 INR 증가 * 중재: 정기 평가") == \
        "이 약과 와파린 병용 시 INR 증가 정기 평가"
    assert E.tidy_evidence("5) 쿠마린계 항응혈제(와파린 등)") == "쿠마린계 항응혈제(와파린 등)"


def test_negation_with_contrast_and_context_stop():
    # 대사를 저해하지 않음 → 상호작용 아님
    assert E.is_negated("이 약은 테오필린, 와르파린, 디곡신의 대사를 저해하지 않으며, 이 약의 대사는 영향을 받지 않는다.")
    # 부정 뒤 반전되어 경고 → 상호작용
    assert not E.is_negated("INR에 영향을 주지는 않았지만, 이 약과 와르파린의 병용은 출혈의 위험을 증가시킨다.")
    assert not E.is_negated("유의한 출혈시간 지연이 관찰되지 않았으나, 개인에 따라 좀더 현저한 반응이 나타날 수 있다.")
    assert "트롬빈" not in E.CONTEXT_STOP_RE.sub(" ", "aPTT 및 내인적 트롬빈 잠재성에의 영향은 가산적이었다.")


APIX_FAMO = "아픽사반 10 mg을 파모티딘 40 mg과 병용투여시 아픽사반의 AUC 또는 Cmax에 영향은 없었습니다."


def test_negation_v6_no_effect_sentences():
    # v5가 놓친 '…없었다'형 부정 (아픽사반–파모티딘이 병용 주의로 적재된 원인)
    assert E.negation_kind(APIX_FAMO) == "v6" and not E.NEGATION_RE.search(APIX_FAMO)
    for s in [APIX_FAMO,
              "시메티딘과 병용 시 이 약의 혈중농도 변화가 없었다.",
              "디곡신과 병용투여 시 약동학 파라미터에 유의한 차이가 없었다.",
              "와파린의 프로트롬빈 시간에 미치는 영향이 거의 없었다.",
              "제산제와 병용 시 흡수에 미치는 영향은 관찰되지 않았다.",
              "리팜피신 병용군과 단독군 사이에 차이는 나타나지 않았다."]:
        assert E.is_negated(s), s
    for s in ["와파린 병용 시 INR 변화가 없는지 정기적으로 확인한다.",          # 확인 지시문
              "혈중농도에 영향이 없도록 투여 간격을 둔다.",
              "AUC에 영향은 없었으나 와파린과 병용 시 출혈 위험이 증가할 수 있다.",   # 반전 뒤 경고
              "케토코나졸과 병용 시 이 약의 혈중농도가 증가할 수 있다.",
              # 실데이터 오제외 사례: 다른 약의 증가가 같은 문장에 / '없거나' / 표
              "암로디핀과 병용투여시 시클로스포린의 최저혈중농도는 변화가 없거나 40%까지 증가하는 것으로 보고되었다.",
              "에티닐에스트라디올의 노출에는 영향이 없었으며, 레보노르게스트렐의 항정상태 노출은 20% 증가한 것으로 관찰됐다.",
              "멜록시캄과의 병용 투여 시 이 약의 AUC가 1.3배 증가하였고, 아세클로페낙, 나프록센은 차이가 없었다.",
              "라모트리진 영향 없음 영향 없음 페니토인 ↔ ↓(48%)"]:
        assert not E.is_negated(s), s


def test_link_item_drops_partner_of_no_effect_sentence():
    item = APIX_FAMO + " 케토코나졸과 병용 시 출혈 위험이 증가할 수 있다."
    found, negated = E.link_item(item, {"파모티딘": {"D2"}, "케토코나졸": {"D3"}})
    assert set(found) == {"케토코나졸"} and negated == 1
    # v6 부정은 다음 목록 항목으로 이어지지 않음 (v5의 '다음 약물과는 … 없었다. : 목록'과 다름)
    found, _ = E.link_item(APIX_FAMO + " ① 항응고제 : 와파린을 투여하는 환자에게 이 약을 추가하는 경우, INR을 모니터링해야 한다.",
                           {"파모티딘": {"D2"}, "와파린": {"D3"}})
    assert {t for t in found if not E.is_class(t)} == {"와파린"}


def test_check_label_negation_diff():
    sys.path.insert(0, str(HERE.parent / "checks"))
    import check_label_negation as C
    r = lambda s, p, cand, sup=3: {"subject_code": s, "partner_code": p, "relation": "caution",  # noqa: E731
                                   "candidate": cand, "support": sup, "subject": s, "partner": p, "evidence": ""}
    old = [r("A", "B", True), r("B", "A", True), r("A", "C", True), r("A", "D", True), r("A", "E", False)]
    new = [r("A", "C", False, 1), r("A", "D", True), r("A", "E", True)]
    d = C.diff_candidates(old, new)
    assert [len(d[k]) for k in ("근거 전부 부정문", "기준 미달", "새 candidate")] == [2, 1, 1]
    assert C.unordered(d["근거 전부 부정문"]) == {("A", "B")}


def test_contra_article_explanation_is_caution(tmp_path):
    rows = run(tmp_path)
    mtx = rows[("클로닉신", "메토트렉세이트", "contra")]                     # 목록형: 금지 유지
    assert (mtx["candidate"], mtx["severity"]) == ("True", "high")
    tac = rows[("클로닉신", "타크로리무스", "caution")]                      # 설명형: 주의, '신독성' → 높음
    assert (tac["candidate"], tac["severity"]) == ("True", "high") and "신독성" in tac["evidence"]
    assert ("클로닉신", "타크로리무스", "contra") not in rows
    fur = rows[("클로닉신", "푸로세미드", "caution")]                        # 설명형, 심각 표현 없음 → 보통
    assert (fur["candidate"], fur["severity"]) == ("True", "moderate")
    assert rows[("이부프로펜", "메토트렉세이트", "contra")]["severity"] == "high"   # 대표 금지 유지


def test_contra_form():
    assert E.contra_form("니모디핀과 리팜피신을 병용투여할 때 유효성이 감소할 수 있으므로 함께 투여하지 않는다.") == "ban"
    assert E.contra_form("아미오다론을 투여중인 환자") == "list"
    assert E.contra_form("항히스타민제: 아스테미졸, 미졸라스틴, 테르페나딘") == "list"
    assert E.contra_form("이 약과 병용 시 시롤리무스의 농도가 상승할 수 있다.") == "explain"
    assert E.contra_form("이 약과 병용 시 시롤리무스의 농도가 상승할 수 있다.", n_terms=5) == "list"   # 금기 표·긴 목록
    assert E.contra_form("아타자나비르(증가됨(boosted)) 칼슘채널차단제: 니솔디핀") == "list"


def test_check_label_contra_form_end_to_end():
    import argparse
    sys.path.insert(0, str(HERE.parent / "checks"))
    import check_label_contra_form as C
    E.latest_items = fake_latest
    products, g, index = E.load_inputs()
    args = argparse.Namespace(include_inactive=False, min_support=2, min_ratio=0.2, review=None)
    old, new = (C.edges(C.run_rules(products, g, index, on, args)) for on in (False, True))
    d = C.diff_edges(old, new)
    changed = {frozenset(e["names"]) for e in d["contra → caution"]}
    assert changed == {frozenset(("클로닉신", "타크로리무스")), frozenset(("클로닉신", "푸로세미드"))}
    assert {frozenset(e["names"]) for e in d["심각도 high → moderate"]} == {frozenset(("클로닉신", "푸로세미드"))}
    assert C.describe(C.find(new, "이부프로펜", "메토트렉세이트")).startswith("caution·contra / high")
    assert not d["사라진 쌍"] and not d["새 쌍"] and E.CONTRA_FORM_ENABLED


def test_evidence_prefers_sentence_with_caution_content(tmp_path, monkeypatch):
    monkeypatch.setattr(E, "V10_ENABLED", False)        # v8 근거 선택만 비교 (v10은 주장 없는 문장을 아예 지지로 세지 않음)
    asa = run(tmp_path)[("클로닉신", "아스피린", "caution")]
    assert "출혈의 위험이 증가" in asa["evidence"] and asa["evidence_seq"] == "K3"
    E.EVIDENCE_RANKING = False                       # v7: 가장 많이 나온 문장
    try:
        old = run(tmp_path)[("클로닉신", "아스피린", "caution")]
    finally:
        E.EVIDENCE_RANKING = True
    assert "일관된 증거는 없다" in old["evidence"]
    assert {k: v for k, v in old.items() if k not in ("evidence", "evidence_seq")} == \
           {k: v for k, v in asa.items() if k not in ("evidence", "evidence_seq")}     # 근거 표시만 바뀜


def test_pick_evidence_order():
    from collections import Counter
    no_claim = "아스피린과의 병용이 심혈관계 혈전반응의 위험을 감소시킬 수 있다는 일관된 증거는 없다."
    content = "와파린과 병용하면 출혈 위험이 증가할 수 있다."
    named = "이 약과 와파린을 병용하면 출혈 위험이 증가할 수 있다."
    bare = "와파린 등 쿠마린계 항응고제를 복용하고 있는 사람"
    assert E.pick_evidence(Counter({no_claim: 9, content: 1})) == content
    assert E.pick_evidence(Counter({bare: 5, content: 1})) == content          # 결과·위험 표현 우선
    assert E.pick_evidence(Counter({content: 5, named: 1})) == named           # 주어('이 약')가 있는 문장
    assert E.pick_evidence(Counter({"디곡신과 병용 시 혈중농도가 증가할 수 있다.": 1,
                                    "디곡신: 이부프로펜과 병용 시 혈중농도가 증가할 수 있다.": 1}),
                           subject_terms={"이부프로펜"}).startswith("디곡신:")              # 주어 성분 이름
    pk = "건강한 지원자에서 아스피린 병용 시 이 약의 AUC가 10% 증가하는 경향을 보였다."
    gi = "아스피린과 병용 시 위장관계 이상반응과 출혈이 나타날 수 있다."
    assert E.pick_evidence(Counter({pk: 3, gi: 1}), effects={"출혈"}) == gi          # 쌍의 주된 효과를 말하는 문장
    assert E.evidence_rank(gi, effects={"출혈"}) > E.evidence_rank(pk, effects={"출혈"}) > E.evidence_rank(no_claim)
    assert E.pick_evidence(Counter({"와파린": 3, content: 1})) == content      # 짧은 조각보다 문장


def test_check_label_evidence_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(E, "V10_ENABLED", False)        # v8 근거 선택만 비교 (v10은 주장 없는 문장을 아예 지지로 세지 않음)
    import argparse
    sys.path.insert(0, str(HERE.parent / "checks"))
    import check_label_evidence as C
    E.latest_items = fake_latest
    products, g, index = E.load_inputs()
    args = argparse.Namespace(include_inactive=False, min_support=2, min_ratio=0.2, review=None)
    old, new = (C.run_rules(products, g, index, on, args) for on in (False, True))
    c = C.compare(old, new)
    assert c["judgment_diff"] == [] and (c["no_claim_old"], c["no_claim_new"]) == (1, 0)
    assert [(n["subject"], n["partner"]) for _, n in c["changed"]] == [("클로닉신", "아스피린")]
    out = tmp_path / "ev.md"
    C.write_md(c, old, new, str(out))
    assert "출혈의 위험이 증가" in out.read_text(encoding="utf-8") and E.EVIDENCE_RANKING


def test_high_cue_bleeding_warnings():
    for s in ["와르파린의 병용은 출혈의 위험을 증가시킨다.", "출혈을 조장할 수 있으므로 주의한다.",
              "출혈이 발생할 위험이 증가할 수 있다.", "항응고제의 용량을 줄여야 하며"]:
        assert E.HIGH_CUE.search(s), s
    for s in ["그에 따른 출혈의 위험도 증가될 수 있다.", "INR 증가 보고가 있으므로 정기적으로 평가한다."]:
        assert not E.HIGH_CUE.search(s), s


ALIASES = [("비스테로이드성소염진통제", "C:NSAIDs"), ("비스테로이드소염제", "C:NSAIDs"), ("티아지드계이뇨제", "C:티아지드계 이뇨제"),
           ("이뇨제", "C:이뇨제"), ("항응고제", "C:항응고제")]


def test_class_terms_longest_without_overlap():
    got = E.class_terms("경구용 항응고제, 티아지드계 이뇨제 및 다른 비스테로이드성 소염진통제와 병용", ALIASES)
    assert got == {"항응고제": {"C:항응고제"}, "티아지드계이뇨제": {"C:티아지드계 이뇨제"}, "비스테로이드성소염진통제": {"C:NSAIDs"}}


def test_class_exclusion_paren_and_direct_kept(monkeypatch):
    monkeypatch.setattr(E, "_alias_cache", ALIASES)
    found, _ = E.link_item("비스테로이드소염제(아세틸살리실산 제외)와 병용 시 출혈 위험이 증가한다. 와파린과 병용 시 주의",
                           {E.normalize_spelling("아세틸살리실산"): {"D9"}, "와파린": {"D3"}})
    codes, _, _, excluded = found["C:비스테로이드소염제"]
    assert codes == {"C:NSAIDs"} and excluded == {"D9"}          # 괄호 속 '제외' 성분은 계열의 제외 성분
    assert E.normalize_spelling("아세틸살리실산") not in found and found["와파린"][3] == set()


def test_class_linking_off_is_v8(monkeypatch):
    monkeypatch.setattr(E, "CLASS_LINKING", False)
    found, _ = E.link_item("항응고제(와파린 등)와 병용 시 주의", {"와파린": {"D3"}})
    assert set(found) == {"와파린"}


def test_class_rows_in_summary(tmp_path):
    rows = run(tmp_path)
    cls = {k: r for k, r in rows.items() if r["is_class"] == "True"}
    assert cls and all(k[1] in {c["name"] for c in E.class_data()["classes"]} for k in cls)
    assert ("아세트아미노펜", "항응고제", "consult") in cls          # P4 상담 권고 목록


def test_check_class_pairs_end_to_end(tmp_path):
    import argparse
    sys.path.insert(0, str(HERE.parent / "checks"))
    import check_class_pairs as C
    E.latest_items = fake_latest
    products, g, index = E.load_inputs()
    args = argparse.Namespace(include_inactive=False, min_support=2, min_ratio=0.2, review=None)
    old, new = C.run_rules(products, g, index, False, args), C.run_rules(products, g, index, True, args)
    assert C.direct_diff(old, new) == []                          # 계열 인식은 직접 성분 관계를 바꾸지 않음
    assert not any(r["is_class"] for r in old) and any(r["is_class"] for r in new)
    edges = C.class_edges(new)
    members = {"항응고제": {"Dwar", "Dx"}}
    pairs = C.new_pairs({k: v for k, v in edges.items() if k[1] == "항응고제"}, members, set(), g)
    assert all(len(p) == 2 for p in pairs)
    C.write_md([], edges, new, pairs, set(), g, tmp_path / "label_class.md")
    assert "계열 경유로 새로 판단 가능해진 성분 쌍" in (tmp_path / "label_class.md").read_text(encoding="utf-8")


def test_class_terms_do_not_change_direct_contra_form(monkeypatch):
    # 금기 표 판단(약 5개 이상 = list)은 성분 수로만: 계열 4개가 더 적혀도 설명형(explain)은 그대로 (v8과 같음)
    monkeypatch.setattr(E, "_alias_cache", ALIASES + [("항혈소판제", "C:항혈소판제"), ("혈전용해제", "C:혈전용해제")])
    sent = "와파린, 항응고제, 항혈소판제, 혈전용해제, 이뇨제와 병용 시 출혈 위험이 증가할 수 있다."
    found, _ = E.link_item(sent, {"와파린": {"D3"}})
    monkeypatch.setattr(E, "CLASS_LINKING", False)
    v8, _ = E.link_item(sent, {"와파린": {"D3"}})
    assert found["와파린"][2] == v8["와파린"][2]
    assert len(found) == 5


def test_class_alias_same_as_ingredient_term_keeps_direct(monkeypatch):
    # 앞 문장에선 '휴먼인슐린'의 '인슐린'이 계열로, 뒤 문장에선 '인슐린'이 성분으로 → 성분 관계가 남아야 함 (v8과 같음)
    monkeypatch.setattr(E, "_alias_cache", [("인슐린", "C:인슐린")])
    item = "휴먼인슐린과 병용 시 주의한다. 인슐린과 병용 시 저혈당이 나타날 수 있다."
    found, _ = E.link_item(item, {"인슐린": {"D7"}})
    monkeypatch.setattr(E, "CLASS_LINKING", False)
    v8, _ = E.link_item(item, {"인슐린": {"D7"}})
    assert found["인슐린"] == v8["인슐린"] and "C:인슐린" in found


def test_v10_no_claim_sentences_are_negated():
    for s in ["아스피린과의 병용이 혈전반응의 위험을 감소시킬 수 있다는 일관된 증거는 없다.",
              "임상시험시에 함께 처방되었던 약물로는 갑상선 호르몬, 비스테로이드성 소염제 등이 있다.",
              "이뇨제를 병용하는 환자에서 이 약의 투여량 조절은 필요 하지 않다.",
              "기타 중추신경억제제와의 병용투여에 대해서는 평가 분석되지 않았다."]:
        assert E.negation_kind(s) == "v10", s
    assert E.negation_kind("근거는 부족하지만 와파린과 병용 시 출혈 위험이 증가할 수 있다.") is None   # 대조 뒤 위험
    assert E.negation_kind("와파린과 병용 시 출혈 위험이 증가할 수 있다.") is None


def test_v10_high_cue_and_ban_cue(monkeypatch):
    assert E.high_cue("병용 시 근육병증 또는 횡문근융해의 위험이 증가할 수 있다")
    assert E.high_cue("QTc 간격 연장 및 토르사드 드 포인트가 나타날 수 있다")
    assert E.contra_form("세인트존스워트를 함유하는 식품을 섭취하지 않는다") == "ban"
    monkeypatch.setattr(E, "V10_ENABLED", False)
    assert not E.high_cue("병용 시 근육병증 또는 횡문근융해의 위험이 증가할 수 있다")
    assert E.negation_kind("투여량 조절은 필요하지 않다.") is None


def test_check_label_v10_end_to_end(tmp_path):
    import argparse
    sys.path.insert(0, str(HERE.parent / "checks"))
    import check_label_v10 as C
    E.latest_items = fake_latest
    products, g, index = E.load_inputs()
    args = argparse.Namespace(include_inactive=False, min_support=2, min_ratio=0.2, review=None)
    old, new = C.run_rules(products, g, index, False, args), C.run_rules(products, g, index, True, args)
    c = C.compare(old, new)
    C.write_md(c, old, new, tmp_path / "v10.md")
    assert "label-rules-v9" in (tmp_path / "v10.md").read_text(encoding="utf-8")


def test_v10_keeps_claims_lists_and_tables():
    # 걸린 표현 뒤에 금지·위험 표현 / '…복용하는 환자' 목록의 '확립되지 않았다' / 상호작용 표(↔↑↓)는 부정 아님
    for s in ["CYP2D6 다형성은 일반적으로 알려져 있지 않기 때문에 이 약은 강한 CYP3A4 억제제와 함께 투여해서는 안된다.",
              "유기 질산염 제제를 정기적으로 혹은 간헐적으로 복용하는 환자 : 이 약 복용 후 질산염 제제를 투여해도 안전한 시기는 확립되지 않았다.",
              "아미트립틸린 ↔ 노르트립틸린 대사체의 AUC 20% 증가 NS : 혈장농도에 영향 없음 … 평가 분석되지 않았다"]:
        assert E.negation_kind(s) is None, s
    assert E.negation_kind("란소프라졸과 병용 시 혈청 농도가 경미하게 상승한다는 보고가 있었으나, 결과를 뒷받침할만한 자료는 없다.") == "v10"
    assert E.negation_kind("푸시딘산: 로수바스타틴과 푸시딘산의 상호작용 연구는 수행된 바 없다.") == "v10"
    assert E.negation_kind("상호작용 시험은 실시되지 않았으나 병용 시 출혈 위험이 증가할 수 있다.") is None


def test_v11_more_negations(monkeypatch):
    for s in ["다른 유도제(예, 카바마제핀, 페니토인)와의 임상적으로 관련된 영향은 예상되지 않는다.",
              "다파글리플로진의 약동학은 메트포르민, 시타글립틴, 글리메피리드에 의해 변하지 않았다.",
              "칼슘채널차단제 ① 펠로디핀, 니페디핀, 딜티아젬 : 연구된바 없다.",
              "온단세트론과 병용투여하는 것은 이 약의 약동학에 유의성 있는 영향을 나타내지 않았다.",
              "미코나졸과의 병용투여는 노출을 약간 증가시킬 수 있으나 임상적으로 유의하지는 않다.",
              "에리스로마이신과 같은 약동학적 약물상호작용을 하는 것으로 생각되지 않는다.",
              "약물-약물 상호작용들에 대한 가능성이 임상적으로 평가된 적은 없다.",
              "와파린, 디곡신, 히드로클로로티아지드와의 상호작용에 대한 임상시험이 있었다."]:
        assert E.negation_kind(s) in ("v10", "v5", "v6"), s
    monkeypatch.setattr(E, "V11_ENABLED", False)
    assert E.negation_kind("다른 유도제와의 임상적으로 관련된 영향은 예상되지 않는다.") is None


def test_v11_skip_self(monkeypatch):
    g = E.GraphData()
    for c, n in (("D1", "수크랄페이트수화물"), ("M1", "수크랄페이트"), ("D2", "피페라실린나트륨·타조박탐나트륨(8:1)"),
                 ("D3", "피페라실린수화물"), ("D4", "로사르탄"), ("D5", "이부프로펜"), ("D6", "덱시부프로펜")):
        g.ingredients[c] = {"name_kor": n, "aliases": []}
    assert E.skip_self(g, "D1", "M1", "") and E.skip_self(g, "D2", "D3", "")
    assert not E.skip_self(g, "D5", "D6", "")                    # 이부프로펜 ≠ 덱시부프로펜
    monkeypatch.setattr(E, "_class_members", {"C:안지오텐신 수용체 차단제": {"D4"}, "C:NSAIDs": {"D5"}})
    assert E.skip_self(g, "D4", "C:안지오텐신 수용체 차단제", "로사르탄 등 안지오텐신Ⅱ수용체 차단제를 병용투여하는 경우")
    assert not E.skip_self(g, "D5", "C:NSAIDs", "다른 비스테로이드성 소염진통제와 병용하지 않는다")   # '다른 …'은 유지
    monkeypatch.setattr(E, "_class_members", {"C:중추신경억제제": {"D5"}})
    assert not E.skip_self(g, "D5", "C:중추신경억제제", "가바펜틴과 마약류를 포함한 중추신경계 억제제의 병용투여")   # 묶음 계열


def test_v11_context_stop_words():
    found, _ = E.link_item("알라닌 아미노전이효소(ALT)가 증가하면 투여를 중단한다. 병용 시 주의", {"알라닌": {"D8"}})
    assert "알라닌" not in found


def test_apply_review_reads_several_files(tmp_path):
    a, b = tmp_path / "a.csv", tmp_path / "b.csv"
    a.write_text("subject_code,partner_code,claude,review\nD1,D2,O,\nD1,D3,O,\n", encoding="utf-8-sig")
    b.write_text("subject_code,partner_code,claude,review\nD3,D1,O,x\n", encoding="utf-8-sig")   # 뒤 파일·사람 판정 우선
    rows = [{"subject_code": "D1", "partner_code": "D2", "candidate": True, "reviewed": ""},
            {"subject_code": "D1", "partner_code": "D3", "candidate": True, "reviewed": ""}]
    E.apply_review(rows, f"{a},{b}")
    assert (rows[0]["reviewed"], rows[0]["candidate"]) == ("O", True)
    assert (rows[1]["reviewed"], rows[1]["candidate"]) == ("X", False)
