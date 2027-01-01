"""#190 재임베딩·공개: Colab 노트북의 기준일 폴더, 기준일 비교 스크립트 판단 로직 (DB·S3 미접속)."""
import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "compare_vector_dates", ROOT / "de" / "scripts" / "eval" / "compare_vector_dates.py")
V = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(V)

NB = ROOT / "de" / "colab" / "drug_rag_embedding_v2.ipynb"


def cells():
    return ["".join(c["source"]) for c in json.loads(NB.read_text(encoding="utf-8"))["cells"]]


class NotebookDateTests(unittest.TestCase):
    """새 수집본을 돌릴 때 예전 체크포인트를 건너뛰지 않고, 덤프 폴더가 수집 기준일이어야 한다."""

    def test_checkpoint_folder_has_data_date(self):
        src = "\n".join(cells())
        self.assertIn("CHECKPOINT_PREFIX = f'gold/vector_{RUN_ID}/{DATA_DATE}/parts'", src)
        self.assertNotIn("CHECKPOINT_PREFIX = f'gold/vector_{RUN_ID}/parts'", src)

    def test_dump_folder_is_data_date(self):
        src = "\n".join(cells())
        self.assertIn('dump_key = f"gold/pgvector_dump/{DATA_DATE}/', src)
        self.assertNotIn("datetime.now()", src)

    def test_sources_follow_data_date(self):
        src = "\n".join(cells())
        self.assertIn("latest_keys(prefix, DATA_DATE)", src)
        self.assertIn("all_date_keys(prefix, DATA_DATE)", src)
        self.assertIn("ver=DATA_DATE", src)

    def test_data_date_defined_before_use(self):
        cs = cells()
        first = next(i for i, c in enumerate(cs) if "CHECKPOINT_PREFIX = " in c)
        uses = [i for i, c in enumerate(cs) if "CHECKPOINT_PREFIX" in c and "CHECKPOINT_PREFIX = " not in c]
        self.assertTrue(uses and min(uses) > first)


class CompareDatesTests(unittest.TestCase):
    def test_dump_label(self):
        self.assertEqual(V.dump_label("drug_rag", "restored from gold/pgvector_dump/2026-12-31/drug_rag_v2.dump"),
                         "drug_rag (2026-12-31)")
        self.assertEqual(V.dump_label("drug_rag_new", None), "drug_rag_new")

    def test_count_rows_union(self):
        rows = V.count_rows({("a", "-"): 100, ("b", "-"): 10}, {("a", "-"): 110, ("c", "x"): 5})
        self.assertEqual(rows, [(("a", "-"), 100, 110, 10, 0.1), (("b", "-"), 10, 0, -10, -1.0),
                                (("c", "x"), 0, 5, 5, None)])

    def test_top1_changed(self):
        self.assertFalse(V.top1_changed([("타이레놀정", "", "", 0.9)], [(" 타이레놀정", "", "", 0.8)]))
        self.assertTrue(V.top1_changed([("타이레놀정", "", "", 0.9)], [("게보린정", "", "", 0.9)]))
        self.assertTrue(V.top1_changed([], [("게보린정", "", "", 0.9)]))
        self.assertFalse(V.top1_changed([], []))


if __name__ == "__main__":
    unittest.main()
