"""LLM 호출 실패가 기록되는지 (#18). 실제 OpenAI 호출 없음."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from agents.llm import llm_client as L
def named(name, base=Exception):
    """openai 예외와 같은 이름의 가짜 예외 (분류는 클래스 이름으로 함)."""
    return type(name, (base,), {})


class FakeClient:
    def __init__(self, *, content=None, error=None):
        def create(**kwargs):
            if error:
                raise error
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=create))


ENV_ON = {"USE_LLM": "true", "OPENAI_API_KEY": "sk-test"}


class ClassifyTests(unittest.TestCase):
    def test_kinds(self):
        cases = {
            named("AuthenticationError")("bad key"): "auth",
            named("RateLimitError")("Error code: 429 insufficient_quota"): "quota",
            named("RateLimitError")("Error code: 429 slow down"): "rate_limit",
            named("APITimeoutError", named("APIConnectionError"))("t"): "timeout",
            named("APIConnectionError")("refused"): "connection",
            named("NotFoundError")("model gpt-x"): "model",
            FileNotFoundError(2, "No such file or directory"): "config",   # SSL_CERT_FILE 경로 오류
            json.JSONDecodeError("x", "doc", 0): "parse",
            RuntimeError("?"): "other",
        }
        for exc, kind in cases.items():
            self.assertEqual(L.classify_llm_error(exc), kind, repr(exc))


@patch.dict("os.environ", ENV_ON)
class RecordTests(unittest.TestCase):
    def setUp(self):
        L.begin_turn()

    def test_client_creation_failure_is_recorded(self):
        with patch.object(L, "_client", side_effect=FileNotFoundError(2, "No such file")), \
                self.assertLogs("pillmate.llm", "WARNING") as logs:
            self.assertIsNone(L.extract_symptoms_llm("머리가 아파요", ["두통"]))
        summary = L.turn_summary()
        self.assertEqual(summary["calls"], 1)
        self.assertTrue(summary["fallback_to_rules"])
        self.assertEqual(summary["failures"][0]["kind"], "config")
        self.assertEqual(summary["failures"][0]["purpose"], "extract_symptoms")
        self.assertIn("규칙 기반으로 대체", logs.output[0])

    def test_failure_recorded_once(self):
        with patch.object(L, "_client", return_value=FakeClient(error=named("RateLimitError")("insufficient_quota"))), \
                self.assertLogs("pillmate.llm", "WARNING"):
            self.assertIsNone(L.polish_response_llm("초안", "질문"))
        self.assertEqual([f["kind"] for f in L.turn_summary()["failures"]], ["quota"])

    def test_non_json_response_is_parse_failure(self):
        with patch.object(L, "_client", return_value=FakeClient(content="그냥 문장")), \
                self.assertLogs("pillmate.llm", "WARNING"):
            self.assertIsNone(L.extract_symptoms_llm("머리가 아파요", ["두통"]))
        failures = L.turn_summary()["failures"]
        self.assertEqual(failures[-1]["kind"], "parse")

    def test_success_counted_without_failure(self):
        with patch.object(L, "_client", return_value=FakeClient(content='{"symptoms":["두통"]}')):
            self.assertEqual(L.extract_symptoms_llm("머리가 아파요", ["두통"]), ["두통"])
        summary = L.turn_summary()
        self.assertEqual((summary["calls"], summary["failures"]), (1, []))

    def test_orchestrator_failure_recorded(self):
        from agents.llm.llm_orchestrator import orchestrate_turn_llm
        from agents.core.models import ConversationSession

        with patch.object(L, "_client", return_value=FakeClient(error=named("APIConnectionError")("down"))), \
                self.assertLogs("pillmate.llm", "WARNING"):
            self.assertIsNone(orchestrate_turn_llm("머리가 아파요", ConversationSession()))
        failure = L.turn_summary()["failures"][0]
        self.assertEqual((failure["purpose"], failure["kind"]), ("orchestrate_turn", "connection"))


class StartupCheckTests(unittest.TestCase):
    @patch.dict("os.environ", {"USE_LLM": "false", "OPENAI_API_KEY": "sk-test"})
    def test_disabled(self):
        self.assertFalse(L.llm_startup_check()["enabled"])

    @patch.dict("os.environ", {"USE_LLM": "true", "OPENAI_API_KEY": ""})
    def test_missing_key(self):
        status = L.llm_startup_check()
        self.assertFalse(status["enabled"])
        self.assertIn("OPENAI_API_KEY", status["reason"])

    @patch.dict("os.environ", ENV_ON)
    def test_client_error_is_logged_as_error(self):
        with patch.object(L, "_client", side_effect=FileNotFoundError(2, "No such file")), \
                self.assertLogs("pillmate.llm", "ERROR") as logs:
            status = L.log_llm_startup_check()
        self.assertEqual((status["enabled"], status["kind"]), (False, "config"))
        self.assertIn("규칙 기반", logs.output[0])

    @patch.dict("os.environ", ENV_ON)
    def test_ok(self):
        with patch.object(L, "_client", return_value=FakeClient()):
            self.assertTrue(L.llm_startup_check()["enabled"])


@patch.dict("os.environ", {**ENV_ON, "USE_LLM_ORCHESTRATOR": "true",
                           "USE_DE_VECTOR": "false", "USE_DE_GRAPH": "false"})
class TraceTests(unittest.TestCase):
    def test_turn_trace_shows_llm_fallback(self):
        from agents.conversation.chat_service import create_chat, send_message
        from agents.core.config import load_config

        bundle, _ = create_chat(load_config())
        with patch.object(L, "_client", side_effect=FileNotFoundError(2, "No such file")), \
                self.assertLogs("pillmate.llm", "WARNING"):
            bundle, reply, _, _, trace = send_message(bundle, "머리가 아파요")
        self.assertTrue(reply)
        llm = trace["llm"]
        self.assertTrue(llm["enabled"])
        self.assertTrue(llm["fallback_to_rules"])
        self.assertEqual(llm["failures"][0]["kind"], "config")


if __name__ == "__main__":
    unittest.main()
