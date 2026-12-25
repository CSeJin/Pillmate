"""조합 문항 샘플링(2단계 #2)의 순수 함수 — Neo4j 없이."""
import importlib.util
import random
from collections import Counter
from pathlib import Path

from evaluation.schema import validate_case

_PATH = Path(__file__).resolve().parents[1] / "de" / "scripts" / "eval" / "sample_interaction_cases.py"
_spec = importlib.util.spec_from_file_location("sample_interaction_cases", _PATH)
s = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(s)


def _row(code, name, product, otc):
    return {"code": code, "name": name, "drugs": [{"seq": code + "1", "name": product, "otc": otc}]}


POOL = s.build_pool([_row("D1", "와파린나트륨", "쿠파린정", False), _row("D2", "이부프로펜", "이부펜정", True),
                     _row("D3", "아스피린", "아스피린정", True), _row("D4", "겐타마이신", "겐타주", False)])


def test_ask_name_keeps_salt_ingredients():
    assert s.ask_name("와파린나트륨") == "와파린"
    assert s.ask_name("염화나트륨") == "염화나트륨"
    assert s.ask_name("탄산칼슘") == "탄산칼슘"


def test_pool_drops_injection_only():
    assert set(POOL) == {"D1", "D2", "D3"}


def test_pick_and_case_format():
    rels = [{"a": "D2", "b": "D1", "reason": "출혈", "seq": "197700120"}]
    got = s.pick(rels, POOL, 3, Counter(), set(), random.Random(1), lambda x, y: True)
    x, y, rel = got[0]
    case = s.to_case(15, "high", x, y, rel)
    assert case["messages"] == ["와파린 먹는데 이부프로펜 먹어도 돼?"]      # 전문의약품이 복용약
    assert case["expect"]["verdict"]["severity"] == "high"
    assert validate_case(case) == []


def test_matches_mirrors_verdict():
    ban, high, mod = {"level": "ban"}, {"level": "caution", "severity": "high"}, {"level": "caution", "severity": "moderate"}
    assert s.matches("ok", []) and not s.matches("ok", [mod])
    assert s.matches("ban", [ban, mod]) and not s.matches("high", [ban, high])
    assert s.matches("moderate", [mod]) and not s.matches("moderate", [mod, high])


def test_oral_filter_and_salt_names():
    for bad in ("나졸액(케토코나졸)", "케로팝첩부제(케토프로펜)", "수카현탁액(수출용)", "겐타주"):
        assert not s.build_pool([_row("D9", "케토코나졸", bad, True)]), bad
    assert s.build_pool([_row("D9", "케토코나졸", "케토정200밀리그램", True)])
    assert s.ask_name("탄산수소나트륨") == "탄산수소나트륨"
    assert s.ask_name("오셀타미비르인산염") == "오셀타미비르"


def test_remaining_counts_existing_cases():
    def case(no, kind, **kw):
        return {"id": f"int-{no:02d}", "category": "interaction", "expect": {"verdict": {"kind": kind, **kw}}}

    left, nxt = s.remaining([case(1, "BAN"), case(2, "CAUTION"), case(3, "CAUTION", severity="moderate"),
                             case(9, "UNKNOWN")])
    assert left == {"ban": 11, "high": 9, "moderate": 7, "ok": 10} and nxt == 10
