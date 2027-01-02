"""임베딩 전용 프로세스와 엔진 쪽 원격 임베딩 (#196)."""
import multiprocessing
import os

import pytest

from agents.integrations import remote_embed
from backend.services.embedder import EmbedServer

LOADER = "tests.fake_e5:load"


@pytest.fixture
def server(monkeypatch):
    for k in (remote_embed.ADDRESS_ENV, remote_embed.AUTHKEY_ENV):
        monkeypatch.delenv(k, raising=False)
    s = EmbedServer(loader=LOADER)
    s.start()
    assert s.ready.wait(60)
    yield s
    s.close()


def test_remote_encode_matches_model(server):
    remote = remote_embed.configured()           # start()가 환경변수를 넘긴다
    assert remote is not None and remote.address == server.address
    vecs = remote.encode(["query: 두통", "query: 열"], normalize_embeddings=True)
    from tests.fake_e5 import vec
    assert [v.tolist() for v in vecs] == [vec("query: 두통"), vec("query: 열")]   # vector_tools._embed가 쓰는 모양
    remote.close()


def test_model_error_is_reported_and_connection_stays(server):
    remote = remote_embed.configured()
    with pytest.raises(RuntimeError, match="boom"):
        remote.encode(["query: boom"])
    assert len(remote.encode(["query: 두통"])[0]) == 3
    remote.close()


def test_reconnects_after_embedder_restart(server):
    remote = remote_embed.configured()
    remote.encode(["query: 두통"])
    address = server.address
    server.process.kill(); server.process.join()
    server.start()                                # 같은 주소로 다시 뜬다
    assert server.address == address and server.ready.wait(60)
    assert len(remote.encode(["query: 열"])[0]) == 3
    remote.close()


def test_wrong_key_is_refused(server):
    bad = remote_embed.RemoteE5(server.address, b"x" * 32, connect_wait=1)
    with pytest.raises(Exception):
        bad.encode(["query: 두통"])


def test_close_removes_env_and_process(monkeypatch):
    for k in (remote_embed.ADDRESS_ENV, remote_embed.AUTHKEY_ENV):
        monkeypatch.delenv(k, raising=False)
    before = {p.pid for p in multiprocessing.active_children()}
    s = EmbedServer(loader=LOADER)
    s.start()
    s.close()
    assert remote_embed.configured() is None
    assert {p.pid for p in multiprocessing.active_children()} == before
    assert not os.path.exists(s.address)


def test_shared_model_uses_remote_when_configured(monkeypatch):
    from agents.integrations import vector_client as V
    V.reset_shared_e5_model_cache()
    monkeypatch.setenv(remote_embed.ADDRESS_ENV, "/tmp/nowhere.sock")
    monkeypatch.setenv(remote_embed.AUTHKEY_ENV, "00" * 32)
    try:
        assert isinstance(V.get_shared_e5_model(), remote_embed.RemoteE5)
    finally:
        V.reset_shared_e5_model_cache()


def test_embedder_only_for_live_vector(monkeypatch):
    from backend.services import embedder
    monkeypatch.setenv("USE_DE_VECTOR", "false")
    assert not embedder.enabled()
    monkeypatch.setenv("USE_DE_VECTOR", "true")
    monkeypatch.setenv("CHAT_SHARED_EMBEDDER", "false")
    assert not embedder.enabled()


def test_prestart_starts_embedder_and_all_engines(monkeypatch):
    """공유 임베딩이면 엔진을 CHAT_MAX_WORKERS개 모두 미리 띄우고, shutdown이 임베딩 프로세스까지 정리한다"""
    from backend.services import chat_worker as W
    monkeypatch.setenv("USE_DE_VECTOR", "true")
    monkeypatch.setenv("DE_MOCK", "false")
    monkeypatch.setenv("WARMUP_ON_START", "false")
    monkeypatch.setenv("EMBED_MODEL_LOADER", LOADER)
    for k in (remote_embed.ADDRESS_ENV, remote_embed.AUTHKEY_ENV):
        monkeypatch.delenv(k, raising=False)
    W.shutdown()
    before = {p.pid for p in multiprocessing.active_children()}
    try:
        W.prestart()
        assert W._embedder is not None and W._embedder.alive()
        assert len(W._idle) == W.MAX_WORKERS
        assert W._embedder.ready.wait(60)
        assert len(remote_embed.configured().encode(["query: 두통"])) == 1
    finally:
        W.shutdown()
    assert W._embedder is None and W._idle == []
    assert {p.pid for p in multiprocessing.active_children()} == before
    assert remote_embed.configured() is None
