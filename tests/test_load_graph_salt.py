"""원료명 염을 떼고 DUR 성분에 연결 (#189: 로페라미드염산염 D000222가 DUR에서 빠져 로페라미드 D001496으로 합쳐짐)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "de" / "scripts"))
import load_graph as LG  # noqa: E402


def test_salt_bases():
    assert LG.salt_bases("로페라미드염산염") == ["로페라미드"]
    assert LG.salt_bases("염산로페라미드") == ["로페라미드"]
    assert LG.salt_bases("리도카인염산염일수화물") == ["리도카인염산염", "리도카인"]
    assert LG.salt_bases("나프록센나트륨") == []          # 양이온 염은 떼지 않음
    assert LG.salt_bases("염산염") == []


def _graph():
    g = LG.GraphData()
    g.add_ingredient("D001496", "로페라미드", "Loperamide", True)
    g.add_ingredient("D000982", "나프록센", "Naproxen", True)
    return g


def _product(seq, code, name):
    return [{"item_seq": seq, "name": "p", "is_otc": True}], [{"item_seq": seq, "ingr_code": code, "ingr_name_kor": name}]


def test_salt_name_links_to_base_dur_code():
    g = _graph()
    g.build_permit(*_product("1", "M222992", "로페라미드염산염"))
    assert ("1", "D001496") in g.contains
    assert g.stats["CONTAINS_염이름매칭연결"] == 1
    assert "로페라미드염산염" in g.ingredients["D001496"]["aliases"]   # 사전·라벨 연결용 별칭


def test_exact_name_and_code_map_win_over_salt():
    g = _graph()
    g.add_ingredient("D000975", "나프록센나트륨", "", True)
    g.build_permit(*_product("2", "M070724", "나프록센나트륨"))
    assert ("2", "D000975") in g.contains and ("2", "D000982") not in g.contains


def test_unknown_salt_stays_raw_code():
    g = _graph()
    g.build_permit(*_product("3", "M999", "없는성분염산염"))
    assert ("3", "D001496") not in g.contains


def test_salt_base_does_not_match_alias_of_other_ingredient():
    """'시트르산수화물' → '시트르산'이 시트르산칼륨의 별칭(code_map 원료명)에 붙으면 안 됨"""
    g = _graph()
    g.build_code_map([{"src_code": "M1", "dur_code": "D000100", "dur_name_kor": "시트르산칼륨", "src_name": "시트르산"}])
    g.build_permit(*_product("4", "M2", "시트르산수화물"))
    assert ("4", "D000100") not in g.contains
