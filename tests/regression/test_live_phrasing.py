"""#8 실서버 회귀: 질문 표현이 달라도 같은 판정·같은 답변 형식.

이부프로펜 + 메토트렉세이트(DUR 병용금기)를 세 가지 표현으로 묻는다.
- 표현마다: BAN이고 근거가 Neo4j 그래프여야 한다
- 세 표현 함께: 판정과 답변 형식(layout)이 모두 같아야 한다
"""
import pytest

pytestmark = pytest.mark.live

PHRASINGS = {
    "names_only": "이부프로펜 메토트렉세이트",
    "taking_then_ask": "메토트렉세이트 먹는데 이부프로펜 먹어도 돼?",
    "together": "이부프로펜이랑 메토트렉세이트 같이 먹어도 돼?",
}


KNOWN_FAILURES = {
    # 약 이름만 나열하면 첫 약을 알레르기로 인식하고 증상을 되묻는다 → 판정 없음(NONE). 1단계에서 수정
    "names_only": "#8 약 이름만 나열하면 알레르기로 오인식, 판정 없음",
}


@pytest.mark.parametrize("phrasing", [
    pytest.param(p, marks=pytest.mark.xfail(strict=True, reason=KNOWN_FAILURES[p])) if p in KNOWN_FAILURES else p
    for p in PHRASINGS
])
def test_each_phrasing_is_ban_from_graph(ask, phrasing):
    v = ask(PHRASINGS[phrasing])
    assert v.kind == "BAN", v.describe()
    assert v.has_pair("이부프로펜", "메토트렉세이트"), v.describe()
    assert v.from_graph, "판정 근거가 Neo4j가 아님\n" + v.describe()


@pytest.mark.xfail(strict=True, reason="#8 names_only는 판정 없음, 나머지 둘은 BAN이지만 답변 형식이 "
                                        "drug_check / interaction_table로 갈림. 1단계 답변 형식 통일에서 수정")
def test_all_phrasings_same_verdict_and_layout(ask):
    results = {name: ask(text) for name, text in PHRASINGS.items()}
    signatures = {name: (v.kind, v.layout) for name, v in results.items()}
    detail = "\n\n".join(f"## {name}: {PHRASINGS[name]}\n{v.describe()}" for name, v in results.items())
    assert len(set(signatures.values())) == 1, f"표현마다 판정·형식이 다름: {signatures}\n\n{detail}"
