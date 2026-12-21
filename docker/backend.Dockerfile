# Pillmate 백엔드 (FastAPI + 상담 에이전트)
# torch는 CPU 전용 휠(수백 MB)을 먼저 설치 → requirements.txt의 torch==버전 조건을 그대로 만족
# E5 임베딩 모델은 이미지에 넣지 않고 HF_HOME 볼륨에 첫 검색 때 받음
FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HOME=/models

WORKDIR /app

COPY requirements.txt .
RUN TORCH=$(grep -E '^torch==' requirements.txt | cut -d= -f3) \
 && pip install "torch==${TORCH}" --index-url https://download.pytorch.org/whl/cpu \
 && pip install -r requirements.txt

COPY backend backend
COPY agents agents
COPY de/scripts de/scripts
COPY data data
COPY run_local.py .

RUN useradd --create-home app \
 && mkdir -p /models /app/data/sessions \
 && chown -R app /models /app/data
USER app

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/', timeout=3)"
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
