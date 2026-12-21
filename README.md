**본 프로젝트는 건국대학교 컴퓨터공학부 졸업프로젝트의 결과물입니다.**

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
| [data/](data/) | 로컬 상담용 약·증상 데이터 (`drugs.json`은 판단 근거를 Neo4j로 일원화한 뒤 제거 예정) |
| [tests/](tests/) | 단위 테스트(루트), `regression/`, `integration/`(실DB, 명시적으로 켤 때만), `manual/`(수동 실행 스크립트) |
| [docs/](docs/) | 데이터 명세(`DATA.md`), 아키텍처 그림, 프론트 연동 문서, 폴더 구조(`STRUCTURE.md`) |
| [config/](config/) | 환경변수 템플릿 `.env.example`. 실제 값은 `config/.env` 하나에 둡니다 (git 제외) |
| [requirements/](requirements/) | 로컬·웹·테스트용 의존성. 루트 `requirements.txt`는 임베딩 모델까지 포함한 서버용입니다 |

## 로컬 실행

```bash
cp config/.env.example config/.env        # 값 채우기
pip install -r requirements/test.txt      # 웹 + 테스트 (임베딩 모델 제외)
python run_local.py                       # http://127.0.0.1:8001  (= uvicorn backend.main:app)
python -m pytest                          # 실DB 테스트는 RUN_MEMBER_DB_TESTS=1 일 때만
```
