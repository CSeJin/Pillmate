"""그래프 드라이버 공유와 조회 캐시 (#90)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "de" / "scripts"))
import graph_tools as G  # noqa: E402


class FakeDriver:
    opened = 0

    def __init__(self):
        FakeDriver.opened += 1
        self.closed = False

    def close(self):
        self.closed = True


def _graph(monkeypatch, rows, **kw):
    monkeypatch.setattr(G.GraphDatabase, "driver", lambda uri, auth: FakeDriver())
    g = G.DrugGraph(uri="bolt://test", user="u", password="p", **kw)
    g.calls = []

    def run(query, **params):
        g.calls.append(query)
        return [dict(r) for r in rows]
    g._run = run
    return g


def test_driver_is_shared_and_close_keeps_it(monkeypatch):
    G._DRIVERS.clear(); G._CACHES.clear(); FakeDriver.opened = 0
    a = _graph(monkeypatch, [])
    a.close()
    b = _graph(monkeypatch, [])
    assert FakeDriver.opened == 1 and a.driver is b.driver and not b.driver.closed
    G.close_drivers()
    assert a.driver.closed and G._DRIVERS == {}


def test_find_and_status_are_cached_across_instances(monkeypatch):
    G._DRIVERS.clear(); G._CACHES.clear()
    rows = [{"item_seq": "1", "name": "게보린정", "is_otc": True, "is_active": True}]
    a = _graph(monkeypatch, rows)
    first = a.find_drug("게보린", limit=1)
    first[0]["name"] = "바뀐 이름"                     # 호출한 쪽이 고쳐도 캐시는 그대로
    b = _graph(monkeypatch, rows)
    assert b.find_drug("게보린", limit=1)[0]["name"] == "게보린정" and b.calls == []
    G.clear_caches()
    b.find_drug("게보린", limit=1)
    assert b.calls == [G.Q_FIND]
    G._DRIVERS.clear(); G._CACHES.clear()


def test_unshared_graph_opens_and_closes_its_own_driver(monkeypatch):
    G._DRIVERS.clear(); G._CACHES.clear()
    g = _graph(monkeypatch, [], shared=False)
    g.close()
    assert g.driver.closed and G._DRIVERS == {}


def test_timeout_goes_to_shared_driver_and_live_client_keeps_it(monkeypatch):
    """LiveGraphClient가 공유 드라이버를 닫고 새 드라이버를 만들던 것 → 경고 원인 (#196)"""
    G._DRIVERS.clear(); G._CACHES.clear(); FakeDriver.opened = 0
    seen = []

    def driver(uri, auth, **kw):
        seen.append(kw)
        return FakeDriver()
    monkeypatch.setattr(G.GraphDatabase, "driver", driver)
    monkeypatch.setenv("NEO4J_URI", "bolt://test")
    monkeypatch.setenv("NEO4J_CONNECT_TIMEOUT", "3")
    from agents.integrations import de_import
    from agents.integrations.graph_client import LiveGraphClient
    monkeypatch.setattr(de_import, "load_de_module", lambda name: G)
    a, b = LiveGraphClient(connection_timeout=3), LiveGraphClient(connection_timeout=3)
    assert a._ensure() and b._ensure()
    assert FakeDriver.opened == 1 and seen == [{"connection_timeout": 3.0}]
    assert a._graph.driver is b._graph.driver
    a.close()
    assert not b._graph.driver.closed
    G.close_drivers()
    assert FakeDriver.opened == 1 and G._DRIVERS == {}
