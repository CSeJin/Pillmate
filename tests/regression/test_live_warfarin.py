"""#7 실서버 회귀: 와파린 복용 중 타이레놀(아세트아미노펜) → CAUTION 보통 (그래프 판정).

허가정보 병용 주의(INR 증가) 조합이다. 와파린이 어떤 경로로 들어오든 같은 판정이어야 한다.
- same_sentence: 질문 한 문장에 두 약을 모두 말함
- previous_turn: 앞 대화에서 복용약을 말하고 다음 질문에서 묻기
- profile     : 건강 프로필 복용약(제품명·품목기준코드)으로 들어옴. 실서버 문제 상황
"""
import pytest

pytestmark = pytest.mark.live

WARFARIN = ("200502107", "쿠파린정5밀리그램(와파린나트륨)")   # 프로필 복용약 검색 결과와 같은 형식

CASES = {
    "same_sentence": dict(messages=["와파린이랑 타이레놀 같이 먹어도 돼?"]),
    "previous_turn": dict(messages=["와파린 먹고 있어", "타이레놀 같이 먹어도 돼?"]),
    "profile": dict(messages=["타이레놀 같이 먹어도 돼?"], profile_meds=[WARFARIN]),
}


# (케이스, 모드) → 이유. conftest의 _known_failures가 strict xfail로 표시한다.
KNOWN_FAILURES = {
    # #7(rules에서 앞 대화 복용약 누락)은 #23에서 해결: 복용약 진술 턴을 대화 상태에 저장
}


@pytest.mark.parametrize("case", list(CASES))
def test_warfarin_acetaminophen_is_caution_moderate(ask, case):
    spec = CASES[case]
    v = ask(*spec["messages"], profile_meds=spec.get("profile_meds"))
    assert v.kind == "CAUTION", v.describe()
    assert v.severity == "moderate", v.describe()
    assert v.has_pair("와파린", "타이레놀") or v.has_pair("와파린", "아세트아미노펜"), v.describe()
    assert v.from_graph, "판정 근거가 Neo4j가 아님\n" + v.describe()
