"""추천 답변은 LLM이 첫머리 1~2문장만 쓰고 약 이름·용법·주의는 템플릿 초안 그대로 둔다 (#89)."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from agents.llm.llm_orchestrator import generate_rag_reply_llm
from agents.core.models import ConversationSession, ConversationTurn, UserInput

DRAFT = (
    "지금 말씀해 주신 **두통** 기준으로 일반의약품 후보를 살펴봤어요.\n\n"
    "**1순위로 타이레놀정500밀리그람** 을(를) 고려해 볼 수 있어요.\n"
    "**복용법** 1회 1~2정"
)


def _resp(text):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])


def _call(intro, draft=DRAFT):
    session = ConversationSession()
    session.turns.append(ConversationTurn(role="user", content="머리가 아파요"))
    result = SimpleNamespace(user_input=UserInput(symptoms=["두통"]))
    with patch("agents.llm.llm_orchestrator.is_llm_enabled", return_value=True), \
            patch("agents.llm.llm_orchestrator.chat_completion", return_value=_resp(intro)) as call:
        out = generate_rag_reply_llm("없어요", session, result, draft)
    return out, call


class RagReplyIntroTests(unittest.TestCase):
    def test_intro_replaces_template_first_line(self):
        out, call = _call("머리가 아파 불편하시겠어요. 두통 기준으로 후보를 살펴봤어요.")
        self.assertTrue(out.startswith("머리가 아파 불편하시겠어요."))
        self.assertNotIn("지금 말씀해 주신", out)
        self.assertIn("**1순위로 타이레놀정500밀리그람**", out)
        self.assertIn("**복용법** 1회 1~2정", out)
        self.assertEqual(call.call_args.kwargs["max_tokens"], 80)
        prompt = call.call_args.kwargs["messages"][1]["content"]
        self.assertNotIn("타이레놀", prompt)          # 초안은 LLM에 보내지 않는다
        self.assertIn("머리가 아파요", prompt)

    def test_intro_prepended_when_template_line_missing(self):
        out, _ = _call("불편하시겠어요.", draft="**1순위로 A** 을(를) 고려해 볼 수 있어요.")
        self.assertEqual(out, "불편하시겠어요.\n\n**1순위로 A** 을(를) 고려해 볼 수 있어요.")

    def test_long_output_keeps_first_two_sentences(self):
        out, _ = _call("두통으로 불편하시군요. 후보를 살펴봤어요. 진통제는 두통에 효과적입니다.\n\n1. 진통제: 도움\n복용 전에는 반드시 사용 설명서")
        self.assertTrue(out.startswith("두통으로 불편하시군요. 후보를 살펴봤어요.\n\n**1순위로"))
        self.assertNotIn("진통제", out)

    def test_cut_sentence_is_dropped(self):
        out, _ = _call("불편하시겠어요. 증상에 맞춰 일반의약품 후보를 살펴보고 복용 시 주의사항으로는")
        self.assertTrue(out.startswith("불편하시겠어요.\n\n**1순위로"))

    def test_empty_intro_returns_none(self):
        out, _ = _call("  ")
        self.assertIsNone(out)
        out, _ = _call("문장 끝이 없는 출력")
        self.assertIsNone(out)


if __name__ == "__main__":
    unittest.main()
