/** 컴포넌트 테스트용 답변. 모양은 docs/RESPONSE_SCHEMA.md 「7. 예시」(tests/response_examples.py)를 따른다 */
import type { DrugCheck, Emergency, Recommendation, ReplyView } from "@/lib/reply";

const WARFARIN = {
  item_seq: "198700001",
  name: "쿠파린정2밀리그램(와파린나트륨)",
  role: "current" as const,
};
const IBUPROFEN = {
  item_seq: "197700120",
  name: "부루펜정200밀리그램(이부프로펜)",
  role: "target" as const,
};

function drugCheck(over: Partial<DrugCheck>): DrugCheck {
  return {
    layout: "verdict",
    risk_level: "low",
    risk_label: "OK",
    verdict_available: true,
    graph_status: "success",
    target: "이부프로펜",
    current: ["와파린"],
    current_stated: ["와파린"],
    drug_names: ["와파린", "이부프로펜"],
    unrecognized: [],
    findings: [],
    restrictions: [],
    conditional_restrictions: [],
    evidence: [],
    cited_products: [WARFARIN, IBUPROFEN],
    products: [],
    interaction_only: true,
    notes: [],
    advice: [],
    restriction_lines: [],
    conditional_lines: [],
    ...over,
  };
}

/** 데모 시나리오: 70대 + 와파린 + 이부프로펜 */
export const HIGH = drugCheck({
  risk_level: "high",
  risk_label: "높음",
  verdict: "와파린과 이부프로펜을 함께 복용하면 출혈 위험이 커질 수 있습니다.",
  findings: [
    {
      pair: ["와파린나트륨", "이부프로펜"],
      level: "caution",
      severity: "high",
      type: "label_caution",
      message:
        "쿠마린계 항응혈제(와파린 등)와 병용투여 시 중증의 위장관계 출혈의 위험이 높아질 수 있다.",
      source: "식약처 의약품 제품 허가정보 사용상의 주의사항",
      effects: ["출혈"],
      reviewed: true,
      confidence: "reviewed",
    },
    {
      pair: ["와파린나트륨", "이부프로펜"],
      level: "caution",
      severity: "moderate",
      type: "class_caution",
      message: "항응고제와 병용 시 출혈 경향이 증가할 수 있다.",
      source: "식약처 허가정보 사용상의 주의사항 — 예시정 (계열 경고)",
      effects: [],
      confidence: "low",
    },
  ],
  restrictions: [
    {
      group: "노인",
      code: "ELDERLY",
      level: "caution",
      applies: true,
      message: "노인에게 주의가 필요한 성분입니다 (식약처 노인주의).",
      source: "식약처 DUR 성분정보",
    },
  ],
  restriction_lines: [
    {
      group: "노인",
      code: "ELDERLY",
      level: "caution",
      text: "이부프로펜은 노인에게 주의가 필요한 성분입니다 (식약처 노인주의).",
      source: "식약처 DUR 성분정보",
    },
  ],
  advice: [
    "와파린 처방 의사나 약사에게 함께 써도 되는 약을 먼저 확인하세요.",
    "이미 복용했다면 멍·잇몸 출혈·검은 변이 있는지 살피세요.",
  ],
  evidence: [
    {
      label: "고령자",
      text: "고령자는 신중히 투여한다.",
      item_seq: "199502575",
      product: "삼익이부프로펜정",
    },
  ],
});

export const BAN = drugCheck({
  risk_level: "high",
  risk_label: "금기",
  target: "타이레놀",
  current: [],
  drug_names: ["타이레놀"],
  verdict: "타이레놀은 7세에게는 복용하지 않는 약입니다.",
  restriction_lines: [
    {
      group: "소아",
      code: "PEDIATRIC",
      level: "ban",
      text: "이 제품 주의사항(식약처)에 12세 미만은 복용하지 않도록 적혀 있습니다.",
      source: "식약처 e약은요 (제품 주의사항)",
    },
  ],
  advice: ["타이레놀을 복용하지 말고, 나이에 맞는 어린이용 제품이 있는지 약사와 상의하세요."],
  cited_products: [
    { item_seq: "202106092", name: "타이레놀정500밀리그람(아세트아미노펜)", role: "target" },
  ],
});

