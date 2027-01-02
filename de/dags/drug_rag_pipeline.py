"""
drug_rag_pipeline — 수집 → ETL → 품질 검사 → 변경 감지 → 로컬 그래프 검증
=====
매주 일요일 02:00(KST) 정기 실행 (#192, SCHEDULE). 놓친 회차는 따라잡지 않음(catchup=False).
Airflow UI에서 ▶(Trigger DAG w/ config)로 수동 실행도 된다.

갱신 전략 (#192, docs/DATA.md 11-5)
  - DUR·허가정보·e약은요: 회차마다 새 RUN_DATE 폴더에 전체 수집 (Full Refresh)
  - 국가건강정보포털: 증분. 목록은 새로 받고, 직전 수집본에 있는 질환 페이지는 S3 복사, 새 질환만 크롤링.
    마지막 전체 크롤링이 28일 넘으면 전체 (ingestion/portal_incremental.py, portal_full=true면 항상 전체)

흐름
  collect (공공 API 4종 + 국가건강정보포털 크롤링)
    → etl (원천별 정제 → 문서 종류별 분리)
    → check_silver (직전 수집본과 비교) → compare_silver (건수 비교표 → gold/reports/<RUN_DATE>/silver_compare.md)
    → detect_changes (건수·내용 해시, 바뀐 원천이 없으면 아래 그래프·파생물 단계를 건너뜀 = ShortCircuit)
    → derive_silver: build_drug_classes (계열 사전 → silver/drug_classes) → label_interaction (라벨 병용 주의 → silver)
    → load_graph_local (한 번, 적재 통계 리포트·직전 대비 경고)
    → derive_graph: export_drug_lexicon · build_atc_inferred · build_herbal_ingredients (로컬 그래프 → data/*.json + silver/derived)
    → diff_catalog_graph (검색 대상 제품이 그래프에 있는지) → check_graph_local (로컬 Neo4j에서 판정 테스트)
    → next_steps (data/*.json git 변경 PR, Colab 임베딩 → drug_rag_publish 안내)
    → change_summary (신규·삭제 제품, 병용금기·병용 주의 간선 증감, 파생물 개수 → gold/reports/<RUN_DATE>/change_summary.md,
                      알림. 변경 없어 건너뛴 회차에도 실행)

알림 (#192): 태스크가 마지막 재시도까지 실패하면 on_failure_callback이 PILLMATE_ALERT_WEBHOOK(Slack·Discord 웹훅,
config/.env)으로 태스크·원인·로그·리포트 링크를 보낸다. 성공하면 change_summary가 요약을 보낸다. 웹훅이 없으면 로그만.

저장소 전체가 /opt/airflow/repo에 마운트되어 있어(#191) data/*.json 4개(drug_classes·drug_lexicon·atc_inferred·
herbal_ingredients)와 docs/ 점검 문서가 저장소에 바로 쓰인다. 바뀐 파일은 git 변경으로 남겨 PR로 반영한다.
점검(check_silver·export_drug_lexicon 이름 누락·diff_catalog_graph·check_graph)이 실패하면 DAG가 실패로 끝난다.

모든 태스크는 같은 RUN_DATE(S3 날짜 폴더)로 실행되므로, 실패한 태스크만 다시 실행(Clear)해도
수집기는 이미 저장한 페이지를 건너뛰고 이어서 진행합니다.

실행 옵션 (Trigger 화면의 JSON)
  run_date       : "" 이면 정기 실행은 예약 시각의 날짜, 수동 실행은 실행한 날(KST). 중간에 끊긴 회차를 이어 가려면 그 날짜를 넣기
  portal_full    : true면 포털을 증분이 아니라 전체 크롤링
  force_derive   : true면 변경이 없어도 그래프·파생물 단계 실행 (코드·규칙만 바꿨을 때는 from_derive 권장)
  skip_collect   : true면 수집을 건너뛰고 이미 있는 bronze로 ETL부터
  collect_dur_items : false면 DUR 품목정보(약 80만 건, 수 시간) 수집 생략 → 직전 수집본 사용
  crawl_portal   : false면 국가건강정보포털 크롤링 생략
  from_derive    : true면 수집·ETL·silver 검사를 건너뛰고 파생 단계(계열 사전 → 라벨 → 그래프 → data/*.json)부터.
                   계열 사전(build_drug_classes.py)이나 검수 기록(reviews.csv)만 바꿨을 때 (run_date는 그 silver 날짜)
  max_catalog_gap: 검색 대상 중 그래프에 없거나 성분 없는 제품 비율 상한
"""
import os
import subprocess
import sys
from datetime import datetime, timedelta

