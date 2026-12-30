"""
drug_rag_publish — 서비스 데이터 교체 (AuraDB 그래프 + 공용 벡터 서버)
=====
Colab 임베딩과 로컬 검색 품질 확인이 끝난 뒤, 팀원에게 공지하고 수동으로 실행합니다.
교체 중에는 그래프(수 분)와 벡터 검색(약 10분)이 중단됩니다.

실행 옵션 (Trigger 화면의 JSON)
  dump_key       : 교체할 벡터 DB 덤프 (S3 키). 비우면 S3 gold/pgvector_dump/ 아래 최신 덤프 (confirm_gate 로그에 남김)
  expected_total : 덤프 전체 조각 수 (Colab 11번 셀 합계). 0이면 최소 기준만 확인
  publish_graph  : AuraDB 교체 여부 (최신 silver로 load_graph.py --reset)
  publish_vector : 공용 벡터 서버 교체 여부
  dry_run        : true면 아무것도 바꾸지 않고 접속·덤프·현재 상태만 확인
  confirm        : 실제 교체하려면 "PUBLISH" 입력 (dry_run이면 필요 없음)

사전 준비 (최초 1회)
  - EC2 키 파일을 config/ec2.pem (저장소 루트) 으로 복사
  - config/.env 에 EC2_HOST=43.200.194.39 (EC2_USER 기본 ubuntu, EC2_PG_PORT 기본 5433)
  - EC2 보안 그룹 22번(SSH)에 Airflow가 도는 PC의 IP가 열려 있어야 함
"""
import os
import sys
from datetime import datetime, timedelta

from airflow import DAG
from airflow.exceptions import AirflowFailException
from airflow.models.param import Param
from airflow.operators.bash import BashOperator
from airflow.operators.python import PythonOperator

DUMP_KEY = "{{ ti.xcom_pull(task_ids='confirm_gate') }}"     # confirm_gate가 고른 덤프 키
ENV = {"RUN_DATE": "{{ ti.xcom_pull(task_ids='confirm_gate').split('/')[2] }}"}   # gold/pgvector_dump/<날짜>/… → 보고서 폴더


def py(script: str, args: str = "") -> str:
    return f"cd \"$SCRIPTS_DIR\" && python -u {script} {args}".strip()


def confirm_gate(**context):
    """옵션 확인 + 덤프 키 결정. 반환값(XCom)을 뒤 태스크가 dump_key·RUN_DATE로 쓴다."""
    p = context["params"]
    sys.path.insert(0, os.path.join(os.environ["SCRIPTS_DIR"], "pipeline"))
    from restore_vector_local import resolve_dump_key   # dump_key가 비면 S3 최신 (#166)
    try:
        dump_key = resolve_dump_key(p["dump_key"])
    except SystemExit as exc:   # S3에 덤프 없음
        raise AirflowFailException(str(exc)) from None
    parts = dump_key.split("/")
    if len(parts) != 4 or parts[0] != "gold" or parts[1] != "pgvector_dump" or not parts[3].endswith(".dump"):
        raise AirflowFailException("dump_key 형식: gold/pgvector_dump/YYYY-MM-DD/파일이름.dump")
    if not (p["publish_graph"] or p["publish_vector"]):
        raise AirflowFailException("publish_graph, publish_vector 중 하나는 true여야 합니다")
    if p["dry_run"]:
        print("dry_run: 교체 없이 확인만 합니다")
    elif p["confirm"] != "PUBLISH":
        raise AirflowFailException('실제 교체하려면 confirm에 "PUBLISH"를 입력하세요 (팀원 공지 후)')
    picked = "" if p["dump_key"].strip() else " (dump_key 비어 있음 → S3 최신)"
    print(f"대상: graph={p['publish_graph']} vector={p['publish_vector']} dump={dump_key}{picked}")
    return dump_key


with DAG(
    dag_id="drug_rag_publish",
    description="AuraDB 그래프 + 공용 벡터 서버(EC2) 교체 (수동)",
    start_date=datetime(2026, 10, 1),
    schedule=None,
    catchup=False,
    max_active_runs=1,
    default_args={"owner": "de", "retries": 0},
    tags=["drug-rag", "de", "publish"],
    params={
        "dump_key": Param("", type="string", description="비우면 S3 최신 덤프"),
        "expected_total": Param(0, type="integer", minimum=0),
        "publish_graph": Param(True, type="boolean"),
        "publish_vector": Param(True, type="boolean"),
        "dry_run": Param(True, type="boolean", description="기본은 확인만. 실제 교체는 false + confirm"),
        "confirm": Param("", type="string", description='실제 교체 시 "PUBLISH"'),
    },
    doc_md=__doc__,
) as dag:

    gate = PythonOperator(task_id="confirm_gate", python_callable=confirm_gate)

    # publish_*=false인 쪽은 exit 99 → BashOperator 기본 skip_on_exit_code(99)로 skipped 표시
    #   (load_graph_aura가 skipped면 check_graph_aura도 함께 skipped)
    # ── 그래프 (AuraDB) ──────────────────────────────────────
    load_graph_aura = BashOperator(
        task_id="load_graph_aura", env=ENV, append_env=True,
        execution_timeout=timedelta(hours=2),
        bash_command=("{% if params.publish_graph and not params.dry_run %}"
                      + py("load_graph.py", "--reset") +
                      "{% elif not params.publish_graph %}echo '건너뜀 (publish_graph=false)'; exit 99"
                      "{% else %}echo 'dry_run: AuraDB 교체 안 함 (check_graph_aura에서 현재 상태만 확인)'{% endif %}"))

    check_graph_aura = BashOperator(
        task_id="check_graph_aura", env=ENV, append_env=True,
        bash_command=("{% if params.publish_graph %}"
                      + py("pipeline/check_graph.py", "--target aura") +
                      "{% else %}echo '건너뜀 (publish_graph=false)'{% endif %}"))

    # ── 벡터 DB (EC2) ────────────────────────────────────────
    publish_vector = BashOperator(
        task_id="publish_vector", env=ENV, append_env=True,
        execution_timeout=timedelta(hours=3),
        bash_command=("{% if params.publish_vector %}"
                      + py("pipeline/publish_vector.py",
                           f"--dump-key '{DUMP_KEY}' --expected-total "
                           "{{ params.expected_total }}"
                           "{% if params.dry_run %} --dry-run{% endif %}") +
                      "{% else %}echo '건너뜀 (publish_vector=false)'; exit 99{% endif %}"))

    gate >> load_graph_aura >> check_graph_aura
    gate >> publish_vector
