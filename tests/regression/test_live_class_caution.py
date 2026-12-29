"""#143 실서버 회귀: 계열 경유 병용 주의와 기존 대표 조합.

- 와파린 복용자 + 아스피린 함유 일반약 → CAUTION (직접 관계가 있으면 직접, 없으면 계열 경유)
- SSRI(플루옥세틴) 복용자 + 트립탄(수마트립탄) → CAUTION. 수마트립탄 허가정보의 'SSRI' 계열 경고가 플루옥세틴(SSRI 소속)에 걸림
- 기존 대표 조합은 그대로: 이부프로펜+와파린 높음, 아세트아미노펜+와파린 보통(test_live_warfarin), 이부프로펜+메토트렉세이트 BAN(test_live_ban)
"""
import pytest

pytestmark = pytest.mark.live

KNOWN_FAILURES = {}


def test_warfarin_and_aspirin_otc_is_caution(ask):
    v = ask("와파린 먹는데 아스피린 먹어도 돼?")
    assert v.kind == "CAUTION", v.describe()
    assert v.has_pair("와파린", "아스피린"), v.describe()
    assert v.from_graph, v.describe()


def test_ssri_and_triptan_is_caution_via_class(ask):
    v = ask("플루옥세틴 먹는데 수마트립탄 먹어도 돼?")
    assert v.kind == "CAUTION", v.describe()
    assert v.from_graph, v.describe()
    via = [f for f in v.findings if f.get("type") in ("label_caution", "class_caution")]
    assert via, v.describe()
    if all(f.get("type") == "class_caution" for f in via):
        assert any("계열 경고" in (f.get("message") or "") for f in via), v.describe()


def test_ibuprofen_and_warfarin_stays_high_direct(ask):
    v = ask("와파린 먹는데 이부프로펜 먹어도 돼?")
    assert v.kind == "CAUTION" and v.severity == "high", v.describe()
    assert any(f.get("type") == "label_caution" for f in v.findings), v.describe()     # 직접 관계 우선
    assert not any(f.get("type") == "class_caution" and "이부프로펜" in " ".join(f.get("pair") or [])
                   for f in v.findings), v.describe()
