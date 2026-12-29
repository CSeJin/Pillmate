"""#159 실서버 회귀: 브랜드 이름만 말하면 기본 제형, 특수 제형을 말하면 그 제형.

타이레놀8시간이알서방정은 DUR 특정연령대금기(소아 서방형) 제품이다. '타이레놀'만 말한 아이 질문에 서방정 금기가 붙으면 안 된다.
"""
import pytest

pytestmark = pytest.mark.live

KNOWN_FAILURES = {}


def target(v):
    return next((p["name"] for p in v.products if p.get("role") == "target"), "")


def pediatric_ban(v):
    return [r for r in v.restrictions if r.get("level") == "ban" and "소아" in (r.get("group") or "")]


def test_child_with_brand_name_uses_basic_form(ask):
    v = ask("7살 아이한테 타이레놀 먹여도 돼?")
    assert "서방" not in target(v) and "이알" not in target(v), v.describe()
    # 소아 금기가 붙어도 DUR 서방형 금기가 아니라 기본 제형 허가정보의 '12세 미만' 금기 (#160)
    assert all("제품 주의사항" in (r.get("source") or "") for r in pediatric_ban(v)), v.describe()


def test_child_with_extended_release_is_banned(ask):
    v = ask("7살 아이한테 타이레놀8시간이알서방정 먹여도 돼?")
    assert "서방" in target(v) and v.kind == "BAN", v.describe()     # 확인된 환자군 금지 → 금기 (#162)
    assert any("DUR" in (r.get("source") or "") for r in pediatric_ban(v)), v.describe()   # DUR이 허가정보보다 먼저
