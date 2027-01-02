"""질문 임베딩 전용 프로세스 (#196). E5-large를 API 컨테이너 안에서 한 번만 올린다.

chat_worker가 엔진 프로세스보다 먼저 띄우고, 주소·인증키를 환경변수(agents.integrations.remote_embed)로
엔진에 넘긴다. 엔진은 문장 목록을 보내고 정규화된 벡터를 받는다.
- 연결마다 스레드 하나, 모델 호출은 잠금으로 한 번에 하나 (CPU 2코어에서 동시에 돌려도 빨라지지 않음)
- 주소는 API 프로세스마다 고정이라 임베딩 프로세스가 죽어 다시 떠도 엔진은 같은 주소로 다시 연결한다
- 끄려면 CHAT_SHARED_EMBEDDER=false (엔진이 각자 E5를 올리던 방식)
"""
from __future__ import annotations

import logging
import multiprocessing
import os
import importlib
import secrets
import threading
from multiprocessing.connection import Listener, arbitrary_address

from agents.integrations.remote_embed import ADDRESS_ENV, AUTHKEY_ENV, FAMILY

log = logging.getLogger(__name__)
DEFAULT_LOADER = "agents.integrations.vector_client:_default_e5_model_loader"


def enabled() -> bool:
    """공유 임베딩을 쓸지: 켜져 있고, 엔진이 실제 벡터 검색(E5)을 할 때만."""
    if os.getenv("CHAT_SHARED_EMBEDDER", "true").lower() not in {"1", "true", "yes"}:
        return False
    try:
        from agents.core.config import load_config

        cfg = load_config()
        return bool(cfg.use_de_vector and not cfg.de_mock)
    except Exception:
        return False


def _handle(conn, model, lock) -> None:
    with conn:
        while True:
            try:
                texts, normalize = conn.recv()
            except (EOFError, OSError):
                return
            try:
                with lock:
                    vecs = model.encode(list(texts), normalize_embeddings=normalize)
                conn.send(("ok", [[float(x) for x in v] for v in vecs]))
            except Exception as exc:   # noqa: BLE001 — 한 요청 실패로 프로세스를 죽이지 않는다
                try:
                    conn.send(("error", f"{type(exc).__name__}: {exc}"))
                except OSError:
                    return


def _load(spec: str):
    module, _, name = spec.partition(":")
    return getattr(importlib.import_module(module), name)()


def _serve(address: str, authkey: bytes, ready, loader: str = DEFAULT_LOADER) -> None:
    model = _load(loader)
    model.encode(["query: 예열"], normalize_embeddings=True)
    lock = threading.Lock()
    if FAMILY == "AF_UNIX" and os.path.exists(address):
        os.unlink(address)          # 죽은 이전 프로세스가 남긴 소켓 파일
    with Listener(address, family=FAMILY, authkey=authkey) as listener:
        ready.set()
        log.info("임베딩 프로세스 준비: %s", address)
        while True:
            try:
                conn = listener.accept()
            except (OSError, EOFError, multiprocessing.AuthenticationError):
                continue
            threading.Thread(target=_handle, args=(conn, model, lock), daemon=True,
                             name="pillmate-embed-conn").start()


class EmbedServer:
    def __init__(self, loader: str | None = None) -> None:
        self.loader = loader or os.getenv("EMBED_MODEL_LOADER", DEFAULT_LOADER)   # 테스트는 가짜 모델
        self.address = arbitrary_address(FAMILY)
        self.authkey = secrets.token_bytes(32)
        self._ctx = multiprocessing.get_context("spawn")
        self.ready = None
        self.process = None

    def export_env(self) -> None:
        """뒤에 띄우는 엔진 프로세스가 물려받는다."""
        os.environ[ADDRESS_ENV] = self.address
        os.environ[AUTHKEY_ENV] = self.authkey.hex()

    def alive(self) -> bool:
        return self.process is not None and self.process.is_alive()

    def start(self) -> None:
        if self.alive():
            return
        self.ready = self._ctx.Event()
        saved = {k: os.environ.pop(k, None) for k in (ADDRESS_ENV, AUTHKEY_ENV)}   # 자기 자신에게 연결하지 않게
        try:
            self.process = self._ctx.Process(target=_serve, args=(self.address, self.authkey, self.ready, self.loader),
                                             daemon=True, name="pillmate-embedder")
            self.process.start()
        finally:
            for k, v in saved.items():
                if v is not None:
                    os.environ[k] = v
        self.export_env()

    def close(self) -> None:
        for k in (ADDRESS_ENV, AUTHKEY_ENV):
            if os.environ.get(k) in (self.address, self.authkey.hex()):
                os.environ.pop(k, None)
        if self.process is None:
            return
        if self.process.is_alive():
            self.process.terminate()
            self.process.join(timeout=5)
            if self.process.is_alive():
                self.process.kill()
                self.process.join()
        self.process.close()
        self.process = None
        if FAMILY == "AF_UNIX":
            try:
                os.unlink(self.address)
            except OSError:
                pass
