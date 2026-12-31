"""POST /api/diagnosis 응답 모델 (#166). 형식 설명은 docs/RESPONSE_SCHEMA.md.

- 값 집합(Literal)은 응답을 만드는 코드의 상수에서 가져와 둘이 어긋나지 않게 한다.
  집합 자체는 tests/test_response_schema.py가 고정한다.
- 모든 모델은 extra='allow': 문서에 없는 필드도 지우지 않고 그대로 보낸다 (하위 호환).
- 라우터는 response_model_exclude_unset=True로 응답에 없던 필드를 null로 채우지 않는다.
"""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from agents.conversation.response_payload import (
    CANDIDATE_RISK, CAUTION_CAUSES, EMERGENCY_LEVELS, EMERGENCY_SOURCES, RECOMMENDATION_STATUS, UNVERIFIED_SLOTS,
)
from agents.conversation.service_agents import RISK_LABEL
from agents.safety.interaction_graph import INTERACTION_FINDING_TYPES

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
RiskLabel = Literal[tuple(RISK_LABEL.values())]
RiskLevel = Literal["high", "moderate", "unknown", "low"]
GraphStatus = Literal["success", "failed", "warning", "skipped"]
FindingType = Literal[tuple(sorted(INTERACTION_FINDING_TYPES))]
Confidence = Literal["reviewed", "high", "medium", "low"]
RestrictionLevel = Literal["ban", "caution", "usage"]


class Loose(BaseModel):
    model_config = ConfigDict(extra="allow")


# ── 공통 ────────────────────────────────────────────────
class CitedProduct(Loose):
    item_seq: str
    name: str
    role: Optional[Literal["current", "target"]] = None


class ProductRef(Loose):
    item_seq: str
    name: str


# ── 약 확인 (data_sources.drug_check) ───────────────────
class Finding(Loose):
    pair: List[str]
    level: Literal["ban", "caution"]
    severity: Literal["high", "moderate"]
    type: Optional[FindingType] = None
    message: str = ""
    source: str = ""
    evidence_seq: Optional[str] = None
    evidence_product: Optional[str] = None
    effects: List[str] = []
    reviewed: Optional[bool] = None
    confidence: Optional[Confidence] = None
    ingredient: Optional[str] = None


class Restriction(Loose):
    group: Optional[str] = None
    code: Optional[str] = None
    level: Optional[RestrictionLevel] = None
    applies: Optional[bool] = None
    ingredient: Optional[str] = None
    message: str = ""
    source: str = ""
    message_full: Optional[str] = None     # 짧게 줄이기 전 DUR 사유 (이 제품 경로, #173)


class LabelEvidence(Loose):
    label: str
    text: str
    item_seq: Optional[str] = None
    product: Optional[str] = None


class RestrictionLine(Loose):
    """환자군·등급마다 합친 표시 문장 (#123 방식, 카드용 #168)"""
    group: Optional[str] = None
    code: Optional[str] = None
    level: Optional[RestrictionLevel] = None
    label: Optional[str] = None         # conditional_lines만: '65세 이상이라면' 등
    text: str
    source: str = ""


class DrugCheck(Loose):
    layout: Literal["verdict"]
    risk_level: RiskLevel
    risk_label: RiskLabel
    verdict_available: bool
    graph_status: GraphStatus
    target: str
    current: List[str] = []
    current_stated: List[str] = []
    drug_names: List[str] = []
    unrecognized: List[str] = []
    findings: List[Finding] = []
    restrictions: List[Restriction] = []
    conditional_restrictions: List[Restriction] = []
    evidence: List[LabelEvidence] = []
    cited_products: List[CitedProduct] = []
    products: List[ProductRef] = []
    interaction_only: bool = False
    # 카드용 템플릿 문장 (#168). content와 같은 문장
    verdict: Optional[str] = None
    notes: List[str] = []
    advice: List[str] = []
    restriction_lines: List[RestrictionLine] = []
    conditional_lines: List[RestrictionLine] = []


# ── 증상 추천 (data_sources.recommendation) ─────────────
class DiscussedOverlap(Loose):
    drug: str
    ingredients: List[str]


