# 실행: 저장소 루트에서 `uvicorn backend.main:app --reload` 또는 `python run_local.py`

import logging
import os
from pathlib import Path
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from agents.config import load_project_env


PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_project_env()
# 로컬 기본 실행에는 Docker/Chroma 서버가 필요하지 않습니다.
os.environ.setdefault('USE_CHROMA', 'false')

from backend.api import diagnosis, user, medicines, pharmacies, interaction_graph, auth, chats
from agents.loader import load_symptoms
from backend.db import close_pool

def configure_app_logging() -> None:
    """앱 로거(pillmate.*)를 INFO부터 출력한다. 설정이 없으면 Python 기본값대로 WARNING 이상만 보여
    기동 시 'LLM 사용 가능' 같은 정상 상태가 로그에 남지 않았다 (#18)."""
    logger = logging.getLogger("pillmate")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s:     %(name)s - %(message)s"))
        logger.addHandler(handler)
    logger.setLevel(os.getenv("APP_LOG_LEVEL", "INFO").upper())
    logger.propagate = False


@asynccontextmanager
async def lifespan(app):
    # LLM 설정 점검: 쓸 수 없으면 모든 상담이 조용히 규칙 기반으로 동작하므로 기동 로그에 남긴다 (#18)
    from agents.llm_client import log_llm_startup_check
    configure_app_logging()
    app.state.LLM_STATUS = log_llm_startup_check()
    # E5 모델·약 이름 사전·DB 캐시를 백그라운드로 올린다. 첫 질문이 콜드 스타트를 기다리지 않게 (#90)
    from agents.integrations.warmup import start_background_warmup
    start_background_warmup()
    yield
    close_pool()
    try:   # 그래프 드라이버는 프로세스에서 함께 쓴다 (#90)
        from agents.integrations.de_import import load_de_module
        load_de_module("graph_tools").close_drivers()
    except Exception:
        pass


app = FastAPI(title="의약품 통합 헬스케어 서버", lifespan=lifespan)


@app.middleware('http')
async def private_response_headers(request, call_next):
    response = await call_next(request)
    if request.url.path.startswith(('/api/auth', '/api/users', '/api/chats', '/api/diagnosis', '/api/user/')):
        response.headers['Cache-Control'] = 'no-store'
    return response

# CORS 허용 (React 포트 통신용)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# RAG용 마스터 데이터를 서버 시작 시 로드
DATA_DIR = Path(os.getenv('DATA_DIR', PROJECT_ROOT / 'data'))
app.state.DRUGS = []   # #24-4: drugs.json 제거. 약 정보·판정은 Neo4j·PostgreSQL
app.state.SYMPTOMS = load_symptoms(DATA_DIR / "symptoms.json")


app.include_router(diagnosis.router)
app.include_router(auth.router)
app.include_router(chats.router)
app.include_router(user.router)
app.include_router(medicines.router)
app.include_router(pharmacies.router)
app.include_router(interaction_graph.router)

@app.get("/")
def read_root():
    return {"status": "running", "architecture": "Agentic-RAG Layered Architecture"}
