# 폴더 구조와 경계

2026-12-21 구조 개편 기준입니다. 이전 구조 설명(`Project.md`)과 구 DE 파이프라인(`database/`)은 git 기록에만 남아 있습니다.

```
Pillmate/
├── backend/                 # WEB (FastAPI)
│   ├── main.py              #   앱 진입점: uvicorn backend.main:app
│   ├── api/  services/  repositories/
│   └── db.py                #   회원 DB 연결 풀 (구 database/app_connection.py)
├── agents/                  # AI (상담 에이전트)
│   └── integrations/        #   DE 경계: de_import.py 가 de/scripts 의 graph_tools·vector_tools 를 불러옴
├── de/                      # DE
│   ├── scripts/             #   Airflow가 /opt/airflow/scripts 로 마운트하는 실행 루트
│   │   ├── utils_s3.py  graph_tools.py  vector_tools.py  load_graph.py   # 공용 모듈 (이름으로 import)
│   │   ├── ingestion/  etl/  pipeline/  eval/                             # DAG가 호출하는 단계
│   │   │                    #   pipeline/restore_vector_local.py: S3 덤프 → 로컬 pgvector (make restore)
│   │   └── checks/          #   수동 점검 스크립트 (DAG에서 호출하지 않음)
│   ├── dags/  docker/  colab/
│   └── db/app/              #   회원 DB 마이그레이션·운영 SQL
├── data/                    # symptoms.json, drug_lexicon.json (drugs.json은 제거, 테스트 고정 데이터는 tests/fixtures/)
├── tests/
│   ├── test_*.py            #   단위 테스트 (외부 접속 없음)
│   ├── regression/          #   0단계 회귀 테스트 위치
│   ├── integration/         #   실DB 필요 (RUN_MEMBER_DB_TESTS=1)
│   └── manual/              #   사람이 직접 돌리는 E2E 스크립트
├── docs/                    # DATA.md, architecture/, FRONTEND_ACTIONS.md, safety_rules_evidence.md(추천 제외 규칙 근거)
├── compose.yaml  Makefile   # 로컬 재현 환경 (postgres+pgvector, neo4j, backend, tools)
├── docker/                  # backend·tools Dockerfile, local/app-db.sh
├── config/.env.example      # 유일한 환경변수 템플릿 → config/.env  (.env.local.example: make dev용 로컬 접속 정보)
├── requirements/            # local / web-db / test  (서버용은 루트 requirements.txt)
├── pytest.ini
└── run_local.py
```

## 규칙

- **환경변수는 `config/.env` 하나.** 백엔드·에이전트는 `agents.config.load_project_env()`로, DE 스크립트는 저장소 루트 기준 `config/.env`를 직접 읽습니다. Airflow는 `docker compose --env-file ../../config/.env`와 `env_file`로 같은 파일을 받습니다. 루트 `.env`는 이전 위치 호환용으로만 읽습니다(config/.env가 우선).
- **AI → DE 접근은 `agents/integrations/`만.** `de/scripts/` 안의 파일을 직접 import하지 않습니다.
- **로컬 재현 환경은 운영 주소에 붙지 않습니다.** compose가 DB 접속 정보를 로컬 값으로 덮어쓰고, 복원 스크립트는 로컬 주소가 아니면 실행을 거부합니다.
- **비밀 파일**(`config/.env`, `config/ec2.pem`)과 **산출물**(`de/eval_results/`), **보고서·발표 원본**(`de/docs/`)은 커밋하지 않습니다.
- 새 점검 스크립트는 `de/scripts/checks/`, 새 회귀 테스트는 `tests/regression/`에 둡니다.

## 남은 정리 (해당 단계에서)

- 1단계: `drugs.json` 제거와 함께 `agents/`의 Chroma 관련 필드(`use_chroma`, `chroma_evidence` 등)와 규칙 기반 경로 정리, `agents/` 내부 하위 패키지 분리
- 3단계: `de/scripts`를 패키지로 만들어 `de_import.py`의 경로 로딩과 `sys.path` 조작 제거
- git 기록에 남은 대용량 파일(보고서·PDF 약 79MB)은 기록 재작성(force push)이 필요하므로 별도로 결정
