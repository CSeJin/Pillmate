"""#162 실서버 회귀: 조건이 확인된 환자군 금지는 위험도 '금기', 조건을 모르면 금기 아님."""
import pytest

pytestmark = pytest.mark.live

KNOWN_FAILURES = {}


def group_ban(v, code_word):
    return [r for r in v.restrictions if r.get("level") == "ban" and code_word in (r.get("group") or "")]


def test_pregnant_ibuprofen_is_ban(ask):
    v = ask("임신 중인데 이부프로펜 먹어도 돼?")
    assert v.kind == "BAN" and group_ban(v, "임부"), v.describe()
    assert "임신 중에는 복용하지 않는 약입니다" in v.reply and "위험도: 금기" in v.reply, v.describe()


def test_age_unknown_tylenol_is_not_ban(ask):
    v = ask("타이레놀 먹어도 돼?")
    assert v.kind != "BAN", v.describe()


def test_elderly_caution_is_not_ban(ask):
    v = ask("72살인데 이부프로펜 먹어도 돼?")
    assert v.kind != "BAN", v.describe()
