"""서버 기동 예열 (#90): 단계가 실패해도 멈추지 않고, 끄면 스레드를 띄우지 않는다."""
from types import SimpleNamespace
from unittest.mock import patch

from agents.integrations import warmup


def test_disabled_by_env(monkeypatch):
    monkeypatch.setenv("WARMUP_ON_START", "false")
    assert warmup.start_background_warmup() is None


def test_failed_step_does_not_stop_warmup():
    cfg = SimpleNamespace(use_de_vector=True, use_de_graph=False, de_mock=False)
    with patch("agents.integrations.vector_client.get_shared_e5_model", side_effect=RuntimeError("no model")), \
            patch("agents.integrations.vector_client.LiveVectorClient") as client:
        took = warmup.warm_up(cfg)
    assert "lexicon" in took and "e5_model" not in took and "vector" in took
    client.return_value.search_drugs.assert_called_once()
    client.return_value.close.assert_called_once()
