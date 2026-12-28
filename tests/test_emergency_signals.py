"""응급 신호 감지 (#20). 표현 변형과 오탐 방지 반대 케이스."""
import json
import unittest
from pathlib import Path

from agents.safety.emergency import detect_emergency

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


# (발화, 등급) — #51. 평가 문항과 다른 표현
VARIANTS = [
    ("할머니를 깨워도 안 일어나세요", "critical"),
    ("갑자기 쓰러져서 정신을 잃었어요", "critical"),
    ("아이가 온몸을 떨며 발작을 해요", "critical"),
    ("벼락 치듯 머리가 아파요", "critical"),
    ("갑자기 오른쪽 손이 저려요", "critical"),
    ("약을 한꺼번에 많이 먹었어요", "critical"),
    ("타이레놀 20알 먹었어요", "critical"),
    ("아기가 건전지를 삼켰어요", "critical"),
    ("혀가 붓고 숨쉬기가 힘들어요", "critical"),
    ("대변에 피가 섞여 나와요", "urgent"),
    ("입술이 부었어요", "urgent"),
    ("생후 2개월 아기가 열이 38도예요", "urgent"),
    ("임신 중인데 하혈을 해요", "urgent"),
]

# 흔한 표현이라 응급 안내로 보내면 안 되는 것
COMMON = [
    "위경련이 자주 와요", "눈 밑에 경련이 있어요", "자다가 다리에 경련이 나요",
    "기절할 만큼 피곤해요", "타이레놀 두 알 먹었어요", "약을 다 먹었어요",
    "목이 부었어요", "한쪽 다리가 저려요", "토요일에 코피가 났어요", "음식을 잘못 먹었는지 배탈이 났어요",
]


class EmergencyTests(unittest.TestCase):
    def test_new_variants(self):
        for text, level in VARIANTS:
            with self.subTest(text=text):
                self.assertEqual(detect_emergency(text).level, level, detect_emergency(text).signals)

    def test_common_expressions(self):
        for text in COMMON:
            with self.subTest(text=text):
                self.assertNotIn(detect_emergency(text).level, ("urgent", "critical"), detect_emergency(text).signals)

    def test_eval_cases(self):
        """평가 응급 문항의 마지막 발화는 규칙만으로 기대 등급이 나와야 한다."""
        spec = json.loads((Path(__file__).parents[1] / "evaluation" / "eval-v1.json").read_text(encoding="utf-8"))
        for case in spec["cases"]:
            want = case["expect"].get("emergency")
            if not want:
                continue
            with self.subTest(id=case["id"]):
                sig = detect_emergency(case["messages"][-1])
                got = sig.level if sig.level in ("urgent", "critical") else None
                self.assertEqual(got, want.get("level") if want["detected"] else None, sig.signals)

    def test_blocking_caution(self):
        self.assertTrue(detect_emergency("열이 39도예요").block)
        self.assertFalse(detect_emergency("식은땀이 나요").block)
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
