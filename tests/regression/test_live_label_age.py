"""#160 실서버 회귀: 허가정보 제품별 연령 금기.

타이레놀정500밀리그람 허가정보 '12세 미만의 소아는 이 약을 복용하지 마십시오' → 7세는 금기, 30세는 해당 없음.
같은 성분 어린이용 제품(어린이타이레놀현탁액)은 7세에 금기가 없다.
"""
import pytest

pytestmark = pytest.mark.live

KNOWN_FAILURES = {}


def label_ban(v):
    return [r for r in v.restrictions if "제품 주의사항" in (r.get("source") or "") and r.get("level") == "ban"]


def test_child_tylenol_label_ban(ask):
    v = ask("7살 아이한테 타이레놀 먹여도 돼?")
    # 환자군 제한(ban)은 DUR 특정연령대금기와 같이 위험도 '높음'으로 표시 (kind는 상호작용 findings로만 정해짐)
    assert label_ban(v), v.describe()
    assert "12세 미만은 복용하지" in v.reply and "위험도: 높음" in v.reply, v.describe()


def test_child_tylenol_suspension_no_ban(ask):
    v = ask("7살 아이한테 어린이타이레놀현탁액 먹여도 돼?")
    assert v.kind != "BAN" and not label_ban(v), v.describe()


def test_adult_tylenol_no_age_ban(ask):
    v = ask("30살인데 타이레놀 먹어도 돼?")
    assert not label_ban(v), v.describe()
