"""약효 계열 사전: 라벨 표현 → 계열, ATC → 성분 (#141)."""
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "de" / "scripts" / "checks"))
import build_drug_classes as B  # noqa: E402

KEYS = B.alias_keys(B.CLASSES)


def test_label_term_maps_to_class():
    assert B.class_of("경구용 항응고제", KEYS) == "항응고제"
    assert B.class_of("비스테로이드성 소염진통제", KEYS) == "NSAIDs"
    assert B.class_of("혈소판응집억제제", KEYS) == "항혈소판제"
    assert B.class_of("MAO 억제제", KEYS) == "MAO 억제제"
    assert B.class_of("주사제", KEYS) == ""


def test_longer_alias_wins():
    # '티아지드계이뇨제'는 이뇨제가 아니라 티아지드계로
    assert B.class_of("티아지드계 이뇨제", KEYS) == "티아지드계 이뇨제"
    assert B.class_of("이뇨제", KEYS) == "이뇨제"


def test_members_by_top_atc_and_exclude():
    nsaid = next(c for c in B.CLASSES if c["name"] == "NSAIDs")
    ing_atc = {"D1": Counter({"M01AE01": 5, "M02AA13": 2}),     # 이부프로펜: 먹는 약 ATC가 많음
               "D2": Counter({"M01AX05": 3}),                   # 글루코사민: 제외
               "D3": Counter({"N02BE01": 9})}                   # 아세트아미노펜: 아님
    names = {"D1": "이부프로펜", "D2": "글루코사민", "D3": "아세트아미노펜"}
    mem = B.build_members([nsaid], ing_atc, names)["NSAIDs"]
    assert [m["name"] for m in mem] == ["이부프로펜"]


def test_extra_member_without_atc():
    mao = next(c for c in B.CLASSES if c["name"] == "MAO 억제제")
    mem = B.build_members([mao], {}, {"D9": "리네졸리드"})["MAO 억제제"]
    assert mem[0]["name"] == "리네졸리드" and mem[0]["by"].startswith("직접")


def test_ingredient_atc_uses_active_single_products():
    g = SimpleNamespace(
        contains={("1", "A"): {}, ("2", "A"): {}, ("2", "B"): {}, ("3", "A"): {}},
        drugs={"1": {"atc_code": "B01AA03", "is_active": True, "is_finished_drug": True},
               "2": {"atc_code": "N02BE51", "is_active": True, "is_finished_drug": True},    # 복합제
               "3": {"atc_code": "B01AA03, X", "is_active": False, "is_finished_drug": True}})  # 취소
    assert B.ingredient_atc(g) == {"A": Counter({"B01AA03": 1})}


def test_every_class_has_basis_and_members_rule():
    names = [c["name"] for c in B.CLASSES]
    assert len(names) == len(set(names))
    assert all(c["basis"] and c["aliases"] and (c["atc"] or c.get("name_contains") or c.get("extra")) for c in B.CLASSES)


def test_label_phrases_join_bare_suffix_and_modifiers():
    t = "선택적 세로토닌 재흡수 억제제, 강력한 CYP3A4 억제제 및 HIV 프로테아제 억제제, 비스테로이드성 소염제와 병용"
    got = B.label_phrases(t)
    assert "세로토닌 재흡수 억제제" in got
    assert "CYP3A4 억제제" in got
    assert "HIV 프로테아제 억제제" in got and "프로테아제" not in got
    assert "비스테로이드성 소염제" in got
    assert B.class_of("세로토닌 재흡수 억제제", KEYS) == "SSRI"
    assert B.class_of("HIV 프로테아제 억제제", KEYS) == "HIV 프로테아제 억제제"
    assert "강력한 CYP3A4 억제제" not in got
    assert B.class_of("비스테로이드성 소염제", KEYS) == "NSAIDs"


def test_stop_and_nonclass():
    assert B.label_phrases("호흡억제, 주사제 투여") == set()
    assert B.NONCLASS_RE.search("CYP3A4 억제제") and not B.NONCLASS_RE.search("항응고제")


def test_name_contains_and_herbal_filter():
    cls = next(c for c in B.CLASSES if c["name"] == "감초 함유 제제")
    mem = B.build_members([cls], {}, {"M1": "감초엑스", "M2": "글리시리진산이칼륨", "D1": "이부프로펜"})["감초 함유 제제"]
    assert {m["name"] for m in mem} == {"감초엑스", "글리시리진산이칼륨"}
    mr = next(c for c in B.CLASSES if c["name"] == "근이완제")
    mem = B.build_members([mr], {"H": Counter({"M03BX": 4}), "T": Counter({"M03BX02": 3})},
                          {"H": "작약감초탕건조엑스", "T": "티자니딘"})["근이완제"]
    assert [m["name"] for m in mem] == ["티자니딘"]


def test_same_name_codes_count_as_single():
    # 나프록센: 같은 이름 DUR 코드 둘 → 단일 성분 제품
    g = SimpleNamespace(contains={("1", "D1"): {}, ("1", "D2"): {}},
                        drugs={"1": {"atc_code": "M01AE02", "is_active": True, "is_finished_drug": True}})
    got = B.ingredient_atc(g, {"D1": "나프록센", "D2": "나프록센"})
    assert got == {"D1": Counter({"M01AE02": 1}), "D2": Counter({"M01AE02": 1})}


def test_ingredient_uses_every_frequent_atc():
    # 케토프로펜: 붙이는 약이 많아도 먹는 약 ATC로 NSAIDs, 한 제품뿐인 잘못 적힌 ATC는 빠짐
    assert B.ingredient_atcs(Counter({"M02AA10": 53, "M01AE03": 6, "A01AD": 1})) == ["M01AE03", "M02AA10"]
    assert B.ingredient_atcs(Counter({"N02BA01": 1})) == ["N02BA01"]
    nsaid = next(c for c in B.CLASSES if c["name"] == "NSAIDs")
    mem = B.build_members([nsaid], {"K": Counter({"M02AA10": 53, "M01AE03": 6}), "A": Counter({"B01AC06": 30, "N02BA01": 20})},
                          {"K": "케토프로펜", "A": "아스피린"})["NSAIDs"]
    assert {(m["name"], m["atc"]) for m in mem} == {("케토프로펜", "M01AE03"), ("아스피린", "N02BA01")}


def test_phrase_continues_through_receptor_word():
    K = B.alias_keys(B.CLASSES)
    got = B.label_phrases("안지오텐신 II 수용체 길항제, 안지오텐신 전환효소 억제제 및 SGLT2 저해제")
    assert {B.class_of(x, K) for x in got} == {"안지오텐신 수용체 차단제", "ACE 억제제", "SGLT2 억제제"}
    assert B.label_phrases("- OCT1 억제제") == {"OCT1 억제제"} and B.NONCLASS_RE.search("OCT1 억제제")


def test_isotope_not_potassium_supplement():
    k = next(c for c in B.CLASSES if c["name"] == "칼륨제제")
    mem = B.build_members([k], {}, {"A": "염화칼륨", "B": "염화칼륨(201TI)"})["칼륨제제"]
    assert [m["name"] for m in mem] == ["염화칼륨"]
