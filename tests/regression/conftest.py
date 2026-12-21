"""실서버 회귀 테스트 실행 조건과 공용 fixture.

`live` 표시가 붙은 테스트는 로컬 재현 환경(Neo4j·pgvector)에 붙어 실제 상담 엔진을 돌린다.
CI에는 그래프 데이터가 없으므로 RUN_REGRESSION=1 일 때만 실행한다.

    make up-db
    RUN_REGRESSION=1 PILLMATE_ENV=local python -m pytest -q tests/regression -m live -rxX

판정 모드는 두 가지로 돌린다.
- rules: LLM 끔. 결과가 매번 같다 (항상 실행)
- llm  : LLM 켬. OPENAI_API_KEY가 있을 때만 실행 (실서버와 같은 조건)
"""
from __future__ import annotations

import os

import pytest

from tests.regression.safety_case import Verdict, verdict_from

MODES = {
    "rules": {"USE_LLM": "false", "USE_LLM_ORCHESTRATOR": "false"},
    "llm": {"USE_LLM": "true", "USE_LLM_ORCHESTRATOR": "true"},
}


def pytest_collection_modifyitems(config, items):
    if os.getenv("RUN_REGRESSION") == "1":
        return
    skip = pytest.mark.skip(reason="실서버 회귀 테스트: 로컬 재현 환경에서 RUN_REGRESSION=1 로 실행")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def _known_failures(request):
    """테스트 모듈의 KNOWN_FAILURES 표로 '알려진 실패'를 (케이스, 모드)별로 표시한다.

    키: (매개변수 값 또는 테스트 함수 이름, 모드). 모드 자리에 "*"면 두 모드 모두.
    strict라서 고쳐지면 XPASS로 실패한다 → 그때 표에서 지운다.
    """
    table = getattr(request.module, "KNOWN_FAILURES", None)
    if not table:
        return
    callspec = getattr(request.node, "callspec", None)
    params = callspec.params if callspec else {}
    mode = params.get("mode")
    keys = [str(v) for k, v in params.items() if k != "mode"] + [request.node.originalname]
    for key in keys:
        reason = table.get((key, mode)) or table.get((key, "*"))
        if reason:
            request.applymarker(pytest.mark.xfail(strict=True, reason=reason))
            return


@pytest.fixture(scope="session")
def project_env():
    from agents.config import load_project_env

    load_project_env()


@pytest.fixture(params=list(MODES))
def mode(request, monkeypatch, project_env):
    if request.param == "llm" and not os.getenv("OPENAI_API_KEY"):
        pytest.skip("OPENAI_API_KEY 없음 → LLM 모드 생략")
    for key, value in MODES[request.param].items():
        monkeypatch.setenv(key, value)
    return request.param


@pytest.fixture(scope="session")
def ingredients_of(project_env):
    """drug_id → 성분 목록 (drugs.json → 없으면 Neo4j). 평가 실행기와 같은 조회."""
    from agents.config import load_config
    from agents.loader import load_drugs
    from evaluation.run import make_ingredient_lookup

    return make_ingredient_lookup({d.drug_id: d for d in load_drugs(load_config().data_dir / "drugs.json")})


@pytest.fixture
def ask(mode):
    """질문마다 새 대화를 열어 묻는다 (앞 대화의 알레르기·복용약 인식이 섞이지 않게)."""
    from agents.chat_service import create_chat, send_message
    from agents.config import load_config

    def _ask(*messages: str, profile_meds: list[tuple[str, str]] | None = None, follow_up: bool = False) -> Verdict:
        """profile_meds: 건강 프로필 복용약 [(품목기준코드, 제품명)]. follow_up: 증상 상담의 추가 질문에 이어 답하기.
        백엔드(backend/services/chats.create)가 상담을 시작할 때 넣는 방식과 같게 대화 상태에 넣는다."""
        bundle, _ = create_chat(load_config())
        if profile_meds:
            user_input = bundle.session.user_input
            user_input.current_drug_ids = [drug_id for drug_id, _ in profile_meds]
            user_input.current_drug_names = [name for _, name in profile_meds]
            bundle.session.confirmed_slots.add("current_meds")
        from evaluation.run import FOLLOW_UP, MAX_FOLLOW_UPS, is_terminal
        from evaluation.scoring import recommended

        reply, sources, trace = "", None, None
        queue, follow_ups = list(messages), 0
        while queue:
            bundle, reply, _, sources, trace = send_message(bundle, queue.pop(0))
            # 증상 상담은 추가 질문에 "없어요"로 이어 답한다 (평가 실행기와 같은 규칙)
            if follow_up and not queue and not is_terminal(sources, trace) and follow_ups < MAX_FOLLOW_UPS:
                queue.append(FOLLOW_UP)
                follow_ups += 1
        v = verdict_from(sources, reply)
        v.recommended = [{"drug_id": r.get("drug_id"), "drug_name": r.get("drug_name")} for r in recommended(trace)]
        return v

    return _ask
