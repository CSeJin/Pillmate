"""서버 기동 예열 (#90): 첫 질문이 E5 모델 로드(약 45s)·약 이름 사전 정렬·DB 캐시를 기다리지 않게 한다.

backend.main의 lifespan이 백그라운드 스레드로 부른다. 끄려면 WARMUP_ON_START=false.
예열이 끝나기 전에 온 질문은 모델 잠금(get_shared_e5_model)에서 기다렸다가 같은 모델을 쓴다.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Dict, Optional

logger = logging.getLogger(__name__)
WARMUP_QUERY = "머리가 아프고 열이 나요"


def warm_up(config=None) -> Dict[str, float]:
    """단계별 소요 시간(초). 실패한 단계는 건너뛰고 로그만 남긴다 (예열 실패로 기동이 멈추지 않게)."""
    from agents.core.config import load_config

    cfg = config or load_config()
    took: Dict[str, float] = {}

    def step(name, fn):
        t0 = time.perf_counter()
        try:
            fn()
            took[name] = round(time.perf_counter() - t0, 2)
        except Exception as exc:   # noqa: BLE001 — 예열은 실패해도 서비스는 뜬다
            logger.warning("예열 %s 실패: %s: %s", name, type(exc).__name__, exc)

    from agents.pipeline.drug_lexicon import ingredients_in_text
    step("lexicon", lambda: ingredients_in_text(WARMUP_QUERY))
    if cfg.use_de_vector and not cfg.de_mock:
        from agents.integrations.vector_client import LiveVectorClient, get_shared_e5_model

        step("e5_model", get_shared_e5_model)

        def vector():
            client = LiveVectorClient()
            try:
                client.search_drugs(WARMUP_QUERY, top_k=5)   # 임베딩·HNSW 페이지·품목코드 이름표를 올린다
                db = getattr(client, "_db", None)
                if db is not None and hasattr(db, "prewarm"):
                    logger.info("인덱스 미리 읽기: %s", db.prewarm())   # 효능·허가정보 검색 인덱스 (pg_prewarm)
            finally:
                client.close()
        step("vector", vector)
    if cfg.use_de_graph and not cfg.de_mock:
        from agents.integrations.graph_client import LiveGraphClient

        def graph():
            client = LiveGraphClient()
            try:
                client.find_drug("타이레놀", limit=1)
            finally:
                if hasattr(client, "close"):
                    client.close()
        step("graph", graph)
    logger.info("예열 완료: %s", took)
    return took


def start_background_warmup(config=None) -> Optional[threading.Thread]:
    if os.getenv("WARMUP_ON_START", "true").lower() not in {"1", "true", "yes"}:
        return None
    thread = threading.Thread(target=warm_up, args=(config,), name="pillmate-warmup", daemon=True)
    thread.start()
    return thread
