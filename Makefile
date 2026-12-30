# Pillmate 로컬 재현 환경
# Windows: Git Bash 또는 `winget install GnuWin32.Make`. make 없이도 각 줄의 docker compose 명령을 그대로 실행하면 됩니다.
COMPOSE ?= docker compose
TOOLS   := $(COMPOSE) run --rm tools

.DEFAULT_GOAL := help
.PHONY: help bootstrap up up-db down ps logs restore graph app-db dev test test-db clean web

help:  ## 명령 목록
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  make %-10s %s\n", $$1, $$2}'

bootstrap: up-db restore graph app-db up  ## 처음 한 번: DB 기동 → 벡터 복원 → 그래프 적재 → 회원 DB → 백엔드

up:  ## 전체 기동 (백엔드 http://localhost:8000)
	$(COMPOSE) up -d --build

up-db:  ## PostgreSQL·Neo4j만 기동
	$(COMPOSE) up -d --wait postgres neo4j

down:  ## 중지 (데이터는 유지)
	$(COMPOSE) down

ps:  ## 상태
	$(COMPOSE) ps

logs:  ## 백엔드 로그
	$(COMPOSE) logs -f backend

restore:  ## S3 최신 벡터 덤프 → 로컬 pgvector (ARGS="--force" 등)
	$(TOOLS) python pipeline/restore_vector_local.py $(ARGS)

graph:  ## S3 최신 silver → 로컬 Neo4j 재적재 & 약 이름 사전 갱신
	$(TOOLS) python load_graph.py --reset --local
	$(TOOLS) python pipeline/export_drug_lexicon.py

app-db:  ## 로컬 회원 DB 생성·migration
	$(TOOLS) bash /work/docker/local/app-db.sh

dev:  ## 백엔드를 호스트에서 실행 (DB는 make up-db, 설정은 config/.env.local)
	PILLMATE_ENV=local python run_local.py

web:  ## DB + 백엔드(8001) + 웹(3000) 한 번에 띄우기 (Ctrl+C로 함께 종료)
	$(COMPOSE) up -d --wait postgres neo4j
	@[ -d web/node_modules ] || (cd web && npm install)
	@echo "백엔드 http://127.0.0.1:8001 · 웹 http://localhost:3000 (첫 질문 전 엔진 예열 약 1분)"
	@trap 'kill 0' INT TERM EXIT; \
	PILLMATE_ENV=local python run_local.py & \
	(cd web && npm run dev) & \
	wait

test:  ## 단위 테스트
	python -m pytest -q

TEST_DB_ENV := APP_DB_NAME=drug_app_test APP_DB_USER=app_test_runtime APP_DB_PASSWORD=app_test_local
test-db:  ## 회원 DB 통합 테스트 (로컬 drug_app_test, 운영 DB에는 실행되지 않음)
	$(TOOLS) env $(TEST_DB_ENV) bash /work/docker/local/app-db.sh
	RUN_MEMBER_DB_TESTS=1 APP_DB_HOST=localhost APP_DB_PORT=5432 APP_DB_SSLMODE=disable $(TEST_DB_ENV) python -m pytest -q tests/integration

clean:  ## 중지 + 로컬 DB·모델 캐시 볼륨 삭제 (복원부터 다시 해야 함)
	$(COMPOSE) down -v
