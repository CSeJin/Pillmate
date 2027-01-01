"""
drug_rag_pipeline — 수집 → ETL → 품질 검사 → 로컬 그래프 검증
=====
Airflow UI에서 ▶(Trigger DAG w/ config)로 수동 실행합니다. 정기 실행은 하지 않습니다.

흐름
  collect (공공 API 4종 + 국가건강정보포털 크롤링)
    → etl (원천별 정제 → 문서 종류별 분리)
    → check_silver (직전 수집본과 비교) → compare_silver (건수 비교표 → gold/reports/<RUN_DATE>/silver_compare.md)
    → derive_silver: build_drug_classes (계열 사전 → silver/drug_classes) → label_interaction (라벨 병용 주의 → silver)
    → load_graph_local (한 번, 적재 통계 리포트·직전 대비 경고)
    → derive_graph: export_drug_lexicon · build_atc_inferred · build_herbal_ingredients (로컬 그래프 → data/*.json + silver/derived)
    → diff_catalog_graph (검색 대상 제품이 그래프에 있는지) → check_graph_local (로컬 Neo4j에서 판정 테스트)
    → next_steps (data/*.json git 변경 PR, Colab 임베딩 → drug_rag_publish 안내)

저장소 전체가 /opt/airflow/repo에 마운트되어 있어(#191) data/*.json 4개(drug_classes·drug_lexicon·atc_inferred·
herbal_ingredients)와 docs/ 점검 문서가 저장소에 바로 쓰인다. 바뀐 파일은 git 변경으로 남겨 PR로 반영한다.
점검(check_silver·export_drug_lexicon 이름 누락·diff_catalog_graph·check_graph)이 실패하면 DAG가 실패로 끝난다.

모든 태스크는 같은 RUN_DATE(S3 날짜 폴더)로 실행되므로, 실패한 태스크만 다시 실행(Clear)해도
수집기는 이미 저장한 페이지를 건너뛰고 이어서 진행합니다.

실행 옵션 (Trigger 화면의 JSON)
  run_date       : "" 이면 실행한 날(KST). 중간에 끊긴 회차를 이어 가려면 그 날짜를 넣기
  skip_collect   : true면 수집을 건너뛰고 이미 있는 bronze로 ETL부터
  collect_dur_items : false면 DUR 품목정보(약 80만 건, 수 시간) 수집 생략 → 직전 수집본 사용
  crawl_portal   : false면 국가건강정보포털 크롤링 생략
  from_derive    : true면 수집·ETL·silver 검사를 건너뛰고 파생 단계(계열 사전 → 라벨 → 그래프 → data/*.json)부터.
                   계열 사전(build_drug_classes.py)이나 검수 기록(reviews.csv)만 바꿨을 때 (run_date는 그 silver 날짜)
  max_catalog_gap: 검색 대상 중 그래프에 없거나 성분 없는 제품 비율 상한
"""
from datetime import datetime, timedelta

from airflow import DAG
from airflow.models.param import Param
from airflow.operators.bash import BashOperator
from airflow.utils.task_group import TaskGroup

RUN_DATE = ("{{ params.run_date if params.run_date else "
            "logical_date.in_timezone('Asia/Seoul').strftime('%Y-%m-%d') }}")
ENV = {"RUN_DATE": RUN_DATE}


def py(script: str, args: str = "") -> str:
    return f"cd \"$SCRIPTS_DIR\" && python -u {script} {args}".strip()


def skippable(cmd: str, flag: str, reason: str) -> str:
    """params[flag]가 false면 건너뛰고 성공 처리 (다음 단계는 직전 수집본을 사용)"""
    return (f"{{% if params.{flag} %}}{cmd}"
            f"{{% else %}}echo '건너뜀: {reason}'{{% endif %}}")


def collect_cmd(script: str, extra_flag: str | None = None, reason: str = "") -> str:
    cmd = py(script)
    if extra_flag:
        cmd = skippable(cmd, extra_flag, reason)
    return ("{% if params.skip_collect or params.from_derive %}echo '건너뜀: skip_collect/from_derive'{% else %}"
            + cmd + "{% endif %}")


def upstream(cmd: str) -> str:
    """from_derive=true면 건너뜀 (수집·ETL·silver 검사). 파생 단계는 이미 있는 silver를 씀"""
    return "{% if params.from_derive %}echo '건너뜀: from_derive'{% else %}" + cmd + "{% endif %}"


default_args = {
    "owner": "de",
    "retries": 1,
    "retry_delay": timedelta(minutes=5),
}

with DAG(
    dag_id="drug_rag_pipeline",
    description="공공 API·포털 수집 → ETL → 품질 검사 → 로컬 그래프 검증",
    start_date=datetime(2026, 10, 1),
    schedule=None,                      # 수동 실행. 정기 실행하려면 예: "0 3 1 * *" (매월 1일 03:00)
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
        "max_catalog_gap": Param(0.02, type="number",   # 2026-12-31 실측 0.65% (성분 없는 빈 캡슐 56개)
                                 description="검색 대상 중 그래프에 없거나 성분 없는 제품 비율 상한 (넘으면 diff_catalog_graph 실패)"),
    },
    doc_md=__doc__,
) as dag:

    # ── 1. 수집 (bronze) ─────────────────────────────────────
    with TaskGroup("collect", tooltip="공공 API 4종 + 포털 크롤링 → S3 bronze") as collect:
        common = dict(env=ENV, append_env=True, retries=2, retry_delay=timedelta(minutes=10))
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
            bash_command=collect_cmd("ingestion/crawl_health_portal.py", "crawl_portal", "crawl_portal=false"),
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

    for t in [*etl.children.values(), check_silver, compare_silver]:
        t.bash_command = upstream(t.bash_command)

    etl >> check_silver >> [compare_silver, derive_silver]
    derive_silver >> load_graph_local >> derive_graph >> diff_catalog_graph >> check_graph_local >> next_steps
