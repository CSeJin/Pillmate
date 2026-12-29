"""약 확인 답변의 출처 제품 = 판정에 쓴 제품 (#146). 게보린·판콜·펜잘. DB 미접속."""
from unittest.mock import patch

from agents.core.config import load_config
from agents.integrations.graph_client import MockGraphClient
from agents.integrations.vector_client import MockVectorClient
from agents.conversation import service_agents as S

# find_drug 순서 (graph_tools.find_drug: 이름 일치 → 괄호·제형 뗀 이름 일치 → … → 이름 짧은 순)
FIND = {
    "게보린": [{"item_seq": "197900110", "name": "게보린정(수출명:GEWORINTAB)", "is_otc": True, "is_active": True},
               {"item_seq": "201908295", "name": "게보린소프트연질캡슐", "is_otc": True, "is_active": True}],
    "판콜": [{"item_seq": "198300001", "name": "판콜에이내복액", "is_otc": True, "is_active": True},
             {"item_seq": "198600002", "name": "판콜에스내복액", "is_otc": True, "is_active": True}],
    "펜잘": [{"item_seq": "199000003", "name": "펜잘큐정", "is_otc": True, "is_active": True},
             {"item_seq": "201500004", "name": "펜잘이알서방정", "is_otc": True, "is_active": True}],
}


def graph():
    return MockGraphClient(find_drug_fn=lambda q, limit: FIND.get(q, [])[:limit])


def test_de_products_keep_find_drug_order():
    with patch("agents.integrations.factory.create_graph_client", lambda cfg: graph()), \
            patch("agents.integrations.factory.create_vector_client", lambda cfg: MockVectorClient()):
        for name, rows in FIND.items():
            products = S._de_products(load_config(), name)
            assert products[0].drug_id == rows[0]["item_seq"], name    # 이름 길이로 다시 정렬하지 않음


def test_rx_or_inactive_still_go_last():
    rows = [{"item_seq": "1", "name": "게보린정(수출명:X)", "is_otc": True, "is_active": False},
            {"item_seq": "2", "name": "게보린소프트연질캡슐", "is_otc": True, "is_active": True}]
    with patch("agents.integrations.factory.create_graph_client",
               lambda cfg: MockGraphClient(find_drug_fn=lambda q, limit: rows)), \
            patch("agents.integrations.factory.create_vector_client", lambda cfg: MockVectorClient()):
        assert [p.drug_id for p in S._de_products(load_config(), "게보린")] == ["2", "1"]


def drug(seq, name):
    from agents.core.models import Drug
    return Drug(drug_id=seq, name_ko=name, name_en=None, ingredient=[], indications="", dosage="", warnings="",
                category=None, updated_date=None, combination_contraindication=[], parent_text="")


def test_cites_judged_product_not_catalog_first():
    """판정에 쓴 그래프 제품(게보린정)이 카탈로그 1순위(게보린소프트)와 달라도 출처는 판정 제품"""
    cur = [{"item_seq": "3", "name": "타이레놀정500밀리그람", "query": "타이레놀"}]
    for name, rows in FIND.items():
        judged = {"item_seq": rows[0]["item_seq"], "name": rows[0]["name"]}
        cited = S._cited_products(cur, judged, [drug(rows[1]["item_seq"], rows[1]["name"])])
        assert [(c["role"], c["item_seq"]) for c in cited] == [("current", "3"), ("target", rows[0]["item_seq"])], name


def test_without_graph_check_uses_catalog_first():
    """복용약·나이·임신 정보가 없어 그래프 판정을 안 했으면 카탈로그 1순위"""
    assert S._cited_products([], None, [drug("9", "게보린정")]) == [{"item_seq": "9", "name": "게보린정", "role": "target"}]
    assert S._cited_products([], None, []) == []
