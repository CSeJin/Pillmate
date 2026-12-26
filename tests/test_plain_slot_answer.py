"""대기 슬롯에 "없어요"로만 답한 턴은 LLM 턴 분석 없이 규칙 슬롯 흐름으로 간다 (#89)."""
import unittest
from unittest.mock import patch

from agents.config import load_config
from agents.conversation_agent import ConversationalAgent
from agents.integrations.mapping import resolve_current_item_seqs
from agents.llm_orchestrator import build_session_context
from agents.models import UserInput
from agents.models import ConversationPhase


def _session(agent, pending, phase=ConversationPhase.CLARIFYING):
    session = agent.create_session()
    session.user_input.symptoms = ["두통"]
    session.confirmed_slots.add("symptoms")
    session.pending_slot = pending
    session.phase = phase
    return session


class PlainSlotAnswerTests(unittest.TestCase):
    def setUp(self):
        self.agent = ConversationalAgent([], [], config=load_config())

    def test_negative_answer_skips_llm(self):
        for slot in ("current_meds", "allergies", "conditions"):
            for text in ("없어요", "아니요", "없습니다"):
                self.assertTrue(self.agent._is_plain_slot_answer(_session(self.agent, slot), text), (slot, text))

    def test_other_answers_use_llm(self):
        cases = [
            ("current_meds", "타이레놀 먹고 있어요"),
            ("allergies", "페니실린 알레르기 있어요"),
            ("current_meds", "없는데 열도 나요"),
            ("symptoms", "없어요"),
            (None, "없어요"),
        ]
        for slot, text in cases:
            self.assertFalse(self.agent._is_plain_slot_answer(_session(self.agent, slot), text), (slot, text))

    def test_follow_up_phase_uses_llm(self):
        session = _session(self.agent, "allergies", ConversationPhase.FOLLOW_UP)
        self.assertFalse(self.agent._is_plain_slot_answer(session, "없어요"))

    def test_turn_asks_next_slot_without_llm(self):
        session = _session(self.agent, "current_meds")
        with patch("agents.conversation_agent._use_llm_orchestrator", return_value=True), \
                patch("agents.conversation_agent.orchestrate_turn_llm", side_effect=AssertionError("LLM 호출됨")):
            response = self.agent.process_message(session, "없어요")
        self.assertIn("current_meds", session.confirmed_slots)
        self.assertEqual(session.pending_slot, "allergies")
        self.assertEqual(response.phase, ConversationPhase.CLARIFYING)

    def test_rag_reply_context_has_no_dialogue(self):
        session = _session(self.agent, None)
        self.assertIn("[최근 대화]", build_session_context(session))
        self.assertNotIn("[최근 대화]", build_session_context(session, dialogue=False))


class NoMedsPlaceholderTests(unittest.TestCase):
    def test_placeholder_is_not_looked_up(self):
        ui = UserInput(symptoms=["두통"], current_drug_ids=["없음"], current_drug_names=["없음"])
        seqs, _ = resolve_current_item_seqs(ui, [], find_drug_fn=lambda q: [{"item_seq": "999"}])
        self.assertEqual(seqs, [])

    def test_real_name_still_looked_up(self):
        ui = UserInput(symptoms=["두통"], current_drug_names=["없음", "와파린"])
        seqs, _ = resolve_current_item_seqs(ui, [], find_drug_fn=lambda q: [{"item_seq": "123"}])
        self.assertEqual(seqs, ["123"])


if __name__ == "__main__":
    unittest.main()
