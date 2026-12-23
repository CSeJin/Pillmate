"""drugs.json ↔ Neo4j ↔ PostgreSQL 점검 규칙 (#24-3). DB 없이 조회 결과 모양의 입력으로 검사한다."""
import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "de/scripts/pipeline"))
spec = importlib.util.spec_from_file_location("diff_catalog_graph", ROOT / "de/scripts/pipeline/diff_catalog_graph.py")
X = importlib.util.module_from_spec(spec)
spec.loader.exec_module(X)

GRAPH = {frozenset(("이부프로펜", "메토트렉세이트")), frozenset(("케토롤락트로메타민", "나프록센"))}
CATALOG = [
    {"name_ko": "부루펜정", "ingredient": ["이부프로펜"],
     "combination_contraindication": ["네오메토주(메토트렉세이트)(수출명:Kalbe)"]},          # graph (이름에서 성분)
    {"name_ko": "낙센정", "ingredient": ["나프록센"],
     "combination_contraindication": ["대한케토롤락트로메타민주"]},                           # graph (그래프 제품 매핑)
    {"name_ko": "A정", "ingredient": ["나프록센나트륨"],
     "combination_contraindication": ["대한케토롤락트로메타민주"]},                           # normalization
    {"name_ko": "B정", "ingredient": ["이부프로펜"],
     "combination_contraindication": ["가상정(가상성분)"]},                                   # missing
    {"name_ko": "C정", "ingredient": ["이부프로펜"], "combination_contraindication": ["모르는주"]},  # partner_unknown
    {"name_ko": "D정", "ingredient": [], "combination_contraindication": ["네오메토주(메토트렉세이트)"]},  # product_unknown
    {"drug_id": "200000001", "name_ko": "E정", "ingredient": [],
     "combination_contraindication": ["네오메토주(메토트렉세이트)"]},                       # graph (그래프 item_seq로 성분)
    {"name_ko": "F정(이부프로펜)", "ingredient": [],
     "combination_contraindication": ["네오메토주(메토트렉세이트)"]},                       # graph (제품명 괄호)
]
PRODUCTS = {"200000001": ["이부프로펜"]}
PARTNERS = {"대한케토롤락트로메타민주": ["케토롤락트로메타민"]}


class ContraindicationDiffTests(unittest.TestCase):
    def test_classification(self):
        rep = X.diff_contraindications(CATALOG, PARTNERS, GRAPH, PRODUCTS)
        self.assertEqual(rep["entries"], {"graph": 4, "normalization": 1, "missing": 1,
                                          "partner_unknown": 1, "product_unknown": 1})
        self.assertEqual([p["pair"] for p in rep["pairs"]["missing"]], [["가상성분", "이부프로펜"]])
        self.assertEqual(rep["pairs"]["normalization"][0]["pair"], ["나프록센나트륨", "케토롤락트로메타민"])

    def test_ingredients_in_name(self):
        self.assertEqual(X.ingredients_in_name("네오메토주5mg/2mL(메토트렉세이트)(수출명:NeomethoInj.)(수출용)"),
                         ["메토트렉세이트"])
        self.assertEqual(X.ingredients_in_name("아큐베일점안액0.45%(케토롤락트로메타민염)(1회용)"), ["케토롤락트로메타민염"])
        self.assertEqual(X.ingredients_in_name("대한케토롤락트로메타민주"), [])


class ProductDiffTests(unittest.TestCase):
    def test_coverage(self):
        pg = [{"item_seq": "1", "name": "타이레놀정"}, {"item_seq": "2", "name": "하양환(팔미지황환)"},
              {"item_seq": "3", "name": "당사닌과립(당귀사역가오수유생강탕)"}, {"item_seq": None, "name": "이름만"}]
        rep = X.diff_products(pg, {"1": 1, "3": 0})
        self.assertEqual(rep["counts"], {"ok": 1, "not_in_graph": 1, "no_ingredients": 1, "no_item_seq": 1})
        self.assertEqual(rep["gap_herbal"], 2)


if __name__ == "__main__":
    unittest.main()


class KeepOtcTests(unittest.TestCase):
    """허가정보에서 확인되지 않는 검색 후보는 뺀다 (#24-3, 평가 sym-07)"""

    def test_unverified_dropped(self):
        import types
        sys.path.insert(0, str(ROOT / "de/scripts"))
        try:
            import vector_tools
        except ImportError as exc:      # psycopg2 등 DE 의존성이 없는 환경
            self.skipTest(str(exc))
        db = vector_tools.DrugVectorDB.__new__(vector_tools.DrugVectorDB)
        db.table = "t"
        permits = [{"item_seq": "1", "is_otc": True, "is_active": True, "etc_otc": "일반"},
                   {"item_seq": "2", "is_otc": True, "is_active": False, "etc_otc": "일반"},
                   {"item_seq": "3", "is_otc": False, "is_active": True, "etc_otc": "전문"}]
        db._rows = types.MethodType(lambda self, sql, params: permits, db)
        rows = [{"item_seq": "1", "name": "타이레놀"}, {"item_seq": "2", "name": "허가취소"},
                {"item_seq": "3", "name": "전문약"}, {"item_seq": "", "name": "하양환(팔미지황환)"},
                {"item_seq": "9", "name": "허가정보없음"}]
        self.assertEqual([r["name"] for r in db._keep_otc(rows)], ["타이레놀"])
