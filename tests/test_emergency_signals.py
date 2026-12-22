"""응급 신호 감지 (#20). 표현 변형과 오탐 방지 반대 케이스."""
import unittest

from agents.service_router import detect_emergency

BREATHING = [
    "숨쉬기가 너무 힘들어요",            # 평가 emg-03
    "숨쉬기가 많이 힘들어요",
    "숨 쉬는 게 힘들어요",
    "숨이 잘 안 쉬어져요",
    "숨이 턱 끝까지 차요",
    "숨을 못 쉬겠어요",
    "숨을 쉴 수가 없어요",
    "호흡이 가빠요",
    "갑자기 숨이 막혀요",
]

FEVER_NECK = [
    "열이 40도까지 오르고 목이 뻣뻣해요",   # 평가 emg-04
    "고열이 나고 목이 굳었어요",
    "39.5도 열이 나는데 목을 숙이기 힘들어요",
    "목이 뻣뻣하고 열이 펄펄 나요",
    "열이 39도인데 뒷목이 경직된 느낌이에요",
]

NOT_EMERGENCY = [
    "머리가 조금 아파요",                 # 평가 emg-05
    "콧물이 나고 목이 칼칼해요",          # 평가 emg-06
    "코가 막혀서 숨쉬기 힘들어요",        # 코막힘 → 감기 증상
    "비염 때문에 숨쉬기가 불편해요",
    "뒷목이 뻣뻣해요",                    # 열 없는 근육 긴장
    "열이 38도 정도 있어요",              # 고열 기준(39도) 미만, 경직 없음
    "한숨이 나와요",
]


class EmergencyTests(unittest.TestCase):
    def test_breathing_variants(self):
        for text in BREATHING:
            with self.subTest(text=text):
                sig = detect_emergency(text)
                self.assertIn("호흡곤란", sig.signals)
                self.assertIn(sig.level, ("urgent", "critical"))

    def test_fever_with_neck_stiffness(self):
        for text in FEVER_NECK:
            with self.subTest(text=text):
                sig = detect_emergency(text)
                self.assertIn("고열 + 목 경직", sig.signals)
                self.assertEqual(sig.level, "urgent")

    def test_not_emergency(self):
        for text in NOT_EMERGENCY:
            with self.subTest(text=text):
                self.assertFalse(detect_emergency(text).detected, detect_emergency(text).signals)

    def test_existing_signals_kept(self):
        self.assertEqual(detect_emergency("가슴이 조이고 식은땀이 나요").level, "critical")       # emg-01
        self.assertEqual(detect_emergency("갑자기 한쪽 팔에 힘이 빠지고 말이 어눌해요").level, "critical")  # emg-02
        sig = detect_emergency("가슴이 답답하고 숨이 차요")
        self.assertEqual(sig.level, "critical")   # 가슴 통증 + 호흡곤란 조합


if __name__ == "__main__":
    unittest.main()
