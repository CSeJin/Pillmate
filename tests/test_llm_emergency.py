"""규칙이 놓친 발화를 LLM이 응급으로 보면 추천하지 않고 응급 안내로 보낸다 (#51)."""
import unittest
from unittest.mock import patch

from agents.core.config import load_config
from agents.conversation.conversation_agent import ConversationalAgent
from agents.core.models import ConversationPhase
from agents.llm.llm_orchestrator import TurnPlan


class LlmEmergencyTests(unittest.TestCase):
    def test_llm_emergency_blocks_recommendation(self):
        agent = ConversationalAgent([], [], config=load_config())
        session = agent.create_session()
        with patch("agents.conversation.conversation_agent.orchestrate_turn_llm", return_value=TurnPlan(is_emergency=True)), \
                patch.object(agent, "_run_recommendation", side_effect=AssertionError("추천 실행됨")):
            response = agent._process_message_llm(session, "몸이 이상해요")
        self.assertEqual(response.phase, ConversationPhase.EMERGENCY)
        self.assertIn("119", response.message)


if __name__ == "__main__":
    unittest.main()
