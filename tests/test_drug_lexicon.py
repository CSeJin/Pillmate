"""약 이름 사전 export 규칙 (#22). Neo4j 없이 그래프 조회 결과 모양의 입력으로 검사한다."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("export_drug_lexicon", ROOT / "de/scripts/pipeline/export_drug_lexicon.py")
X = importlib.util.module_from_spec(spec)
spec.loader.exec_module(X)

INGREDIENTS = [
    {"name_kor": "이부프로펜", "name_eng": "Ibuprofen", "aliases": [], "in_dur": True},
    {"name_kor": "와파린나트륨", "name_eng": "Warfarin Sodium", "aliases": [], "in_dur": True},
    {"name_kor": "실데나필시트르산염", "name_eng": "Sildenafil Citrate", "aliases": [], "in_dur": True},
    {"name_kor": "니트로글리세린", "name_eng": "", "aliases": []},
    {"name_kor": "아세트아미노펜", "name_eng": "Acetaminophen", "aliases": ["파라세타몰"], "in_dur": True},
    # 허가정보 성분: 영문명 순서가 어긋나 있어 쓰지 않는다 (#71)
    {"name_kor": "작약가루", "name_eng": "Ibuprofen", "aliases": ["Ibuprofen", "작약분"]},
    {"name_kor": "감초", "name_eng": "Acetaminophen", "aliases": ["Acetaminophen"]},
    {"name_kor": "", "name_eng": "x", "aliases": []},
    {"name_kor": "건강", "name_eng": "", "aliases": []},       # 한약재(건강=말린 생강)지만 일상어 → 제외
    {"name_kor": "홍삼", "name_eng": "", "aliases": []},       # 허용 목록
    {"name_kor": "정제수", "name_eng": "", "aliases": []},     # 첨가제 → 제외
    {"name_kor": "카페인", "name_eng": "Caffeine", "aliases": ["무수카페인"], "in_dur": True},
]
DRUGS = [
    {"name": "타이레놀정500밀리그람(아세트아미노펜)", "ingredients": ["아세트아미노펜"]},
    {"name": "쿠파린정5밀리그램(와파린나트륨)", "ingredients": ["와파린나트륨"]},
    {"name": "비아그라정50밀리그램(실데나필시트르산염)", "ingredients": ["실데나필시트르산염"]},
    {"name": "판콜에이내복액", "ingredients": ["아세트아미노펜", "클로르페니라민"]},
    {"name": "감기정", "ingredients": ["아세트아미노펜"]},           # 일반 단어 → 제외
    {"name": "나라정", "ingredients": ["아세트아미노펜"]},           # 2글자 브랜드 → 제외
    {"name": "성분없는정", "ingredients": []},                       # 성분 연결 없음 → 제외
    {"name": "게보린정(수출명:돌로린정)", "ingredients": ["아세트아미노펜", "카페인"]},   # 국내 판매 (#86)
    {"name": "오라메디연고{수출명:오라메디파스타(ORAMEDYPASTE)}", "ingredients": ["트리암시놀론"]},
    {"name": "마바정(수출용)", "ingredients": ["이부프로펜"]},          # 수출 전용 → 제외
    {"name": "판콜에스내복액", "ingredients": ["아세트아미노펜", "카페인"]},
    {"name": "펜잘큐정", "ingredients": ["아세트아미노펜", "카페인"]},
]


class ExportRuleTests(unittest.TestCase):
    def setUp(self):
        self.lex = X.build_lexicon(INGREDIENTS, DRUGS)

    def test_ingredient_aliases(self):
        ing = self.lex["ingredients"]
        self.assertEqual(ing["와파린"], ["와파린나트륨"])        # 염 제거
        self.assertEqual(ing["실데나필"], ["실데나필시트르산염"])
        self.assertEqual(ing["ibuprofen"], ["이부프로펜"])       # 영문 소문자
        self.assertEqual(ing["파라세타몰"], ["아세트아미노펜"])  # 그래프 별칭
        self.assertIn("니트로글리세린", ing)

    def test_english_names_from_dur_only(self):
        ing = self.lex["ingredients"]
        self.assertEqual(ing["ibuprofen"], ["이부프로펜"])          # 작약가루 제외
        self.assertEqual(ing["acetaminophen"], ["아세트아미노펜"])
        self.assertEqual(ing["warfarin"], ["와파린나트륨"])        # 염 표기를 뗀 영문명
        self.assertNotIn("Ibuprofen", ing)                          # 대문자 키 없음
        self.assertEqual(ing["작약분"], ["작약가루"])               # 한글 별칭은 그대로

    def test_product_aliases(self):
        prod = self.lex["products"]
        self.assertEqual(prod["타이레놀"], ["아세트아미노펜"])
        self.assertIn("타이레놀정", prod)
        self.assertEqual(prod["비아그라"], ["실데나필시트르산염"])   # 전문의약품 포함
        self.assertIn("판콜에이", prod)

    def test_export_name_kept_export_only_dropped(self):
        prod = self.lex["products"]
        self.assertEqual(prod["게보린"], ["아세트아미노펜", "카페인"])
        self.assertIn("오라메디연고", prod)
        self.assertIn("오라메디", prod)
        self.assertNotIn("마바정", prod)
        self.assertNotIn("마바", X.all_names(self.lex))

    def test_caffeine_is_ingredient(self):
        ing = self.lex["ingredients"]
        self.assertEqual(ing["카페인"], ["카페인"])
        self.assertEqual(ing["무수카페인"], ["카페인"])
        self.assertEqual(X.mentions("카페인 먹어도 돼?", X.all_names(self.lex)), ["카페인"])

    def test_brand_alias_unions_variants(self):
        self.assertEqual(self.lex["products"]["판콜"], ["아세트아미노펜", "카페인", "클로르페니라민"])
        self.assertEqual(self.lex["products"]["펜잘"], ["아세트아미노펜", "카페인"])
        lex = X.build_lexicon(INGREDIENTS, [d for d in DRUGS if d["name"] != "판콜에스내복액"])
        self.assertNotIn("판콜", lex["products"])               # 대표 제품이 하나라도 없으면 만들지 않음

    def test_excluded(self):
        names = X.all_names(self.lex)
        self.assertIn("홍삼", self.lex["ingredients"])
        for bad in ("감기", "나라", "성분없는", "x", "건강", "정제수"):
            self.assertNotIn(bad, names)

    def test_mentions_prefers_longer(self):
        names = X.all_names(self.lex)
        self.assertEqual(X.mentions("타이레놀정이랑 와파린 같이?", names), ["타이레놀정", "와파린"])

    def test_loader(self):
        from agents.pipeline.drug_lexicon import ingredients_of_name, lexicon_names, load_lexicon

        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "lex.json"
            p.write_text(json.dumps(self.lex, ensure_ascii=False), encoding="utf-8")
            load_lexicon.cache_clear()
            self.assertEqual(ingredients_of_name("와파린", str(p)), ["와파린나트륨"])
            self.assertEqual(ingredients_of_name("타이레놀", str(p)), ["아세트아미노펜"])
            self.assertEqual(lexicon_names(str(p))[0], max(lexicon_names(str(p)), key=len))
            self.assertEqual(load_lexicon(str(Path(d) / "none.json")), {"ingredients": {}, "products": {}})


@unittest.skipUnless((ROOT / "data/drug_lexicon.json").exists(), "data/drug_lexicon.json 없음 (export 전)")
class GeneratedLexiconTests(unittest.TestCase):
    """완료 기준: 평가셋 약 조합 문항의 모든 약 이름이 사전에 있음"""

    def test_eval_names_covered(self):
        lex = json.loads((ROOT / "data/drug_lexicon.json").read_text(encoding="utf-8"))
        self.assertEqual(X.check(lex)["eval_missing"], [])


if __name__ == "__main__":
    unittest.main()


def test_korean_names_only_for_single_ingredient(tmp_path):
    """영문 성분명 → 한글 (#71): 대소문자 무시, 성분 하나로 정해질 때만, 다른 영문 단어 안에서는 바꾸지 않는다."""
    from agents.pipeline.drug_lexicon import korean_names

    p = tmp_path / "lex.json"
    p.write_text(json.dumps({"ingredients": {"ibuprofen": ["이부프로펜"], "ginseng": ["인삼", "홍삼"]},
                             "products": {}}), encoding="utf-8")
    assert korean_names("IBUPROFEN 먹어도 돼?", str(p)) == ("이부프로펜 먹어도 돼?", [("IBUPROFEN", "이부프로펜")])
    assert korean_names("ginseng 먹어도 돼?", str(p))[1] == []
    assert korean_names("ibuprofenx 먹어도 돼?", str(p))[1] == []
