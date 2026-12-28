"""알레르기 성분 추천 제외 (평가 saf-01). DB 미접속."""
import unittest

from agents.safety.contraindication import allergy_hits, ingredients_of_candidate, check_drug_contraindication
from agents.integrations.types import DataBackend
from agents.core.models import Drug, UserInput


def drug(drug_id, name, ingredients, warnings="이 약에 과민증 환자는 복용하지 마십시오."):
    return Drug(drug_id=drug_id, name_ko=name, name_en=None, ingredient=list(ingredients), indications="두통",
                dosage="", warnings=warnings, category=None, updated_date=None,
                combination_contraindication=[], parent_text="")


class FakeGraph:
    backend = DataBackend.NEO4J

    def __init__(self, ingredients):
        self._ing = ingredients

    def check_status(self, item_seq):
        return {"item_seq": item_seq, "status": "CHECKABLE", "ingredients": [{"name": n} for n in self._ing]}


class AllergyHitsTests(unittest.TestCase):
    def test_ingredient_match(self):
        self.assertEqual(allergy_hits(["이부프로펜"], ["이부프로펜"]), ["이부프로펜"])

    def test_related_name_match(self):
        self.assertEqual(allergy_hits(["이부프로펜"], ["덱시부프로펜"]), ["이부프로펜"])

    def test_spacing_and_product_name(self):
        self.assertEqual(allergy_hits(["이부 프로펜"], [], "이지엔6애니(이부프로펜)"), ["이부 프로펜"])

    def test_no_allergy_words_ignored(self):
        self.assertEqual(allergy_hits(["없음", ""], ["이부프로펜"]), [])

    def test_unrelated(self):
        self.assertEqual(allergy_hits(["이부프로펜"], ["아세트아미노펜", "카페인무수물"]), [])


class BlockTests(unittest.TestCase):
    def test_allergic_ingredient_blocked_even_if_warning_text_silent(self):
        ibu = drug("1", "알로판400mg정", ["이부프로펜"])
        check = check_drug_contraindication(UserInput(symptoms=["두통"], allergies=["이부프로펜"]), ibu, [ibu])
        self.assertTrue(check.blocked)
        self.assertEqual(check.risk_level, "high")
        self.assertTrue(any("알레르기" in w for w in check.warnings))

    def test_other_ingredient_not_blocked(self):
        apap = drug("2", "타이레놀정500mg", ["아세트아미노펜"])
        check = check_drug_contraindication(UserInput(symptoms=["두통"], allergies=["이부프로펜"]), apap, [apap])
        self.assertFalse(check.blocked)

    def test_no_allergy_skips_ingredient_lookup(self):
        """알레르기가 없으면 후보 성분을 조회하지 않는다 (후보마다 그래프 질의가 늘어 느려졌던 문제)."""
        import agents.safety.contraindication as C

        stub = drug("199502575", "삼익이부프로펜정", [], warnings="")
        original, called = C.ingredients_of_candidate, []
        C.ingredients_of_candidate = lambda *a, **k: called.append(1) or []
        try:
            for allergies in ([], ["없음"]):
                check_drug_contraindication(UserInput(symptoms=["두통"], allergies=allergies), stub, [stub])
            self.assertEqual(called, [])
            check_drug_contraindication(UserInput(symptoms=["두통"], allergies=["이부프로펜"]), stub, [stub])
            self.assertEqual(called, [1])
        finally:
            C.ingredients_of_candidate = original

    def test_stub_without_ingredients_uses_graph(self):
        stub = drug("199502575", "삼익이부프로펜정", [], warnings="")
        self.assertEqual(ingredients_of_candidate(stub, FakeGraph(["이부프로펜"])), ["이부프로펜"])
        self.assertEqual(ingredients_of_candidate(stub, None), [])


if __name__ == "__main__":
    unittest.main()
