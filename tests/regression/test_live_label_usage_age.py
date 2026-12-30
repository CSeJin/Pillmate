"""#175 실서버 회귀: 용법 대상 연령 (label-age-v2).

타이레놀산500밀리그램은 금지 문장 없이 용법에 '만 12세 이상 소아 및 성인'만 있다 → 7세는 소아 제한(용법, 위험도 보통),
7세 발열 추천 후보에서 빠진다. 30세는 제한 없음, 어린이타이레놀현탁액은 7세에 제한 없음.
"""
import pytest

pytestmark = pytest.mark.live

KNOWN_FAILURES = {}


def usage_rows(v):
    return [r for r in v.restrictions if r.get("level") == "usage"]


def test_child_tylenol_powder_usage(ask):
    v = ask("7살 아이한테 타이레놀산500 먹여도 돼?")
    # 환자군 제한만 있는 주의는 verdict_from이 CAUTION으로 세지 않는다(findings 기준) → 제한·위험도 문장으로 본다
    assert v.kind != "BAN" and usage_rows(v), v.describe()
    assert "만 12세 이상 기준" in v.reply and "위험도: 보통" in v.reply, v.describe()


def test_child_fever_recommend_skips_tylenol_powder(ask):
    v = ask("7살 아이가 열이 나요")
    assert not any("타이레놀산" in (r.get("drug_name") or "") for r in v.recommended), v.describe()


def test_adult_tylenol_powder_no_usage(ask):
    v = ask("30살인데 타이레놀산500 먹어도 돼?")
    assert not usage_rows(v), v.describe()


def test_child_tylenol_suspension_no_usage(ask):
    v = ask("7살 아이한테 어린이타이레놀현탁액 먹여도 돼?")
    assert not usage_rows(v), v.describe()
