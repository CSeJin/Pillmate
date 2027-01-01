"""#191 drug_rag_pipeline DAG: 파생물 단계 순서·명령 (Airflow 없이 가짜 모듈로 DAG 파일을 읽음)."""
import importlib.util
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DAG_PATH = ROOT / "de" / "dags" / "drug_rag_pipeline.py"


class _Node:
    """BashOperator·TaskGroup 공통: >> 로 만든 간선을 EDGES에 남김"""
    def _targets(self, other):
        return other if isinstance(other, list) else [other]

    def __rshift__(self, other):
        for o in self._targets(other):
            EDGES.add((self.name, o.name))
        return other

    def __rrshift__(self, other):          # [a, b] >> self
        for o in self._targets(other):
            EDGES.add((o.name, self.name))
        return self


EDGES: set = set()
GROUPS: list = []


class BashOperator(_Node):
    def __init__(self, task_id, bash_command="", **kw):
        prefix = GROUPS[-1].name + "." if GROUPS else ""
        self.name, self.bash_command, self.kw = prefix + task_id, bash_command, kw
        TASKS[self.name] = self
        if GROUPS:
            GROUPS[-1].children[self.name] = self


class TaskGroup(_Node):
    def __init__(self, group_id, tooltip=""):
        self.name, self.children = group_id, {}

    def __enter__(self):
        GROUPS.append(self)
        return self

    def __exit__(self, *a):
        GROUPS.pop()


class DAG:
    def __init__(self, dag_id, **kw):
        self.params = kw.get("params", {})

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


TASKS: dict = {}


def _load():
    EDGES.clear()
    TASKS.clear()
    fake = {
        "airflow": types.ModuleType("airflow"),
        "airflow.models": types.ModuleType("airflow.models"),
        "airflow.models.param": types.ModuleType("airflow.models.param"),
        "airflow.operators": types.ModuleType("airflow.operators"),
        "airflow.operators.bash": types.ModuleType("airflow.operators.bash"),
        "airflow.utils": types.ModuleType("airflow.utils"),
        "airflow.utils.task_group": types.ModuleType("airflow.utils.task_group"),
    }
    fake["airflow"].DAG = DAG
    fake["airflow.models.param"].Param = lambda default, **kw: default
    fake["airflow.operators.bash"].BashOperator = BashOperator
    fake["airflow.utils.task_group"].TaskGroup = TaskGroup
    saved = {k: sys.modules.get(k) for k in fake}
    sys.modules.update(fake)
    try:
        spec = importlib.util.spec_from_file_location("drug_rag_pipeline_dag", DAG_PATH)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


class PipelineDagTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load()
        cls.edges = set(EDGES)
        cls.tasks = dict(TASKS)

    def test_order(self):
        for edge in [("etl", "check_silver"), ("check_silver", "compare_silver"), ("check_silver", "derive_silver"),
                     ("derive_silver.build_drug_classes", "derive_silver.label_interaction"),
                     ("derive_silver", "load_graph_local"), ("load_graph_local", "derive_graph"),
                     ("derive_graph", "diff_catalog_graph"), ("diff_catalog_graph", "check_graph_local"),
                     ("check_graph_local", "next_steps")]:
            self.assertIn(edge, self.edges)

    def test_graph_loaded_once(self):
        loads = [n for n, t in self.tasks.items() if "load_graph.py" in t.bash_command]
        self.assertEqual(loads, ["load_graph_local"])

    def test_derived_uploads_from_local_graph(self):
        for n in ("derive_graph.export_drug_lexicon", "derive_graph.build_atc_inferred",
                  "derive_graph.build_herbal_ingredients"):
            self.assertIn("--target local --upload", self.tasks[n].bash_command)
        self.assertIn("build_drug_classes.py --upload", self.tasks["derive_silver.build_drug_classes"].bash_command)

    def test_label_interaction_reads_review_and_uploads(self):
        cmd = self.tasks["derive_silver.label_interaction"].bash_command
        self.assertIn("--review etl/reviews.csv --upload", cmd)
        self.assertIn("--csv /tmp/", cmd)          # 검수용 CSV를 저장소에 남기지 않음
        self.assertNotIn("--classes-file", cmd)    # 그래프 적재와 같은 silver 사전

    def test_checks_fail_dag(self):
        for n in ("diff_catalog_graph", "check_graph_local", "derive_graph.export_drug_lexicon"):
            self.assertEqual(self.tasks[n].kw.get("retries"), 0)
        self.assertIn("--max-gap-ratio {{ params.max_catalog_gap }}", self.tasks["diff_catalog_graph"].bash_command)

    def test_from_derive_skips_upstream_only(self):
        for n, t in self.tasks.items():
            skip = "params.from_derive" in t.bash_command
            upstream = n.startswith(("collect.", "etl.")) or n in ("check_silver", "compare_silver")
            self.assertEqual(skip, upstream, n)