from airflow import DAG
from airflow.models.param import Param
from airflow.operators.bash import BashOperator
from airflow.operators.python import ShortCircuitOperator
from airflow.utils.task_group import TaskGroup

START_DATE = datetime(2026, 12, 27, 2, 0)   # 일요일 02:00 (Asia/Seoul, 시간대 없는 값은 기본 시간대)
SCHEDULE = "0 2 * * 0"      # 매주 일요일 02:00. 시간대는 AIRFLOW__CORE__DEFAULT_TIMEZONE=Asia/Seoul (compose)
# 정기 실행의 logical_date는 구간 시작(1주 전)이라 예약 시각인 data_interval_end를 쓴다. 수동 실행은 실행 시각.
# 둘 다 회차에 고정된 값이라 실패한 태스크만 다시 실행(Clear)해도 같은 폴더를 쓴다
RUN_DATE = ("{{ params.run_date if params.run_date else "
            "(data_interval_end if dag_run.run_type == 'scheduled' else logical_date)"
            ".in_timezone('Asia/Seoul').strftime('%Y-%m-%d') }}")
ENV = {"RUN_DATE": RUN_DATE}
UNCHANGED_EXIT = 99          # pipeline/detect_changes.py: 바뀐 원천 없음
CHECK_TASKS = {"check_silver", "derive_graph.export_drug_lexicon", "diff_catalog_graph", "check_graph_local"}


def run_date_of(context) -> str:
    """RUN_DATE 템플릿과 같은 값 (콜백용)"""
    if context["params"].get("run_date"):
        return context["params"]["run_date"]
    t = context["data_interval_end"] if context["dag_run"].run_type == "scheduled" else context["logical_date"]
    return t.in_timezone("Asia/Seoul").strftime("%Y-%m-%d")


def _notify():
    sys.path.insert(0, os.path.join(os.environ.get("SCRIPTS_DIR", ""), "pipeline"))
    import notify
    return notify


def failure_message(task_id: str, run_date: str, try_number, error, log_url: str, links: str) -> str:
    kind = "검증 실패" if task_id in CHECK_TASKS else "실패"
    return (f"❌ drug_rag_pipeline {run_date} {kind}: {task_id} (시도 {try_number})\n"
            f"원인: {str(error)[:300]}\n로그: {log_url}\n리포트: {links}")


def notify_failure(context):
    """마지막 재시도까지 실패한 태스크 알림 (재시도 중에는 부르지 않음)"""
    ti, rd = context["task_instance"], run_date_of(context)
    n = _notify()
    n.send(failure_message(ti.task_id, rd, ti.try_number, context.get("exception"), ti.log_url, n.report_links(rd)))


def detect_changes(run_date: str, **context) -> bool:
    """False면 뒤 그래프·파생물 단계를 건너뜀 (ShortCircuit)"""
    p = context["params"]
    if p.get("from_derive") or p.get("force_derive"):
        print("변경 감지 생략 (from_derive/force_derive) → 뒤 단계 진행")
        return True
    r = subprocess.run([sys.executable, "-u", "pipeline/detect_changes.py"], cwd=os.environ["SCRIPTS_DIR"],
                       env={**os.environ, "RUN_DATE": run_date}, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True)
    print(r.stdout)
    if r.returncode == UNCHANGED_EXIT:
        return False
    if r.returncode:
        from airflow.exceptions import AirflowException
        raise AirflowException(f"detect_changes.py 종료 코드 {r.returncode}")
    return True


