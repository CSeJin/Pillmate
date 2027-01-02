"""엔진 프로세스가 질문 임베딩을 임베딩 전용 프로세스에 맡긴다 (#196).

엔진 프로세스마다 E5-large(약 2.3GB)를 올리면 메모리 3.7GB 서버는 엔진 1개(CHAT_MAX_WORKERS=1)밖에
못 띄운다. backend.services.embedder가 E5를 한 번만 올리고, 엔진은 이 클래스로 문장만 보낸다.

- 주소·인증키는 API 프로세스가 환경변수로 넘긴다 (엔진은 spawn 때 물려받음)
- SentenceTransformer.encode처럼 행마다 .tolist()가 되는 목록을 돌려준다 (vector_tools._embed가 그대로 씀, numpy 불필요)
- 임베딩 프로세스가 아직 모델을 올리는 중이면 연결될 때까지 기다리고, 끊기면 한 번 다시 연결한다
"""
from __future__ import annotations

import os
import sys
import threading
import time
from multiprocessing.connection import Client
from typing import List, Optional

ADDRESS_ENV = "PILLMATE_EMBED_ADDRESS"
AUTHKEY_ENV = "PILLMATE_EMBED_AUTHKEY"
FAMILY = "AF_PIPE" if sys.platform == "win32" else "AF_UNIX"
CONNECT_WAIT_S = float(os.getenv("EMBED_CONNECT_WAIT", "180"))   # 임베딩 프로세스의 모델 로드(약 30~45초)보다 길게
REPLY_WAIT_S = float(os.getenv("EMBED_REPLY_WAIT", "60"))


class Vector(list):
    """numpy 행처럼 .tolist()를 지원하는 벡터."""

    def tolist(self) -> List[float]:
        return list(self)


def configured() -> Optional["RemoteE5"]:
    address = os.getenv(ADDRESS_ENV)
    key = os.getenv(AUTHKEY_ENV)
    if not address or not key:
        return None
    return RemoteE5(address, bytes.fromhex(key))


class RemoteE5:
    def __init__(self, address: str, authkey: bytes, *, connect_wait: float = CONNECT_WAIT_S,
                 reply_wait: float = REPLY_WAIT_S) -> None:
        self.address = address
        self._authkey = authkey
        self._connect_wait = connect_wait
        self._reply_wait = reply_wait
        self._conn = None
        self._lock = threading.Lock()

    def _connect(self):
        if self._conn is not None:
            return self._conn
        deadline = time.monotonic() + self._connect_wait
        while True:
            try:
                self._conn = Client(self.address, family=FAMILY, authkey=self._authkey)
                return self._conn
            except (FileNotFoundError, ConnectionRefusedError, OSError):
                if time.monotonic() > deadline:
                    raise RuntimeError("임베딩 프로세스에 연결할 수 없습니다") from None
                time.sleep(0.5)

    def _drop(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except OSError:
                pass
        self._conn = None

    def encode(self, texts: List[str], normalize_embeddings: bool = True, **_ignored) -> List[Vector]:
        with self._lock:
            for attempt in (1, 2):
                conn = self._connect()
                try:
                    conn.send((list(texts), bool(normalize_embeddings)))
                    if not conn.poll(self._reply_wait):
                        self._drop()
                        raise RuntimeError(f"임베딩 응답이 {self._reply_wait:.0f}초 안에 오지 않았습니다")
                    status, payload = conn.recv()
                except (EOFError, OSError):
                    self._drop()          # 임베딩 프로세스가 다시 떴을 수 있다 → 한 번 다시 연결
                    if attempt == 2:
                        raise RuntimeError("임베딩 프로세스 연결이 끊겼습니다") from None
                    continue
                if status != "ok":
                    raise RuntimeError(f"임베딩 실패: {payload}")
                return [Vector(map(float, v)) for v in payload]

    def close(self) -> None:
        with self._lock:
            self._drop()
