"""건강 프로필의 임신 여부·기저질환 (#171): API 검증, 상담 시작 때 엔진 conditions, 판정 규칙이 알아듣는 표현."""
import json
import re
from pathlib import Path

import pytest

from backend.api.user import ProfileUpdate
from backend.services.chats import PREGNANT_CONDITION, profile_conditions

ROOT = Path(__file__).resolve().parents[1]
BASE = dict(allergy_status='none', medication_status='none', version=1)
# 웹 프로필 화면의 기저질환 선택지(web/src/lib/profile.ts CONDITION_PRESETS)와 같아야 한다
PRESETS_WITH_RULE = {"간 질환": "liver", "위·십이지장 궤양": "ulcer"}


def test_defaults_keep_old_clients():
    body = ProfileUpdate(**BASE)
    assert (body.pregnancy_status, body.condition_status, body.conditions) == ('unknown', 'unknown', [])


@pytest.mark.parametrize("patch", [
    dict(condition_status='known'),                       # 있음인데 비어 있음
    dict(conditions=['간 질환']),                          # 항목이 있는데 상태가 모름
    dict(condition_status='known', conditions=['간 질환', ' 간 질환 ']),   # 중복
    dict(condition_status='known', conditions=['']),
    dict(gender='male', pregnancy_status='yes'),
])
def test_invalid(patch):
    with pytest.raises(ValueError):
        ProfileUpdate(**(BASE | patch))


def test_profile_to_engine_conditions():
    assert profile_conditions({'conditions': ['간 질환'], 'pregnancy_status': 'yes'}) == ['간 질환', PREGNANT_CONDITION]
    assert profile_conditions({'conditions': [], 'pregnancy_status': 'no'}) == []
    assert profile_conditions({}) == []          # 옛 프로필 행


def test_pregnant_condition_is_read_by_engine():
    from agents.conversation.service_agents import _PREGNANT_RE as check_re
    from agents.conversation.followup import _PREGNANT_RE as followup_re
    assert check_re.search(PREGNANT_CONDITION) and followup_re.search(PREGNANT_CONDITION)


def test_presets_match_safety_rules():
    rules = {r["id"]: re.compile(r["match"]) for r in json.loads(
        (ROOT / "data" / "safety_rules.json").read_text(encoding="utf-8"))["rules"] if r["field"] == "conditions"}
    for label, rule in PRESETS_WITH_RULE.items():
        assert rules[rule].search(label), label
    web = (ROOT / "web" / "src" / "lib" / "profile.ts").read_text(encoding="utf-8")
    for label in PRESETS_WITH_RULE:
        assert f'"{label}"' in web, label
