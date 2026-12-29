"""제품 찾기 정렬 (#86): '(수출명:…)'만 붙은 국내 제품도 대표 제품이 되고, 괄호·제형을 뗀 이름이 같으면 앞에 둔다."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "de" / "scripts"))
import graph_tools as G  # noqa: E402

# Cypher 정렬(허가 유효 → 수출용 아님 → … → 이름이 짧은 순)을 거친 모양
ROWS = [
    {"item_seq": "1", "name": "게보린소프트연질캡슐", "is_otc": True, "is_active": True},
    {"item_seq": "2", "name": "게보린브이정(아세트아미노펜)", "is_otc": True, "is_active": True},
    {"item_seq": "3", "name": "게보린정(수출명:돌로린정)", "is_otc": True, "is_active": True},
]


class FakeGraph(G.DrugGraph):
    def __init__(self, rows):
        self.rows = rows

    def _run(self, query, **params):
        return [dict(r) for r in self.rows][: params.get("limit") or None]


class FindDrugOrderTests(unittest.TestCase):
    def test_base_name(self):
        self.assertEqual(G.base_product_name("게보린정(수출명:돌로린정)"), "게보린")
        self.assertEqual(G.base_product_name("게보린정(수출명:돌로린정)", keep_form=True), "게보린정")
        self.assertEqual(G.base_product_name("타이레놀정500밀리그람(아세트아미노펜)"), "타이레놀")
        self.assertEqual(G.base_product_name("오라메디연고{수출명:오라메디파스타(ORAMEDYPASTE)}", keep_form=True), "오라메디연고")

    def test_brand_name_prefers_base_match(self):
        g = FakeGraph(ROWS)
        self.assertEqual(g.find_drug("게보린", limit=1)[0]["item_seq"], "3")
        self.assertEqual(g.find_drug("게보린정", limit=1)[0]["item_seq"], "3")
        self.assertEqual(g.find_drug("게보린 소프트", limit=1)[0]["item_seq"], "1")   # 부분 일치는 Cypher 순서 유지

    def test_exact_name_first(self):
        rows = ROWS + [{"item_seq": "4", "name": "게보린", "is_otc": True, "is_active": True}]
        self.assertEqual(FakeGraph(rows).find_drug("게보린", limit=1)[0]["item_seq"], "4")

    def test_brand_prefers_basic_form(self):
        # Cypher에서 이름 길이가 같아 순서가 정해지지 않던 경우 (#159)
        rows = [
            {"item_seq": "202200407", "name": "타이레놀8시간이알서방정(아세트아미노펜)", "is_otc": True, "is_active": True},
            {"item_seq": "200300001", "name": "타이레놀산500밀리그램(아세트아미노펜)", "is_otc": True, "is_active": True},
            {"item_seq": "198500001", "name": "타이레놀정500밀리그람(아세트아미노펜)", "is_otc": True, "is_active": True},
        ]
        self.assertEqual([r["item_seq"] for r in FakeGraph(rows).find_drug("타이레놀", limit=3)],
                         ["198500001", "200300001", "202200407"])
        # 특수 제형을 직접 말하면 그 제품
        self.assertEqual(FakeGraph(rows).find_drug("타이레놀8시간", limit=1)[0]["item_seq"], "202200407")

    def test_form_rank(self):
        self.assertEqual(G.form_rank("타이레놀정500밀리그람(아세트아미노펜)", "타이레놀"), 0)
        self.assertEqual(G.form_rank("게보린정(수출명:돌로린정)", "게보린"), 0)
        self.assertEqual(G.form_rank("게보린소프트연질캡슐", "게보린소프트"), 0)
        self.assertEqual(G.form_rank("타이레놀산500밀리그램", "타이레놀"), 1)
        self.assertEqual(G.form_rank("타이레놀8시간이알서방정", "타이레놀"), 2)
        self.assertEqual(G.form_rank("아스피린장용정100밀리그램", "아스피린"), 2)
        self.assertEqual(G.form_rank("무슨약ER정", "무슨약"), 2)

    def test_name_query_fetches_wide_window(self):
        seen = {}

        class G2(FakeGraph):
            def _run(self, query, **params):
                seen["limit"] = params["limit"]
                return super()._run(query, **params)
        G2(ROWS).find_drug("게보린", limit=1)
        self.assertGreaterEqual(seen["limit"], G.FIND_NAME_WINDOW)   # 긴 이름의 기본 제형도 재정렬 대상에 (#159)
        G2(ROWS).find_drug("197900277", limit=1)
        self.assertEqual(seen["limit"], 5)

    def test_item_seq_tiebreak_in_query(self):
        self.assertIn("size(d.name), d.item_seq", G.Q_FIND)

    def test_export_only_regex_in_query(self):
        self.assertIn("수출[ ]*(전)?용", G.Q_FIND)
        self.assertNotIn("d.name CONTAINS '수출'", G.Q_FIND)


if __name__ == "__main__":
    unittest.main()


# ── #159: 붙여 쓴 특수 제형 이름 ──────────────────
def test_mention_keeps_release_form():
    from agents.conversation.service_router import find_drug_mentions
    lex = ["타이레놀", "게보린"]
    assert find_drug_mentions("7살 아이한테 타이레놀8시간이알서방정 먹여도 돼?", lex) == [("타이레놀8시간이알서방정", 8)]
    assert find_drug_mentions("타이레놀 서방정 먹어도 돼?", lex) == [("타이레놀 서방정", 0)]
    assert find_drug_mentions("타이레놀이랑 게보린 같이 먹어도 돼?", lex) == [("타이레놀", 0), ("게보린", 7)]
    assert find_drug_mentions("타이레놀정 먹어도 돼?", lex) == [("타이레놀", 0)]
    assert find_drug_mentions("타이레놀이랑 서방정", lex) == [("타이레놀", 0)]


def test_release_name_ingredients():
    from agents.pipeline.drug_lexicon import ingredients_of_name
    assert ingredients_of_name("타이레놀8시간이알서방정") == ingredients_of_name("타이레놀")
    assert ingredients_of_name("타이레놀없는이름") == []


def test_release_fallback_keeps_special_form_only():
    rows = [{"item_seq": "1", "name": "타이레놀정500밀리그람(아세트아미노펜)", "is_otc": True, "is_active": True},
            {"item_seq": "2", "name": "타이레놀8시간이알서방정(아세트아미노펜)", "is_otc": True, "is_active": True}]
    c = object.__new__(G.DrugGraph)
    c._cached = lambda key, fn: [] if key[3] != "타이레놀" else list(rows)
    c._run = None
    assert [r["item_seq"] for r in c.find_drug("타이레놀서방정")] == ["2"]
    assert c.find_drug("게보린서방정") == []