class ScriptTests(unittest.TestCase):
    def _load(self, name, rel):
        spec = importlib.util.spec_from_file_location(name, ROOT / rel)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_compare_silver_previous_date(self):
        sys.path.insert(0, str(ROOT / "de" / "scripts" / "pipeline"))
        try:
            C = self._load("compare_silver_t", "de/scripts/pipeline/compare_silver.py")
        except ImportError as e:
            self.skipTest(str(e))
        keys = ["silver/drugs/drug_permit/2026-10-22/a.json", "silver/drugs/drug_permit/2026-12-31/a.json",
                "silver/drugs/drug_permit/2027-01-09/a.json"]
        self.assertEqual(C.previous_date(keys, "2027-01-09"), "2026-12-31")
        self.assertIsNone(C.previous_date(keys[:1], "2026-10-22"))
        self.assertEqual(C.report_key("2027-01-09"), "gold/reports/2027-01-09/silver_compare.md")

    def test_load_report_compare(self):
        R = self._load("load_report_t", "de/scripts/pipeline/load_report.py")
        prev = R.build_report({"CONTAINS_염이름매칭연결": 0, "CONTAINS_D코드연결": 80000},
                              {f"M{i:04d}": 1 for i in range(100)}, "2026-10-22", "local")
        cur = R.build_report({"CONTAINS_염이름매칭연결": 1272, "CONTAINS_D코드연결": 79800},
                             {f"M{i:04d}": 1 for i in range(38, 110)}, "2026-12-31", "local")
        cmp, warns = R.compare(prev, cur)
        self.assertEqual(cmp["base"], "2026-10-22")
        self.assertEqual(len(cmp["removed_materials"]), 38)
        self.assertEqual(cmp["added_materials"], 10)
        self.assertTrue(any("CONTAINS_염이름매칭연결" in w for w in warns))   # 0 → 1,272
        self.assertTrue(any("code_map 원료 38개" in w for w in warns))
        self.assertFalse(any("CONTAINS_D코드연결" in w for w in warns))      # -200: 기준 미달
        self.assertEqual(R.compare(None, cur), ({"base": None}, []))

    def test_load_report_previous_key(self):
        R = self._load("load_report_t2", "de/scripts/pipeline/load_report.py")
        keys = ["gold/reports/2026-10-22/graph_load_local.json", "gold/reports/2026-12-31/graph_load_local.json",
                "gold/reports/2026-12-31/graph_load_aura.json", "gold/reports/2027-01-09/graph_load_local.json",
                "gold/reports/2026-12-31/graph_check_local.json"]
        self.assertEqual(R.previous_key(keys, "2027-01-09", "local"), keys[1])
        self.assertEqual(R.previous_key(keys, "2027-01-09", "aura"), keys[2])
        self.assertIsNone(R.previous_key(keys, "2026-10-22", "local"))

    def test_catalog_gap_ratio(self):
        try:
            D = self._load("diff_catalog_graph_t", "de/scripts/pipeline/diff_catalog_graph.py")
        except ImportError as e:
            self.skipTest(str(e))
        p = {"counts": {"ok": 95, "not_in_graph": 3, "no_ingredients": 2, "no_item_seq": 40}}
        self.assertAlmostEqual(D.gap_ratio(p), 0.05)
        self.assertEqual(D.gap_ratio({"counts": {}}), 0.0)

    def test_drug_classes_silver_payload(self):
        sys.path.insert(0, str(ROOT / "de" / "scripts" / "checks"))
        try:
            B = self._load("build_drug_classes_t", "de/scripts/checks/build_drug_classes.py")
        except ImportError as e:
            self.skipTest(str(e))
        out = B.silver_payload({"version": "v1", "generated_at": "t", "classes": [{"name": "항응고제"}]})
        self.assertEqual(out["count"], 1)
        self.assertEqual(out["items"][0]["name"], "항응고제")


if __name__ == "__main__":
    unittest.main()
