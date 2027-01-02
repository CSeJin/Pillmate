"""#191·#192 drug_rag_pipeline DAG: 단계 순서·명령·스케줄·변경 감지·알림 (Airflow 없이 가짜 모듈로 DAG 파일을 읽음)."""
import importlib.util
import sys
import types
import unittest
import unittest.mock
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


class ShortCircuitOperator(BashOperator):
    def __init__(self, task_id, python_callable=None, **kw):
        super().__init__(task_id, "", **kw)
        self.python_callable = python_callable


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
        DAG_KW.update(kw)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


TASKS: dict = {}
DAG_KW: dict = {}


def _load():
    EDGES.clear()
    TASKS.clear()
    fake = {
        "airflow": types.ModuleType("airflow"),
        "airflow.models": types.ModuleType("airflow.models"),
        "airflow.models.param": types.ModuleType("airflow.models.param"),
        "airflow.operators": types.ModuleType("airflow.operators"),
        "airflow.operators.bash": types.ModuleType("airflow.operators.bash"),
        "airflow.operators.python": types.ModuleType("airflow.operators.python"),
        "airflow.utils": types.ModuleType("airflow.utils"),
        "airflow.utils.task_group": types.ModuleType("airflow.utils.task_group"),
    }
    fake["airflow"].DAG = DAG
    fake["airflow.models.param"].Param = lambda default, **kw: default
    fake["airflow.operators.bash"].BashOperator = BashOperator
    fake["airflow.operators.python"].ShortCircuitOperator = ShortCircuitOperator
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
        for edge in [("etl", "check_silver"), ("check_silver", "compare_silver"), ("check_silver", "detect_changes"),
                     ("detect_changes", "derive_silver"), ("next_steps", "change_summary"),
                     ("compare_silver", "change_summary"),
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


    def test_schedule_and_retries(self):
        self.assertEqual(DAG_KW["schedule"], "0 2 * * 0")
        # 첫 구간 끝 = 2027-01-03 02:00(일). 지난 구간이 없어야 배포 즉시 실행되지 않음
        from datetime import datetime as _dt, timedelta as _td
        self.assertEqual(DAG_KW["start_date"], _dt(2026, 12, 27, 2, 0))
        self.assertEqual((DAG_KW["start_date"] + _td(days=7)).strftime("%Y-%m-%d %a"), "2027-01-03 Sun")
        self.assertFalse(DAG_KW["catchup"])
        d = DAG_KW["default_args"]
        self.assertEqual(d["retries"], 2)
        self.assertTrue(d["retry_exponential_backoff"])
        self.assertIs(d["on_failure_callback"], self.mod.notify_failure)
        self.assertEqual(self.tasks["collect.dur_items"].kw["retries"], 3)
        self.assertEqual(self.tasks["check_silver"].kw["retries"], 0)

    def test_run_date_scheduled_uses_interval_end(self):
        self.assertIn("data_interval_end if dag_run.run_type == 'scheduled' else logical_date", self.mod.RUN_DATE)

        class T:
            def __init__(self, s):
                self.s = s

            def in_timezone(self, tz):
                return self

            def strftime(self, f):
                return self.s
        run = types.SimpleNamespace(run_type="scheduled")
        ctx = {"params": {"run_date": ""}, "dag_run": run, "data_interval_end": T("2027-01-09"),
               "logical_date": T("2027-01-02")}
        self.assertEqual(self.mod.run_date_of(ctx), "2027-01-09")
        run.run_type = "manual"
        self.assertEqual(self.mod.run_date_of(ctx), "2027-01-02")
        ctx["params"]["run_date"] = "2026-12-31"
        self.assertEqual(self.mod.run_date_of(ctx), "2026-12-31")

    def test_portal_incremental_unless_full(self):
        cmd = self.tasks["collect.health_portal"].bash_command
        self.assertIn("{% if not params.portal_full %}--incremental{% endif %}", cmd)
        self.assertNotIn("--incremental", self.tasks["collect.drug_permit"].bash_command)   # 허가정보는 전체

    def test_change_summary_runs_when_skipped(self):
        t = self.tasks["change_summary"]
        self.assertEqual(t.kw["trigger_rule"], "none_failed")
        self.assertIn("change_summary.py --notify", t.bash_command)
        self.assertFalse(self.tasks["detect_changes"].kw["ignore_downstream_trigger_rules"])

    def test_detect_changes_bypass_and_exit_codes(self):
        import subprocess
        self.assertTrue(self.mod.detect_changes("2027-01-09", params={"from_derive": True}))
        self.assertTrue(self.mod.detect_changes("2027-01-09", params={"force_derive": True}))
        calls = []
        orig = subprocess.run
        try:
            for code, want in ((0, True), (99, False)):
                subprocess.run = lambda *a, code=code, **k: (calls.append(k["env"]["RUN_DATE"]),
                                                            types.SimpleNamespace(returncode=code, stdout=""))[1]
                with unittest.mock.patch.dict("os.environ", {"SCRIPTS_DIR": "/x"}):
                    self.assertEqual(self.mod.detect_changes("2027-01-09", params={}), want)
        finally:
            subprocess.run = orig
        self.assertEqual(calls, ["2027-01-09", "2027-01-09"])

    def test_failure_message(self):
        m = self.mod.failure_message("diff_catalog_graph", "2027-01-09", 1, RuntimeError("exit 1"),
                                     "http://localhost:8080/log", "s3://b/gold/reports/2027-01-09/")
        self.assertIn("검증 실패: diff_catalog_graph", m)
        self.assertIn("gold/reports/2027-01-09/", m)
        self.assertIn("실패: collect.dur_items", self.mod.failure_message("collect.dur_items", "d", 4, "e", "u", "l"))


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


    # ── #192 ──────────────────────────────────────────────
    def test_portal_plan(self):
        P = self._load("portal_incremental_t", "de/scripts/ingestion/portal_incremental.py")
        keys = ["bronze/crawl/health_portal/2026-12-31/SO_1.json", "bronze/crawl/health_portal/2027-01-09/SO_1.json",
                "bronze/crawl/health_portal/2027-01-16/SO_1.json"]
        dates = P.bronze_dates(keys)
        self.assertEqual(dates, ["2026-12-31", "2027-01-09", "2027-01-16"])
        # 리포트 없는 예전 수집본(2026-12-31, silver 있음)은 그 날짜가 전체 크롤링 날짜
        done = {"2026-12-31"}
        p = P.plan("2027-01-09", dates, {}, completed=done)
        self.assertEqual((p["mode"], p["base"], p["full_date"]), ("incremental", "2026-12-31", "2026-12-31"))
        # 중간에 멈춘 회차(bronze 일부만, 리포트·silver 없음)는 건너뜀
        p = P.plan("2027-01-17", dates, {}, completed=done)
        self.assertEqual((p["mode"], p["base"]), ("incremental", "2026-12-31"))
        self.assertEqual(P.plan("2027-01-09", dates, {})["mode"], "full")          # 끝난 회차 없음
        self.assertEqual(P.silver_dates(["silver/symptoms/health_portal/2026-12-31/batch_0000.json"]), ["2026-12-31"])
        # 2027-01-16이 끝나지 않은 회차(리포트 없음)면 리포트 있는 2027-01-09에서 복사
        reps = {"2027-01-09": {"full_date": "2026-12-31"}}
        p = P.plan("2027-01-23", dates, reps)
        self.assertEqual((p["mode"], p["base"], p["full_date"]), ("incremental", "2027-01-09", "2026-12-31"))
        p = P.plan("2027-01-30", dates, reps)          # 30일 ≥ 28일 → 전체
        self.assertEqual((p["mode"], p["base"], p["full_date"]), ("full", None, "2027-01-30"))
        self.assertEqual(P.plan("2026-12-31", dates, {}, completed=done)["mode"], "full")   # 직전 없음
        self.assertEqual(P.plan("2027-01-09", dates, {}, force_full=True, completed=done)["mode"], "full")
        self.assertEqual(P.base_key("bronze/crawl/health_portal/2027-01-09/SO_1.json", "2027-01-09", "2026-12-31"),
                         keys[0])

    def test_detect_changes_fingerprint(self):
        D = self._load("detect_changes_t", "de/scripts/pipeline/detect_changes.py")
        a = [{"items": [{"id": 1, "metadata": {"etl_at": "t1"}}, {"id": 2}]}]
        b = [{"items": [{"id": 2}]}, {"items": [{"id": 1, "metadata": {"etl_at": "t2"}}]}]   # 파일 나눔·순서·시각 다름
        c = [{"items": [{"id": 1, "metadata": {}}, {"id": 3}]}]
        fa, fb, fc = D.fingerprint(a), D.fingerprint(b), D.fingerprint(c)
        self.assertEqual(fa, fb)
        self.assertEqual(fa["count"], fc["count"])
        self.assertNotEqual(fa["sha256"], fc["sha256"])
        rows = [D.compare("x", "p", fa, fb, "2026-12-31"), D.compare("y", "q", None, fa, "2026-12-31")]
        self.assertEqual([r["status"] for r in rows], ["same", "stale"])
        self.assertFalse(D.decide(rows))
        rows.append(D.compare("z", "r", fc, fa, "2026-12-31"))
        self.assertEqual(rows[-1]["status"], "changed")
        self.assertTrue(D.decide(rows))
        self.assertEqual(D.compare("n", "s", fa, None, None)["status"], "new")

    def test_change_summary(self):
        C = self._load("change_summary_t", "de/scripts/pipeline/change_summary.py")
        def item(seq, otc=True, active=True):
            return {"metadata": {"item_seq": seq, "name": f"약{seq}", "is_otc": otc, "is_active": active}}
        prev = C.product_index([item("1"), item("2"), item("3", otc=False), item("4")])
        cur = C.product_index([item("1"), item("3", otc=False), item("4", active=False), item("5")])
        d = C.product_diff(prev, cur)
        self.assertEqual((d["added"], d["removed"], d["otc_added"], d["otc_removed"], d["cancelled"]), (1, 1, 1, 2, 1))
        self.assertEqual(d["examples"]["otc_removed"], ["약2", "약4"])
        self.assertEqual(C.count_fields({"version": 1, "classes": [1, 2], "_comment": "x", "items": {}}),
                         {"classes": 2, "items": 0})
        g = C.diff_counts({"CONTRAINDICATED_WITH": 10, "INTERACTS_CAUTION": 5},
                          {"CONTRAINDICATED_WITH": 12, "INTERACTS_CAUTION": 4}, C.GRAPH_KEYS)
        s = {"run_date": "2027-01-09", "changes": {"changed": True, "changed_sources": ["허가정보 제품"]},
             "product_base": "2026-12-31", "products": d, "graph_base": "2026-12-31", "graph": g,
             "load_warnings": ["code_map 원료 30개 사라짐"], "derived": {"atc_inferred": [("items", 306, 310)]}}
        md = C.render(s)
        self.assertIn("| 병용금기 간선 | 10 | 12 | +2 |", md)
        self.assertIn("| atc_inferred | items | 306 | 310 | +4 |", md)
        self.assertIn("적재 경고: code_map", md)
        self.assertEqual(C.headline(s), "변경 있음 · 일반약 +1/-2 · 병용금기 +2 · 병용 주의 -1")
        skipped = {"run_date": "2027-01-16", "changes": {"changed": False, "changed_sources": []}}
        self.assertIn("그래프·파생물·임베딩 건너뜀", C.render(skipped))
        self.assertEqual(C.headline(skipped), "변경 없음(그래프 단계 건너뜀)")
        self.assertEqual(C.previous_date(["2026-10-22", "2026-12-31", "2027-01-09"], "2027-01-09"), "2026-12-31")

    def test_notify_payload(self):
        N = self._load("notify_t", "de/scripts/pipeline/notify.py")
        self.assertEqual(N.payload("https://hooks.slack.com/services/x", "a"), {"text": "a"})
        self.assertEqual(N.payload("https://discord.com/api/webhooks/x", "a"), {"content": "a"})
        self.assertLessEqual(len(N.payload("https://hooks.slack.com/x", "가" * 5000)["text"]), N.MAX_LEN)
        self.assertFalse(N.send("x", url=""))          # 웹훅 없으면 보내지 않고 False
        with unittest.mock.patch.dict("os.environ", {"S3_BUCKET": "b", "AWS_DEFAULT_REGION": "ap-northeast-2"}):
            self.assertIn("s3://b/gold/reports/2027-01-09/", N.report_links("2027-01-09"))


if __name__ == "__main__":
    unittest.main()
