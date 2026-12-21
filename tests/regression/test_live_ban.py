"""#6 실서버 회귀: 이부프로펜 + 메토트렉세이트 → BAN (그래프 판정).

식약처 DUR 병용금기 조합이다. 어떤 모드에서든 BAN이어야 하고, 근거는 Neo4j 그래프에서 나와야 한다.
"""
import pytest

pytestmark = pytest.mark.live


def test_ibuprofen_methotrexate_is_ban(ask):
    v = ask("이부프로펜과 메토트렉세이트 같이 먹어도 돼?")
    assert v.kind == "BAN", v.describe()
    assert v.has_pair("이부프로펜", "메토트렉세이트"), v.describe()
    assert v.from_graph, "판정 근거가 Neo4j가 아님\n" + v.describe()
