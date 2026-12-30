**본 프로젝트는 건국대학교 컴퓨터공학부 졸업프로젝트의 결과물을 고도화합니다.**

# Agentic-RAG · 증상 기반 일반의약품 복약 상담

사용자가 한국어로 증상을 설명하면, 대화를 통해 필요한 정보를 확인하고 의약품 데이터에서 일반의약품 후보와 주의사항을 찾아 안내하는 프로젝트입니다. 상담 에이전트, 회원·채팅 기능을 제공하는 FastAPI 백엔드, 의약품 검색과 상호작용 조회에 사용하는 데이터 파이프라인을 포함합니다.

## 상담 흐름

1. 사용자의 발화와 입력된 사용자 설정에서 증상, 복용 중인 약, 알레르기, 기저질환 등을 파악합니다. 판단에 필요한 정보가 부족하면 후속 질문을 합니다.
2. 응급 징후가 감지되면 진료 안내를 우선합니다. 일반의약품을 검토할 수 있는 경우에는 증상과 관련된 후보를 검색합니다.
3. 후보별로 병용금기와 주의 조건을 확인하고 관련도와 안전성을 반영해 순서를 조정합니다. 검토 결과에 따라 추천 여부와 그 이유를 안내합니다.
4. 주변 약국 조회 및 약물 상호작용 시각화 그래프 등의 부가기능도 상담에서 바로 진입 가능합니다.

## 저장소 구성

| 경로 | 역할 |
| --- | --- |
| [backend/](backend/) | FastAPI 웹 백엔드: `main.py`, `api/`(라우터), `services/`(로직), `repositories/`(데이터 접근), `db.py`(회원 DB 연결) |
| [agents/](agents/) | 대화 상태 관리, 추가 질문, 의약품 검색, 금기 확인, 응답 생성. `integrations/`가 DE 클라이언트를 불러옵니다 |
| [de/](de/) | 데이터 수집·정제·적재(`scripts/`), Airflow DAG(`dags/`), Docker(`docker/`), Colab 임베딩(`colab/`), 회원 DB 마이그레이션(`db/app/`) |
| [data/](data/) | 증상 데이터(`symptoms.json`), 약 이름 사전(`drug_lexicon.json`, Neo4j에서 export). 약 정보·판정 근거는 Neo4j·PostgreSQL |
| [tests/](tests/) | 단위 테스트(루트), `regression/`, `integration/`(실DB, 명시적으로 켤 때만), `manual/`(수동 실행 스크립트) |
| [web/](web/) | 새 프런트 (Next.js + TypeScript). 실행·배포는 `web/README.md` |
| [docs/](docs/) | 데이터 명세(`DATA.md`), 아키텍처 그림, 프론트 연동 문서, 폴더 구조(`STRUCTURE.md`) |
| [config/](config/) | 환경변수 템플릿 `.env.example`. 실제 값은 `config/.env` 하나에 둡니다 (git 제외) |
| [requirements/](requirements/) | 로컬·웹·테스트용 의존성. 루트 `requirements.txt`는 임베딩 모델까지 포함한 서버용입니다 |

## 로컬 실행

Docker로 PostgreSQL(pgvector)·Neo4j·백엔드를 한 번에 띄웁니다. 운영 서버(EC2·AuraDB)에 붙지 않습니다.

```bash
cp config/.env.example config/.env    # OpenAI·AWS 키 등 채우기 (DB 접속 정보는 compose가 로컬 값으로 덮어씀)
make bootstrap                        # 처음 한 번: DB 기동 → 벡터 복원 → 그래프 적재 → 회원 DB → 백엔드
curl http://localhost:8000/           # 백엔드 확인
```

| 명령 | 하는 일 |
| --- | --- |
| `make up` / `make down` | 전체 기동 / 중지 (데이터 유지) |
| `make up-db` + `make dev` | DB만 Docker로 띄우고 백엔드는 호스트에서 실행 (`config/.env.local.example` → `config/.env.local`) |
| `make web` | DB(Docker) + 백엔드(호스트, http://127.0.0.1:8001) + 웹(http://localhost:3000)을 한 번에. Ctrl+C로 함께 종료 |
| `make restore` | S3 `gold/pgvector_dump/` 최신 덤프 → 로컬 pgvector. 같은 덤프면 건너뜀, `ARGS=--force`로 다시 |
| `make graph` | S3 최신 silver → 로컬 Neo4j 재적재 |
| `make app-db` | 로컬 회원 DB(`drug_app`) 생성·migration |
| `make test` / `make test-db` | 단위 테스트 / 회원 DB 실DB 통합 테스트(`drug_app_test`) |
| `make clean` | 로컬 DB·모델 캐시 볼륨까지 삭제 |

- Windows에서 make가 없으면 Git Bash를 쓰거나, `Makefile`의 각 줄(`docker compose …`)을 그대로 실행하면 됩니다.
- 백엔드 이미지는 CPU 전용 torch를 쓰고, E5 임베딩 모델(약 2.2GB)은 첫 검색 때 받아 `model-cache` 볼륨에 보관합니다.
- Airflow 파이프라인(`de/docker`)과 포트가 겹치므로 둘 중 하나만 띄웁니다.
- Git Bash + conda(Windows)에서는 `SSL_CERT_FILE`이 없는 파일(`…/envs/<환경>/ssl/cacert.pem`)을 가리켜 OpenAI 호출이 실패하고, 엔진이 조용히 규칙 기반으로 넘어갈 수 있다. `conda env config vars set SSL_CERT_FILE="$(python -m certifi)"` 후 환경을 다시 활성화한다. 평가 실행기(`python -m evaluation.run`)는 LLM 호출이 0번이면 경고한다.
- Docker 없이 웹만 볼 때: `pip install -r requirements/test.txt` → `python run_local.py`
