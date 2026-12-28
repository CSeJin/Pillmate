"""일상 증상 표현 인식 (#21 진단: sym-04~07이 증상으로 인식되지 않음)."""
import unittest

from agents.core.config import load_config
from agents.core.loader import load_symptoms
from agents.conversation.slot_extractor import canonical_symptom, extract_slots_from_message

SYMPTOMS = load_symptoms(load_config().data_dir / "symptoms.json")
NAMES = [s.name for s in SYMPTOMS]

CASES = {
    "오늘 아침부터 설사를 해요": "성인의 설사",       # sym-04
    "며칠째 변비가 있어요": "성인의 변비",             # sym-05
    "마른기침이 계속 나요": "마른기침",                # sym-06: 진해제 묶음 (#110)
    "운동하고 나서 허벅지 근육이 아파요": "사지 통증",  # sym-07
    "아이가 설사를 해요": "소아 설사",
    "우리 아기가 기침을 해요": "소아 기침",
    "어제부터 머리가 아파요": "두통",                  # 기존 인식 유지
    "목이 아파요": "목 통증",
}


class SymptomTermTests(unittest.TestCase):
    def test_rules_extraction(self):
        for text, expected in CASES.items():
            with self.subTest(text=text):
                self.assertEqual(extract_slots_from_message(text, [], SYMPTOMS).extracted_symptoms, [expected])

    def test_llm_terms_mapped_to_db_names(self):
        for term, expected in {"설사": "성인의 설사", "마른기침": "마른기침", "근육통": "사지 통증",
                               "두통": "두통", "성인의 변비": "성인의 변비"}.items():
            with self.subTest(term=term):
                self.assertEqual(canonical_symptom(term, NAMES), expected)
        self.assertEqual(canonical_symptom("설사", NAMES, "아이가 어제부터"), "소아 설사")
        self.assertEqual(canonical_symptom("멀미", NAMES), "멀미")   # 못 맞추면 그대로


if __name__ == "__main__":
    unittest.main()