class Candidate(Loose):
    rank: int = Field(ge=1)
    item_seq: Optional[str] = None
    name: str
    ingredients: List[str] = []
    matched_symptoms: List[str] = []
    risk_level: Literal[CANDIDATE_RISK]
    caution_causes: List[Literal[CAUTION_CAUSES]] = []
    discussed_overlap: List[DiscussedOverlap] = []
    indications: Optional[str] = None   # 1순위만
    dosage: Optional[str] = None        # 1순위만
    warnings: Optional[str] = None      # 1순위만
    caution_notice: Optional[List[str]] = None   # 1순위가 medium·high일 때 주의 안내 (#120 템플릿)


class Recommendation(Loose):
    layout: Literal["recommendation"]
    status: Literal[RECOMMENDATION_STATUS]
    symptoms: List[str] = []
    candidates: List[Candidate] = []
    limit_notice: Optional[str] = None
    unverified_slots: List[Literal[UNVERIFIED_SLOTS]] = []
    unverified_notice: Optional[str] = None
    discussed_drugs: List[str] = []
    discussed_notice: Optional[str] = None
    replaced_drug: Optional[str] = None       # 앞에서 금기로 답한 약 (#173)
    replaced_notice: Optional[str] = None
    rule_notice: Optional[str] = None


# ── 응급 (data_sources.emergency) ───────────────────────
class Emergency(Loose):
    level: Optional[Literal[EMERGENCY_LEVELS]] = None
    action: Optional[str] = None
    signals: List[str] = []
    reasons: List[str] = []
    actions: List[str] = []
    drug_recommendation: Literal["blocked"]
    source: Literal[EMERGENCY_SOURCES]


# ── 약국·그래프 ─────────────────────────────────────────
class Navigation(Loose):
    target: Literal["pharmacy_page", "interaction_graph_page"]
    search_mode: Optional[Literal["current_location"]] = None
    drug_names: List[str] = []


class PharmacyItem(Loose):
    name: str
    distance_m: int
    address: Optional[str] = None
    phone: Optional[str] = None
    place_url: Optional[str] = None


class PharmacyAnchor(Loose):
    name: str
    address: Optional[str] = None
    lat: Optional[str | float] = None
    lng: Optional[str | float] = None


class PharmacySearch(Loose):
    provider: Literal["kakao_local"]
    anchor: PharmacyAnchor
    radius_m: int
    items: List[PharmacyItem] = []


class DataSources(Loose):
    retrieval: Optional[str] = None
    safety: Optional[str] = None
    notes: List[str] = []
    retrieval_hit_sources: List[str] = []
    safety_backends: List[str] = []
    drug_check: Optional[DrugCheck] = None
    recommendation: Optional[Recommendation] = None
    emergency: Optional[Emergency] = None
    navigation: Optional[Navigation] = None
    pharmacy_search: Optional[PharmacySearch] = None


# ── metadata.action (화면 이동, docs/RESPONSE_SCHEMA.md 「화면 이동」) ──
class ChatAction(Loose):
    kind: Literal["pharmacies", "interactions"]
    auto_navigate: bool = False
    query: Optional[str] = None
    auto_search: Optional[bool] = None
    search_mode: Optional[Literal["current_location", "query"]] = None
    fallback_query: Optional[str] = None
    view: Optional[Literal["graph"]] = None
    cited_products: List[CitedProduct] = []


class ProgressEvent(Loose):
    """답변을 만드는 동안의 진행 이벤트 (#168, agents/core/progress.py)"""
    type: Literal["stage", "step"]
    seq: int
    elapsed_ms: int
    stage: Optional[str] = None
    label: Optional[str] = None
    step_id: Optional[str] = None
    agent: Optional[str] = None
    status: Optional[str] = None
    summary: Optional[str] = None
    duration_ms: Optional[int] = None


class ChatReply(Loose):
    role: Literal["ai"]
    content: str = Field(description="마크다운 답변. 구조화 필드가 없는 응답도 이것만으로 보여 줄 수 있다")
    message_id: str
    user_message_id: str
    data_version: Optional[str] = Field(None, pattern=DATE_PATTERN, description="공개본 데이터 기준일. 모르면 null")
    data_sources: Optional[DataSources] = None
    action: Optional[ChatAction] = None
    debug_trace: Optional[str] = None
    reasoning_trace: Optional[Dict[str, Any]] = None
    details_omitted: Optional[bool] = None
    progress: Optional[List[ProgressEvent]] = None