def py(script: str, args: str = "") -> str:
    return f"cd \"$SCRIPTS_DIR\" && python -u {script} {args}".strip()


def skippable(cmd: str, flag: str, reason: str) -> str:
    """params[flag]가 false면 건너뛰고 성공 처리 (다음 단계는 직전 수집본을 사용)"""
    return (f"{{% if params.{flag} %}}{cmd}"
            f"{{% else %}}echo '건너뜀: {reason}'{{% endif %}}")


def collect_cmd(script: str, extra_flag: str | None = None, reason: str = "", args: str = "") -> str:
    cmd = py(script, args)
    if extra_flag:
        cmd = skippable(cmd, extra_flag, reason)
    return ("{% if params.skip_collect or params.from_derive %}echo '건너뜀: skip_collect/from_derive'{% else %}"
            + cmd + "{% endif %}")


def upstream(cmd: str) -> str:
    """from_derive=true면 건너뜀 (수집·ETL·silver 검사). 파생 단계는 이미 있는 silver를 씀"""
    return "{% if params.from_derive %}echo '건너뜀: from_derive'{% else %}" + cmd + "{% endif %}"


# 재시도 (#192): 일반 태스크 2회(5분→10분), 수집은 아래 collect에서 3회(10분→20분→40분, 공공 API 일시 오류·DNS 끊김)
# 점검(check_silver·export_drug_lexicon·diff_catalog_graph·check_graph_local)은 0회: 데이터 문제라 다시 돌려도 같음
default_args = {
    "owner": "de",
    "retries": 2,
    "retry_delay": timedelta(minutes=5),
    "retry_exponential_backoff": True,
    "max_retry_delay": timedelta(hours=1),
    "on_failure_callback": notify_failure,
}