export const MODERATE = drugCheck({
  risk_level: "moderate",
  risk_label: "보통",
  verdict: "게보린과 판콜을 함께 복용할 때 주의가 필요합니다.",
  findings: [
    {
      pair: ["게보린", "판콜"],
      level: "caution",
      severity: "moderate",
      type: "duplicate_ingredient",
      message: "게보린과 판콜에 카페인·아세트아미노펜이 중복됩니다.",
      source: "식약처 DUR 성분정보",
      effects: [],
      confidence: null,
    },
  ],
  conditional_lines: [
    {
      group: "노인",
      code: "ELDERLY",
      level: "caution",
      label: "65세 이상이라면",
      text: "아세트아미노펜은 노인에게 주의가 필요한 성분입니다.",
      source: "식약처 DUR 성분정보",
    },
  ],
  advice: ["게보린을 복용 중이라면 판콜을 함께 먹기 전에 의사·약사에게 알리고 상의하세요."],
});

export const UNKNOWN = drugCheck({
  risk_level: "unknown",
  risk_label: "확인 불가",
  verdict_available: false,
  graph_status: "failed",
  verdict: "와파린과 이부프로펜의 병용 여부를 확인하지 못했습니다.",
  notes: [
    "약물 상호작용 데이터(Graph DB)에 연결되지 않아 병용금기·병용 주의를 확인하지 못했습니다.",
  ],
  advice: ["함께 복용하기 전에 약사와 확인하세요."],
  cited_products: [],
});

export const RECOMMENDATION: Recommendation = {
  layout: "recommendation",
  status: "recommended",
  symptoms: ["두통"],
  candidates: [
    {
      rank: 1,
      item_seq: "199300758",
      name: "트라몰정160밀리그람(아세트아미노펜)",
      ingredients: ["아세트아미노펜"],
      matched_symptoms: ["두통"],
      risk_level: "medium",
      caution_causes: ["current_drug"],
      caution_notice: [
        "드시는 약(와파린)과(와) 함께 드실 때 주의가 필요해요(병용 주의). 복용 전 약사에게 확인해 주세요.",
      ],
      discussed_overlap: [],
      indications: "감기로 인한 발열 및 동통, 두통",
      dosage: "만 12세 이상 1회 2~3정",
      warnings: "매일 세잔 이상 정기적 음주자는 의사 또는 약사와 상의하십시오.",
    },
    {
      rank: 2,
      item_seq: "197700120",
      name: "부루펜정200밀리그램(이부프로펜)",
      ingredients: [],
      matched_symptoms: ["두통"],
      risk_level: "low",
      caution_causes: [],
      discussed_overlap: [{ drug: "게보린", ingredients: ["이부프로펜"] }],
    },
  ],
  limit_notice:
    "이 추천은 허가된 효능·효과에 해당 증상이 적혀 있는 약을 안내한 것으로, 가장 알맞은 약이라는 뜻은 아닙니다.",
  unverified_slots: ["allergies"],
  unverified_notice:
    "※ 알레르기를 확인하지 못한 채 찾은 결과예요. 알레르기가 있으면 복용 전에 약사에게 꼭 함께 말씀해 주세요.",
  discussed_drugs: [],
  discussed_notice: null,
  rule_notice: null,
};

export const EMERGENCY: Emergency = {
  level: "critical",
  action: "즉시 119에 연락",
  signals: ["가슴 통증·압박감", "호흡곤란"],
  reasons: ["가슴 통증·압박감: 심혈관 응급질환의 대표 증상"],
  actions: ["지금 바로 119에 전화하세요.", "직접 운전해서 병원에 가지 마세요."],
  drug_recommendation: "blocked",
  source: "router",
};

export const reply = (over: Partial<ReplyView>): ReplyView => ({
  content: "",
  data_sources: null,
  action: null,
  data_version: "2026-10-22",
  ...over,
});

export const ds = (part: Record<string, unknown>) =>
  ({
    notes: [],
    retrieval_hit_sources: [],
    safety_backends: [],
    ...part,
  }) as ReplyView["data_sources"];
