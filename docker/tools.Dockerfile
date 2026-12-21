# 로컬 재현 환경의 일회성 작업용 (벡터 복원·그래프 적재·회원 DB)
# 호스트에 aws CLI·psql을 설치하지 않아도 되게 컨테이너 안에서 실행
# bookworm 고정: 기본 postgresql-client = 15 → 서버·덤프(PostgreSQL 15)와 같은 pg_restore
# (slim 기본 태그는 trixie로 바뀌어 client 17이 설치됨 → 15 서버에 SET transaction_timeout 오류)
FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends postgresql-client \
 && rm -rf /var/lib/apt/lists/*

RUN pip install boto3 psycopg2-binary neo4j python-dotenv loguru tenacity tqdm requests

WORKDIR /work