with DAG(
    dag_id="drug_rag_pipeline",
    description="공공 API·포털 수집 → ETL → 품질 검사 → 로컬 그래프 검증",
    # 첫 구간 [2026-12-27 02:00, 2027-01-03 02:00) → 첫 정기 실행 2027-01-03 02:00 (RUN_DATE 2027-01-03).
    # 더 이른 날짜면 catchup=False여도 배포 즉시 지난 구간(12-20~12-27) 1회가 돌아 RUN_DATE 2026-12-27로 수집함
    start_date=START_DATE,
    schedule=SCHEDULE,
    catchup=False,
    max_active_runs=1,
    default_args=default_args,
    tags=["drug-rag", "de"],
    params={
        "run_date": Param("", type="string", description="S3 날짜 폴더 (YYYY-MM-DD). 비우면 실행한 날"),
        "skip_collect": Param(False, type="boolean", description="수집 생략, 이미 있는 bronze로 ETL부터"),
        "collect_dur_items": Param(True, type="boolean", description="DUR 품목정보 수집 (수 시간 소요)"),
        "crawl_portal": Param(True, type="boolean", description="국가건강정보포털 크롤링"),
        "from_derive": Param(False, type="boolean",
                             description="수집·ETL·silver 검사 생략, 계열 사전부터 (사전·검수 기록만 바꿨을 때)"),
        "portal_full": Param(False, type="boolean",
                             description="포털 전체 크롤링 (기본은 증분: 직전 수집본 복사 + 새 질환만, 28일마다 전체)"),
        "force_derive": Param(False, type="boolean",
                              description="변경 감지 결과와 상관없이 그래프·파생물 단계 실행"),
        "max_catalog_gap": Param(0.02, type="number",   # 2026-12-31 실측 0.65% (성분 없는 빈 캡슐 56개)
                                 description="검색 대상 중 그래프에 없거나 성분 없는 제품 비율 상한 (넘으면 diff_catalog_graph 실패)"),
    },
    doc_md=__doc__,
) as dag:

    # ── 1. 수집 (bronze) ─────────────────────────────────────
    with TaskGroup("collect", tooltip="공공 API 4종 + 포털 크롤링 → S3 bronze") as collect:
        common = dict(env=ENV, append_env=True, retries=3, retry_delay=timedelta(minutes=10))
        c_dur_items = BashOperator(
            task_id="dur_items", pool="public_api", priority_weight=10,
            execution_timeout=timedelta(hours=10),
            bash_command=collect_cmd("ingestion/collect_dur_api.py", "collect_dur_items", "collect_dur_items=false"),
            **common)
        c_permit = BashOperator(
            task_id="drug_permit", pool="public_api", priority_weight=5,
            execution_timeout=timedelta(hours=4),
            bash_command=collect_cmd("ingestion/collect_drug_permit_api.py"), **common)
        c_dur_ingr = BashOperator(
            task_id="dur_ingredient", pool="public_api",
            execution_timeout=timedelta(hours=2),
            bash_command=collect_cmd("ingestion/collect_dur_ingredient_api.py"), **common)
        c_public = BashOperator(
            task_id="public_drug", pool="public_api",
            execution_timeout=timedelta(hours=2),
            bash_command=collect_cmd("ingestion/collect_public_drug_api.py"), **common)
        c_portal = BashOperator(
            task_id="health_portal", pool="browser",
            execution_timeout=timedelta(hours=6),
            bash_command=collect_cmd("ingestion/crawl_health_portal.py", "crawl_portal", "crawl_portal=false",
                                     "{% if not params.portal_full %}--incremental{% endif %}"),
            **common)

    # ── 2. ETL (silver) ──────────────────────────────────────
    with TaskGroup("etl", tooltip="bronze → silver 정제, 문서 종류별 분리") as etl:
        common = dict(env=ENV, append_env=True, execution_timeout=timedelta(hours=3))
        e_public = BashOperator(task_id="public_drug", bash_command=py("etl/etl_public_drug.py"), **common)
        e_usage = BashOperator(task_id="usage_parse", bash_command=py("etl/etl_usage_parse.py"), **common)
        e_permit = BashOperator(task_id="drug_permit", bash_command=py("etl/etl_permit.py"), **common)
        e_dur_ingr = BashOperator(task_id="dur_ingredient", bash_command=py("etl/etl_dur_ingredient.py"), **common)
        e_dur_items = BashOperator(
            task_id="dur_items",
            bash_command=skippable(py("etl/etl_dur.py"), "collect_dur_items", "DUR 품목 수집 생략 → 직전 silver 사용"),
            **common)
        e_crawl = BashOperator(
            task_id="health_portal",
            bash_command=skippable(py("etl/etl_crawl.py"), "crawl_portal", "포털 크롤링 생략 → 직전 silver 사용"),
            **common)
        e_refine = BashOperator(task_id="refine_doctype",
                                bash_command=py("etl/etl_doctype_refine.py", "--target all"), **common)

        e_public >> e_usage >> e_refine
        e_crawl >> e_refine

    c_public >> e_public
    c_permit >> e_permit
    c_dur_ingr >> e_dur_ingr
    c_dur_items >> e_dur_items
    c_portal >> e_crawl

    # ── 3. 품질 검사 ─────────────────────────────────────────
    check_silver = BashOperator(
        task_id="check_silver", env=ENV, append_env=True, retries=0,
        bash_command=py("pipeline/check_silver.py",
                        "--allow-stale '{% if not params.collect_dur_items %}dur_interactions,{% endif %}"
                        "{% if not params.crawl_portal %}symptoms/health_portal{% endif %}'"))

    compare_silver = BashOperator(
        task_id="compare_silver", env=ENV, append_env=True,
        bash_command=py("pipeline/compare_silver.py", "--upload"))

    detect = ShortCircuitOperator(
        task_id="detect_changes", python_callable=detect_changes, op_kwargs={"run_date": RUN_DATE},
        ignore_downstream_trigger_rules=False)   # 바로 뒤(derive_silver)만 건너뛰고, change_summary는 trigger_rule대로

    # ── 4. silver 파생물 (그래프 적재 입력) ──────────────────
    with TaskGroup("derive_silver", tooltip="계열 사전·라벨 병용 주의 → silver (그래프 적재 입력)") as derive_silver:
        common = dict(env=ENV, append_env=True, execution_timeout=timedelta(hours=2))
        d_classes = BashOperator(task_id="build_drug_classes",
                                 bash_command=py("checks/build_drug_classes.py", "--upload"), **common)
        d_label = BashOperator(
            task_id="label_interaction",
            bash_command=py("etl/etl_label_interaction.py",
                            "--min-support 3 --min-ratio 0.2 --review etl/reviews.csv --upload "
                            "--csv /tmp/label_interactions_review.csv"),   # 검수용 CSV는 저장소 밖에
            **common)
        d_classes >> d_label

    load_graph_local = BashOperator(
        task_id="load_graph_local", env=ENV, append_env=True,
        execution_timeout=timedelta(hours=2),
        bash_command=py("load_graph.py", "--reset --local"))

    # ── 5. 그래프 파생물 (서비스가 읽는 data/*.json) ─────────
    with TaskGroup("derive_graph", tooltip="로컬 그래프 → data/*.json + silver/derived") as derive_graph:
        common = dict(env=ENV, append_env=True, execution_timeout=timedelta(minutes=30))
        BashOperator(task_id="export_drug_lexicon", retries=0,       # 평가셋 이름 누락이면 exit 1
                     bash_command=py("pipeline/export_drug_lexicon.py", "--target local --upload"), **common)
        BashOperator(task_id="build_atc_inferred",
                     bash_command=py("checks/build_atc_inferred.py", "--target local --upload"), **common)
        BashOperator(task_id="build_herbal_ingredients",
                     bash_command=py("checks/build_herbal_ingredients.py", "--target local --upload"), **common)

    diff_catalog_graph = BashOperator(
        task_id="diff_catalog_graph", env=ENV, append_env=True, retries=0,
        bash_command=py("pipeline/diff_catalog_graph.py",
                        "--target local --products-only --max-gap-ratio {{ params.max_catalog_gap }} --upload"))

    check_graph_local = BashOperator(
        task_id="check_graph_local", env=ENV, append_env=True, retries=0,
        bash_command=py("pipeline/check_graph.py", "--target local"))

    next_steps = BashOperator(
        task_id="next_steps", env=ENV, append_env=True,
        bash_command=(
            "echo '================================================================'; "
            "echo \"✅ RUN_DATE=$RUN_DATE 수집·ETL·검증 완료 (보고서: s3://$S3_BUCKET/gold/reports/$RUN_DATE/)\"; "
            "echo '다음 단계'; "
            "echo '  0) 저장소 data/*.json·docs/ 변경 확인 → 브랜치·PR (git status)'; "
            "echo \"  1) Colab 임베딩: 셀 0 RUN_ID 새 값, ALL_DATES_GROUPS=set(), 덤프 → gold/pgvector_dump/<날짜>/\"; "
            "echo '  2) 로컬 복원 → eval/compare_v1_v2.py로 검색 품질 확인'; "
            "echo '  3) 팀원 공지 후 drug_rag_publish 실행 (dump_key, confirm=PUBLISH)'; "
            "echo '================================================================'"))

    change_summary = BashOperator(
        task_id="change_summary", env=ENV, append_env=True, retries=1,
        trigger_rule="none_failed",        # 변경 없어 그래프 단계를 건너뛴 회차에도 요약·알림
        bash_command=py("pipeline/change_summary.py", "--notify"))

    for t in [*etl.children.values(), check_silver, compare_silver]:
        t.bash_command = upstream(t.bash_command)

    etl >> check_silver >> [compare_silver, detect]
    detect >> derive_silver
    derive_silver >> load_graph_local >> derive_graph >> diff_catalog_graph >> check_graph_local >> next_steps
    [compare_silver, next_steps] >> change_summary
