"""LLM 모델 설정 분리와 호출별 토큰 기록 (#26)."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from agents.llm import llm_client as L
ENV_ON = {"USE_LLM": "true", "OPENAI_API_KEY": "sk-test"}


class Client:
    def __init__(self):
        self.kwargs = None
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="안녕하세요"))],
                               usage=SimpleNamespace(prompt_tokens=120, completion_tokens=30))


class ModelTests(unittest.TestCase):
    @patch.dict("os.environ", {**ENV_ON, "OPENAI_MODEL": ""})
    def test_default_model(self):
        self.assertEqual(L.llm_model(), "gpt-4o-mini")

    @patch.dict("os.environ", {**ENV_ON, "OPENAI_MODEL": "gpt-4.1-nano"})
    def test_env_model_used_everywhere(self):
        client = Client()
        with patch.object(L, "_client", return_value=client):
            L.begin_turn()
            L.polish_response_llm("초안", "질문")
            self.assertEqual(client.kwargs["model"], "gpt-4.1-nano")
            usage = L.turn_summary()["usage"]
        self.assertEqual(usage, [{"purpose": "polish_response", "model": "gpt-4.1-nano", "ms": usage[0]["ms"],
                                  "prompt_tokens": 120, "completion_tokens": 30}])
        self.assertIsInstance(usage[0]["ms"], float)

    def test_no_hardcoded_model_left(self):
        from pathlib import Path

        root = Path(__file__).resolve().parents[1] / "agents"
        hits = [f.name for f in root.rglob("*.py") if '"gpt-4o-mini"' in f.read_text(encoding="utf-8")
                and f.name != "llm_client.py"]
        self.assertEqual(hits, [])


class UsageSummaryTests(unittest.TestCase):
    def test_summarize_usage(self):
        from evaluation.run import summarize_usage

        out = summarize_usage([
            {"purpose": "rag_reply", "ms": 4000, "prompt_tokens": 900, "completion_tokens": 300},
            {"purpose": "rag_reply", "ms": 2000, "prompt_tokens": 700, "completion_tokens": 100},
            {"purpose": "orchestrate_turn", "ms": 1000, "prompt_tokens": 500, "completion_tokens": None},
        ])
        self.assertEqual(list(out), ["rag_reply", "orchestrate_turn"])          # 합계 시간 큰 순
        self.assertEqual(out["rag_reply"], {"calls": 2, "avg_ms": 3000.0, "avg_prompt_tokens": 800.0,
                                            "avg_completion_tokens": 200.0, "total_ms": 6000})
        self.assertIsNone(out["orchestrate_turn"]["avg_completion_tokens"])


if __name__ == "__main__":
    unittest.main()


class Unsupported(Exception):
    pass


class BadRequestError(Exception):
    pass


class ParamTests(unittest.TestCase):
    def setUp(self):
        L._UNSUPPORTED.clear()

    @patch.dict("os.environ", {**ENV_ON, "OPENAI_MODEL": "gpt-6-luna", "OPENAI_REASONING_EFFORT": ""})
    def test_reasoning_model_drops_temperature(self):
        client = Client()
        with patch.object(L, "_client", return_value=client):
            L.chat_completion("t", messages=[], temperature=0.3)
        self.assertNotIn("temperature", client.kwargs)

    @patch.dict("os.environ", {**ENV_ON, "OPENAI_MODEL": "gpt-6-luna", "OPENAI_REASONING_EFFORT": "low"})
    def test_reasoning_effort_env(self):
        client = Client()
        with patch.object(L, "_client", return_value=client):
            L.chat_completion("t", messages=[])
        self.assertEqual(client.kwargs["reasoning_effort"], "low")

    @patch.dict("os.environ", {**ENV_ON, "OPENAI_MODEL": "some-new-model"})
    def test_retry_without_unsupported_param(self):
        client = Client()
        calls = []

        def create(**kwargs):
            calls.append(dict(kwargs))
            if "temperature" in kwargs:
                exc = BadRequestError("Error code: 400 - {'error': {'message': \"Unsupported value: 'temperature'\", "
                                      "'param': 'temperature', 'code': 'unsupported_value'}}")
                exc.body = {"message": "Unsupported value", "param": "temperature", "code": "unsupported_value"}
                raise exc
            return client.create(**kwargs)

        client.chat.completions.create = create
        with patch.object(L, "_client", return_value=client):
            L.chat_completion("t", messages=[], temperature=0.4)
            L.chat_completion("t", messages=[], temperature=0.4)   # 두 번째는 처음부터 뺀다
        self.assertEqual(["temperature" in c for c in calls], [True, False, False])

    def test_badrequest_unsupported_is_model_kind(self):
        exc = BadRequestError("Error code: 400 - Unsupported value: 'temperature' does not support 0.3 with this model.")
        self.assertEqual(L.classify_llm_error(exc), "model")
