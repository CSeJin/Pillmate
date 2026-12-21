"""restore_vector_local.py 판단 로직 (DB·S3 미접속)."""
import importlib.util
import unittest
from pathlib import Path

_PATH = Path(__file__).resolve().parents[1] / "de" / "scripts" / "pipeline" / "restore_vector_local.py"
_spec = importlib.util.spec_from_file_location("restore_vector_local", _PATH)
R = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(R)

FULL = {t: 30_000 for t in R.DOC_TYPES}   # 8종 × 3만 = 24만


class PickLatestDumpTests(unittest.TestCase):
    def test_latest_date_wins(self):
        keys = [
            "gold/pgvector_dump/2026-10-08/drug_rag_v2.dump",
            "gold/pgvector_dump/2026-10-22/drug_rag_v3.dump",
            "gold/pgvector_dump/2026-09-30/drug_rag_v9.dump",
        ]
        self.assertEqual(R.pick_latest_dump(keys), "gold/pgvector_dump/2026-10-22/drug_rag_v3.dump")

    def test_same_date_uses_last_name(self):
        keys = ["gold/pgvector_dump/2026-10-22/drug_rag_a.dump", "gold/pgvector_dump/2026-10-22/drug_rag_b.dump"]
        self.assertEqual(R.pick_latest_dump(keys), keys[1])

    def test_ignores_non_dump_keys(self):
        keys = ["gold/pgvector_dump/", "gold/pgvector_dump/2026-10-22/readme.txt",
                "gold/pgvector_dump/latest/drug.dump", "gold/vector_v2/parts/0001.parquet"]
        self.assertIsNone(R.pick_latest_dump(keys))


class LocalTargetTests(unittest.TestCase):
    def test_local_hosts_allowed(self):
        for host in ("localhost", "127.0.0.1", "postgres", "LOCALHOST "):
            R.check_local_target(host)

    def test_remote_host_refused(self):
        for host in ("43.200.194.39", "db.example.com", "", None):
            with self.assertRaises(SystemExit):
                R.check_local_target(host)


class TocTests(unittest.TestCase):
    TOC = """;
; Archive created at 2026-10-22 08:00:00 UTC
;     dbname: drug_rag
215; 1259 16390 TABLE public drug_documents_v2 postgres
214; 1259 16389 SEQUENCE public drug_documents_v2_id_seq postgres
3401; 0 16390 TABLE DATA public drug_documents_v2 postgres
3250; 1259 16401 INDEX public drug_documents_v2_hnsw_drug_usage postgres
"""

    def test_tables_from_toc(self):
        self.assertEqual(R.toc_tables(self.TOC), {"drug_documents_v2"})

    def test_archive_table_detected(self):
        toc = self.TOC + "216; 1259 16500 TABLE public dur_interaction_archive postgres\n"
        self.assertEqual(R.toc_tables(toc), {"drug_documents_v2", "dur_interaction_archive"})


class StateTests(unittest.TestCase):
    def test_already_restored_matches_exact_key(self):
        key = "gold/pgvector_dump/2026-10-22/drug_rag_v3.dump"
        self.assertTrue(R.already_restored(R.COMMENT_PREFIX + key, key))
        self.assertFalse(R.already_restored(R.COMMENT_PREFIX + key, key.replace("v3", "v4")))
        self.assertFalse(R.already_restored(None, key))

    def test_pgvector_version(self):
        self.assertGreaterEqual(R.parse_version("0.8.0"), R.MIN_PGVECTOR)
        self.assertLess(R.parse_version("0.4.4"), R.MIN_PGVECTOR)


class ClientVersionTests(unittest.TestCase):
    def test_same_major_ok(self):
        R.check_client_matches_server("pg_restore (PostgreSQL) 15.10 (Debian 15.10-0+deb12u1)", 150010)

    def test_newer_client_refused(self):
        with self.assertRaises(SystemExit):
            R.check_client_matches_server("pg_restore (PostgreSQL) 17.2 (Debian 17.2-1)", 150010)


class VerifyCountsTests(unittest.TestCase):
    def test_full_restore_passes(self):
        self.assertEqual(R.verify_counts(FULL, min_total=200_000), [])

    def test_missing_doc_type(self):
        counts = dict(FULL)
        counts.pop("symptom_redflag")
        problems = R.verify_counts(counts, min_total=0)
        self.assertEqual(len(problems), 1)
        self.assertIn("symptom_redflag", problems[0])

    def test_too_few_rows(self):
        self.assertTrue(R.verify_counts({t: 10 for t in R.DOC_TYPES}, min_total=200_000))

    def test_expected_total_mismatch(self):
        self.assertTrue(R.verify_counts(FULL, min_total=0, expected_total=240_001))
        self.assertEqual(R.verify_counts(FULL, min_total=0, expected_total=240_000), [])


if __name__ == "__main__":
    unittest.main()
