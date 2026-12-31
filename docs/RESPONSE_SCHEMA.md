# 채팅 응답 스키마 (`POST /api/diagnosis`)

새 프런트는 `content`(마크다운) 대신 아래 구조화 필드로 카드를 그린다. 구조화 필드가 없는 응답(인사·슬롯 질문 등)은 `content`만 보여 주면 된다.

- 응답 모델: `backend/schemas/chat.py` (`ChatReply`). 값 집합은 응답을 만드는 코드의 상수에서 가져오고, `tests/test_response_schema.py`가 필드 이름·값 집합과 아래 예시를 고정한다.
- 모든 객체는 문서에 없는 필드도 그대로 보낸다 (하위 호환). 응답에 없는 필드는 `null`로 채우지 않고 빠진다.
- TypeScript 타입: 「8. TypeScript 타입」

## 0. 최상위

| 필드 | 형식 | 설명 |
| --- | --- | --- |
| `role` | `"ai"` | |
| `content` | str | 마크다운 답변 (기존 화면용) |
| `message_id` · `user_message_id` | str | 저장된 답변·질문 ID |
| `data_version` | `YYYY-MM-DD` \| null | 공개본 데이터 기준일. 벡터 테이블 주석 `restored from gold/pgvector_dump/<날짜>/…`의 날짜, 없으면 `data_version` 컬럼이 날짜일 때 그 값, 둘 다 없거나 DB에 못 닿으면 `null` |
| `data_sources` | object \| null | 응답 종류별 구조화 필드 (아래 표) |
| `action` | object \| 없음 | 화면 이동 (「6. 화면 이동」) |
| `debug_trace` · `reasoning_trace` | | 디버그용. 응답이 16,000자를 넘으면 빠지고 `details_omitted: true` |
| `progress` | object[] \| 없음 | 답변을 만드는 동안의 진행 이벤트 (#168). `type`(`stage`·`step`), `seq`, `elapsed_ms`, stage면 `stage`·`label`, step이면 `step_id`·`agent`·`status`·`summary`·`duration_ms`. 처리 중에는 `GET /api/diagnosis/progress/{client_request_id}?after=<seq>` → {`known`, `done`, `events`} (같은 API 프로세스만) |

`data_sources`에 어떤 키가 있는지로 응답 종류를 고른다.

| 키 | 응답 | 절 |
| --- | --- | --- |
| `drug_check` | 약 확인 (조합·복용 가능 질문) | 1 |
| `recommendation` | 증상 추천 | 2 |
| `emergency` | 응급 판정 (약 추천 막음) | 3 |
| `pharmacy_search` · `navigation.target = "pharmacy_page"` | 약국 | 4 |
| `navigation.target = "interaction_graph_page"` | 그래프 (약이 둘 이상이면 `drug_check`도 함께) | 5 |
| `retrieval` · `safety` · `notes` | 추천 파이프라인 데이터 출처 (추천 응답과 그 뒤 후속 답변) | |

## 1. 약 확인 (`data_sources.drug_check`)

약 조합·복용 가능 질문(예: "와파린 먹는데 이부프로펜 먹어도 돼?", "이부프로펜 메토트렉세이트")의 응답. 질문 표현과 관계없이 같은 형식이다 (#25).

`content` 순서: 판정 문장 `(위험도: …)` → 판단 근거(병용금기·병용 주의, 조건이 확인된 환자군 제한, 알레르기, 그래프 미연결) → 대신 이렇게 하세요 → 참고(조건이 확인되지 않은 환자군 제한) → 관련 주의사항(의약품 허가정보) → 출처

| 필드 | 형식 | 설명 |
| --- | --- | --- |
| `layout` | `"verdict"` | 표현과 무관하게 하나 |
| `risk_level` | `high` · `moderate` · `unknown` · `low` | 위험도 (내부 값) |
| `risk_label` | `금기` · `높음` · `보통` · `확인 불가` · `OK` | 화면 표기 (「위험도 결정」) |
| `verdict_available` | bool | `false`면 판정 불가 (`risk_label` = `확인 불가`) |
| `graph_status` | `success` · `failed` · `warning` · `skipped` | Neo4j 조회 결과. `skipped`: 조회할 조건 없음 |
| `target` | str | 확인 대상 약 |
| `current` | str[] | 판정에 쓴 상대 약 (복용약 + 조합 질문의 상대 약) |
| `current_stated` | str[] | 사용자가 복용 중이라고 말한 약만 (대화 상태의 복용약으로 저장) |
| `drug_names` | str[] | `current` + `target` |
| `unrecognized` | str[] | 알아듣지 못한 약 이름. 있으면 `OK`를 쓰지 않는다 (#54) |
| `findings` | object[] | 상호작용 근거 (아래) |
| `restrictions` | object[] | 조건이 확인된 환자군 제한 (판단 근거) |
| `conditional_restrictions` | object[] | 조건이 확인되지 않은 환자군 제한 ("65세 이상이라면 …" 참고) |
| `evidence` | object[] | 관련 허가정보 조항 (최대 3). `label`, `text`, `item_seq`, `product` |
| `cited_products` | object[] | 출처 제품 (#146·#159). `item_seq`, `name`, `role`(`current`·`target`). 그래프 페이지 `drug_ids`로 그대로 넘긴다 |
| `products` | object[] | 대상 약 제품 후보 (`item_seq`, `name`, 허가 유효 일반의약품 먼저) |
| `interaction_only` | bool | 라우터가 상호작용 질문으로 분류했는지 (형식에는 영향 없음) |
| `verdict` | str | 판정 문장 (`content` 첫 줄과 같은 템플릿, `(위험도: …)` 제외) (#168) |
| `notes` | str[] | 상호작용·환자군 제한이 아닌 판단 근거: 알레르기, 그래프 미연결·제품 못 찾음, 약 이름 인식 못 함, 확인된 것 없음 안내 |
| `advice` | str[] | 대신 이렇게 하세요 |
| `restriction_lines` | object[] | `restrictions`를 환자군·등급마다 합친 표시 문장 (#123). `group`, `code`, `level`, `text`, `source` |
| `conditional_lines` | object[] | `conditional_restrictions`의 표시 문장. 위 필드 + `label`(예: `65세 이상이라면`) |

`findings[]`

| 필드 | 값 | 설명 |
| --- | --- | --- |
| `pair` | [str, str] | [상대 성분(또는 약), 대상 약] |
| `level` | `ban` · `caution` | |
| `severity` | `high` · `moderate` | `ban`은 항상 `high` |
| `type` | `contraindication` · `label_caution` · `class_caution` · `duplicate_ingredient` · `effect_duplicate` | DUR 병용금기 / 허가정보 병용 주의 / 계열 경유 병용 주의(#143) / 성분 중복 / 효능군 중복 |
| `confidence` | `reviewed` · `high` · `medium` · `low` · null | 허가정보 간선 신뢰도 (#144). 검수 완료 · 지지 문서 10 이상 · 3–9(계열 간선 포함) · 0–2. DUR 근거는 null |
| `reviewed` | bool \| null | 사람이 검수한 간선인지 |
| `message` | str | 근거 문장 |
| `source` | str | 허가정보 근거에 제품이 있으면 `식약처 허가정보 사용상의 주의사항 — <제품>`(계열 경유면 뒤에 ` (계열 경고)`), 아니면 그래프 간선의 출처 (예: `식약처 DUR 성분정보`) |
| `evidence_seq` · `evidence_product` | str \| null | 근거 문장을 가져온 제품 |
| `effects` | str[] | 영향 태그 (예: `출혈`) |
| `ingredient` | str \| null | 대상 약 쪽 성분 |

`restrictions[]` · `conditional_restrictions[]`

| 필드 | 값 | 설명 |
| --- | --- | --- |
| `group` | str | 표시명 (예: `노인`, `소아`, `임부`) |
| `code` | `ELDERLY` · `PEDIATRIC` · `PREGNANT` 등 | DUR 환자군 코드 |
| `level` | `ban` · `caution` · `usage` | `usage`: 용법에 적힌 대상 연령보다 어림 (#175) |
| `applies` | bool \| null | 사용자 조건에 해당하는지. null: 조건 모름 |
| `ingredient` | str \| null | 제한 성분 (제품 단위 제한은 null) |
| `message` | str | |
| `message_full` | str \| null | DUR 사유를 짧게 줄였을 때 원문(이 제품 경로 부분, #173). 카드의 "DUR 사유 원문" |
| `source` | str | `식약처 DUR…`(성분 단위), `식약처 허가정보 (제품 주의사항)` · `식약처 e약은요 (제품 주의사항)`(제품 연령 금지, #160), `식약처 허가정보 (제품 용법)` · `식약처 e약은요 (제품 용법)`(용법 대상 연령, #175) |

### 위험도 결정

| 조건 | `risk_label` |
| --- | --- |
| DUR 병용금기, 조건이 확인된 환자군 금지(임부금기·특정연령대금기·제품 연령 금지, #162) | 금기 |
| 병용 주의(심각도 높음), 알레르기 성분 | 높음 |
| 병용 주의(보통), 조건이 확인된 환자군 주의·용법 연령 | 보통 |
| 조회가 필요한데 그래프에 접속하지 못했거나 약을 찾지 못함, 약 이름을 알아듣지 못함 | 확인 불가 |
| 위에 해당 없음 | OK (데이터에 모든 상호작용이 담긴 것은 아니라고 함께 안내) |

## 2. 증상 추천 (`data_sources.recommendation`)

증상을 듣고 일반의약품 후보를 찾은 응답. 문장은 템플릿 그대로 담고, 판정은 데이터(그래프·규칙)가 한다.

| 필드 | 형식 | 설명 |
| --- | --- | --- |
| `layout` | `"recommendation"` | |
| `status` | `recommended` · `no_candidate` · `safety_unavailable` · `emergency` | 후보 있음 / 안전한 후보 없음(상담 권고) / 안전성 그래프 미연결로 추천 안 함 / 파이프라인 응급 중단 |
| `symptoms` | str[] | 추천에 쓴 증상 |
| `candidates` | object[] | 순위순 후보 (아래). `status`가 `recommended`일 때만 있음 |
| `limit_notice` | str \| null | 한계 안내 문장 (#85). 후보가 있으면 항상 같은 문장 |
| `unverified_slots` | (`current_meds` · `allergies`)[] | 두 번 물어도 확인하지 못한 슬롯 (#122) |
| `unverified_notice` | str \| null | 그 안내 문장 |
| `discussed_drugs` | str[] | 앞에서 물어보기만 한 약 (#109). 병용금기만 거르고 성분 중복은 안내 |
| `discussed_notice` | str \| null | 그 안내 문장 (약별 겹치는 성분 포함) |
| `replaced_drug` | str \| null | 직전 약 확인에서 금기로 답한 약 (#173). 그 약은 물어본 약(`discussed_drugs`)에서 빠진다 |
| `replaced_notice` | str \| null | "앞에서 확인한 ○○은(는) 드시지 않는 것으로 보고, 대신 …" 안내 |
| `rule_notice` | str \| null | 말한 위험 조건(음주 등) 규칙 안내 |

`candidates[]`

| 필드 | 형식 | 설명 |
| --- | --- | --- |
| `rank` | int | 1부터 |
| `item_seq` · `name` | str | 품목기준코드 · 제품명 |
| `ingredients` | str[] | 성분 |
| `matched_symptoms` | str[] | 효능 근거: 허가 효능·효과에 적힌 증상 |
| `risk_level` | `low` · `medium` · `high` | 주의 정도 |
| `caution_causes` | (`current_drug` · `condition` · `allergy`)[] | 주의 원인 (#120) |
| `discussed_overlap` | {`drug`, `ingredients`}[] | 물어본 약과 겹치는 성분 |
| `indications` · `dosage` · `warnings` | str | 1순위만. 효능 · 용법(없으면 설명서 확인 안내, #100) · 주의 |
| `caution_notice` | str[] | 1순위가 `medium`·`high`일 때만. 원인별 주의 안내 (#120 템플릿, #168) |

## 3. 응급 (`data_sources.emergency`)

위험 증상이 감지돼 약 추천을 막은 응답. 응급 뒤 후속 질문에도 같은 형식으로 온다.

| 필드 | 형식 | 설명 |
| --- | --- | --- |
| `level` | `critical` · `urgent` · `caution` \| null | 119 / 응급실 / 오늘 진료. 파이프라인 중단은 null |
| `action` | str \| null | 대응 요약 (예: `즉시 119에 연락`) |
| `signals` · `reasons` | str[] | 감지된 위험 증상 · 판단 이유 |
| `actions` | str[] | 지금 하실 일 (순서대로) |
| `drug_recommendation` | `"blocked"` | |
| `source` | `router` · `followup` · `pipeline` | 이번 말에서 감지 / 앞선 응급 판정 유지 / 추천 파이프라인 안전 검사 |

## 4. 약국

- 장소를 말한 경우: `data_sources.pharmacy_search` = {`provider`: `kakao_local`, `anchor`: {`name`, `address`, `lat`, `lng`}, `radius_m`, `items`: [{`name`, `address`, `distance_m`, `phone`, `place_url`}]}
- 장소가 없는 경우: `data_sources.navigation` = {`target`: `pharmacy_page`, `search_mode`: `current_location`} (페이지에서 브라우저 위치로 검색)
- 둘 다 `action.kind = "pharmacies"`

## 5. 그래프

`data_sources.navigation` = {`target`: `interaction_graph_page`, `drug_names`: str[]}. 약이 둘 이상이면 같은 응답에 `drug_check`(1절)도 있다. `action.kind = "interactions"`, `view = "graph"`.

## 6. 화면 이동 (`action`)

기존 필드(`kind`, `query`)는 그대로이고 필드만 추가했다. 프런트 구현 예시는 `docs/FRONTEND_ACTIONS.md`.

| 필드 | 형식 | 설명 |
| --- | --- | --- |
| `kind` | `pharmacies` · `interactions` | |
| `auto_navigate` | bool | 버튼 없이 바로 이동. **새로 도착한 답변에서만** 이동 (기록을 다시 불러올 때는 이동하지 않음) |
| `query` | str | 약국: 말한 장소 (빈 문자열 가능) |
| `auto_search` | bool | 약국: 이동 직후 검색 |
| `search_mode` | `current_location` · `query` | 약국: 브라우저 현재 위치 / 장소 검색 |
| `fallback_query` | str | 약국: 위치 권한 거부 시 검색어 |
| `view` | `"graph"` | 상호작용: 그래프 화면 |
| `cited_products` | {`item_seq`, `name`, `role`}[] | 상호작용: 답변 출처 제품 = 그래프 조회 `drug_ids`. 비어 있으면 사용자가 약품을 고른다 |

`auto_navigate`: 약국은 항상 `true`, 상호작용은 그래프 요청이거나 상호작용 질문일 때 `true`.

## 7. 예시

`tests/response_examples.py`가 실제 코드 경로(가짜 그래프·약국 검색)로 만든 응답이다. 긴 문장·목록은 줄였다. 응답 모양이 바뀌면 `python -m tests.response_examples` 출력으로 바꾼다 (테스트가 키 구성을 비교한다).

### 약 확인

<!-- example: drug_check -->
```json
{
  "role": "ai",
  "content": "**와파린과 이부프로펜을 함께 복용하면 출혈 위험이 커질 수 있습니다.** (위험도: 높음)\n\n**판단 근거…",
  "debug_trace": null,
  "data_sources": {
    "drug_check": {
      "interaction_only": true,
      "graph_status": "success",
      "layout": "verdict",
      "risk_label": "높음",
      "current_stated": [
        "와파린"
      ],
      "verdict_available": true,
      "unrecognized": [],
      "cited_products": [
        {
          "item_seq": "198700001",
          "name": "쿠파린정2밀리그램(와파린나트륨)",
          "role": "current"
        },
        {
          "item_seq": "197700120",
          "name": "부루펜정200밀리그램(이부프로펜)",
          "role": "target"
        }
      ],
      "drug_names": [
        "와파린",
        "이부프로펜"
      ],
      "target": "이부프로펜",
      "current": [
        "와파린"
      ],
      "risk_level": "high",
      "products": [
        {
          "item_seq": "199502575",
          "name": "삼익이부프로펜정"
        },
        {
          "item_seq": "200109769",
          "name": "애드빌정(이부프로펜)"
        }
      ],
      "findings": [
        {
          "pair": [
            "와파린나트륨",
            "이부프로펜"
          ],
          "level": "caution",
          "severity": "high",
          "message": "쿠마린계 항응혈제(와파린 등)와 병용투여 시 중증의 위장관계 출혈의 위험이 높아질 수 있다.",
          "type": "label_caution",
          "source": "식약처 의약품 제품 허가정보 사용상의 주의사항",
          "evidence_seq": null,
          "evidence_product": null,
          "effects": [
            "출혈",
            "작용 증강"
          ],
          "reviewed": true,
          "confidence": null,
          "ingredient": "이부프로펜"
        }
      ],
      "restrictions": [
        {
          "group": "노인",
          "code": "ELDERLY",
          "level": "caution",
          "applies": true,
          "ingredient": null,
          "message": "노인에게 주의가 필요한 성분입니다 (식약처 노인주의).",
          "source": "식약처 DUR 성분정보",
          "message_full": null
        }
      ],
      "conditional_restrictions": [],
      "evidence": [
        {
          "label": "고령자",
          "text": "이 약을 복용하기 전에 혈액이상 또는 경험자, 출혈경향이 있는 환자, 간경화, 간장애 또는 경험자, 신장장애…",
          "item_seq": "199502575",
          "product": "삼익이부프로펜정"
        }
      ],
      "verdict": "와파린과 이부프로펜을 함께 복용하면 출혈 위험이 커질 수 있습니다.",
      "notes": [],
      "advice": [
        "와파린 처방 의사나 약사에게 함께 써도 되는 약을 먼저 확인하세요.",
        "이미 복용했다면 검은 변, 잇몸·코피 출혈, 멍이 잘 드는 증상이 있는지 살피고, 나타나면 바로 진료를 받으…"
      ],
      "restriction_lines": [
        {
          "group": "노인",
          "code": "ELDERLY",
          "level": "caution",
          "text": "노인에게 주의가 필요한 성분입니다 (식약처 노인주의).",
          "source": "식약처 DUR 성분정보"
        }
      ],
      "conditional_lines": []
    }
  },
  "message_id": "00000000-0000-0000-0000-000000000002",
  "user_message_id": "00000000-0000-0000-0000-000000000001",
  "data_version": "2026-10-22",
  "action": {
    "kind": "interactions",
    "view": "graph",
    "auto_navigate": true,
    "cited_products": [
      {
        "item_seq": "198700001",
        "name": "쿠파린정2밀리그램(와파린나트륨)",
        "role": "current"
      },
      {
        "item_seq": "197700120",
        "name": "부루펜정200밀리그램(이부프로펜)",
        "role": "target"
      }
    ]
  }
}
```

### 증상 추천

<!-- example: recommendation -->
```json
{
  "role": "ai",
  "content": "※ 알레르기를 확인하지 못한 채 찾은 결과예요. 알레르기가 있으면 복용 전에 약사에게 꼭 함께 말씀해 주세요…",
  "debug_trace": null,
  "data_sources": {
    "retrieval": "postgresql",
    "safety": "neo4j",
    "notes": [],
    "recommendation": {
      "layout": "recommendation",
      "status": "recommended",
      "symptoms": [
        "두통"
      ],
      "candidates": [
        {
          "rank": 1,
          "item_seq": "199300758",
          "name": "트라몰정160밀리그람(아세트아미노펜)",
          "ingredients": [],
          "matched_symptoms": [
            "두통"
          ],
          "risk_level": "low",
          "caution_causes": [],
          "discussed_overlap": [],
          "indications": "이 약은 감기로 인한 발열 및 동통(통증), 두통, 신경통, 근육통, 월경통, 염좌통(삔 통증)과 치통, 관…",
          "dosage": "만 12세 이하의 소아는 1회 권장용량을 4~6시간마다 필요시 복용합니다. 이 약은 가능한 최단기간동안 최소…",
          "warnings": "매일 세잔 이상 정기적 음주자가 이 약 또는 다른 해열진통제를 복용할 때는 의사 또는 약사와 상의하십시오. …"
        },
        {
          "rank": 2,
          "item_seq": "197700120",
          "name": "부루펜정200밀리그램(이부프로펜)",
          "ingredients": [],
          "matched_symptoms": [
            "두통"
          ],
          "risk_level": "medium",
          "caution_causes": [
            "current_drug"
          ],
          "discussed_overlap": []
        }
      ],
      "limit_notice": "이 추천은 허가된 효능·효과에 해당 증상이 적혀 있는 약을 안내한 것으로, 가장 알맞은 약이라는 뜻은 아닙니…",
      "unverified_slots": [
        "allergies"
      ],
      "unverified_notice": "※ 알레르기를 확인하지 못한 채 찾은 결과예요. 알레르기가 있으면 복용 전에 약사에게 꼭 함께 말씀해 주세요…",
      "discussed_drugs": [],
      "discussed_notice": null,
      "replaced_drug": null,
      "replaced_notice": null,
      "rule_notice": null
    }
  },
  "message_id": "00000000-0000-0000-0000-000000000002",
  "user_message_id": "00000000-0000-0000-0000-000000000001",
  "data_version": "2026-10-22"
}
```

### 응급

<!-- example: emergency -->
```json
{
  "role": "ai",
  "content": "⚠️ **응급 위험 신호가 감지되었습니다**\n\n**감지된 위험 증상**: 가슴 통증·압박감, 호흡곤란\n\n**…",
  "debug_trace": null,
  "data_sources": {
    "emergency": {
      "level": "critical",
      "action": "즉시 119에 연락",
      "signals": [
        "가슴 통증·압박감",
        "호흡곤란"
      ],
      "reasons": [
        "가슴 통증·압박감: 급성 관상동맥증후군(심근경색 등) 같은 심혈관 응급질환의 대표 증상",
        "호흡곤란: 심장·폐 응급질환 가능성"
      ],
      "actions": [
        "지금 바로 119에 전화하세요.",
        "움직임을 멈추고 편한 자세로 안정을 취하세요. 직접 운전해서 병원에 가지 마세요."
      ],
      "drug_recommendation": "blocked",
      "source": "router"
    }
  },
  "message_id": "00000000-0000-0000-0000-000000000002",
  "user_message_id": "00000000-0000-0000-0000-000000000001",
  "data_version": "2026-10-22"
}
```

### 약국 (장소를 말한 경우)

<!-- example: pharmacy -->
```json
{
  "role": "ai",
  "content": "📍 **강남역 2호선** 주변 약국 (반경 1km, 가까운 순)\n\n| # | 약국명 | 거리 | 주소 | 전…",
  "debug_trace": null,
  "data_sources": {
    "pharmacy_search": {
      "provider": "kakao_local",
      "anchor": {
        "name": "강남역 2호선",
        "address": "서울 강남구 강남대로 396",
        "lat": "37.4979",
        "lng": "127.0276"
      },
      "radius_m": 1000,
      "items": [
        {
          "name": "예시약국",
          "address": "서울 강남구 강남대로 100",
          "distance_m": 120,
          "phone": "02-000-0000",
          "place_url": "https://place.map.kakao.com/1"
        }
      ]
    }
  },
  "message_id": "00000000-0000-0000-0000-000000000002",
  "user_message_id": "00000000-0000-0000-0000-000000000001",
  "data_version": "2026-10-22",
  "action": {
    "kind": "pharmacies",
    "query": "강남역",
    "auto_navigate": true,
    "auto_search": true,
    "search_mode": "query",
    "fallback_query": "강남역"
  }
}
```

### 그래프 (약 둘 이상)

<!-- example: graph -->
```json
{
  "role": "ai",
  "content": "📊 **약물 상호작용(병용금기) 그래프 페이지로 이동합니다.** 대상 약물: 와파린, 이부프로펜\n\n그래프에 …",
  "debug_trace": null,
  "data_sources": {
    "drug_check": {
      "interaction_only": true,
      "graph_status": "success",
      "layout": "verdict",
      "risk_label": "높음",
      "current_stated": [],
      "verdict_available": true,
      "unrecognized": [],
      "cited_products": [
        {
          "item_seq": "198700001",
          "name": "쿠파린정2밀리그램(와파린나트륨)",
          "role": "current"
        },
        {
          "item_seq": "197700120",
          "name": "부루펜정200밀리그램(이부프로펜)",
          "role": "target"
        }
      ],
      "drug_names": [
        "와파린",
        "이부프로펜"
      ],
      "target": "이부프로펜",
      "current": [
        "와파린"
      ],
      "risk_level": "high",
      "products": [
        {
          "item_seq": "199502575",
          "name": "삼익이부프로펜정"
        },
        {
          "item_seq": "200109769",
          "name": "애드빌정(이부프로펜)"
        }
      ],
      "findings": [
        {
          "pair": [
            "와파린나트륨",
            "이부프로펜"
          ],
          "level": "caution",
          "severity": "high",
          "message": "쿠마린계 항응혈제(와파린 등)와 병용투여 시 중증의 위장관계 출혈의 위험이 높아질 수 있다.",
          "type": "label_caution",
          "source": "식약처 의약품 제품 허가정보 사용상의 주의사항",
          "evidence_seq": null,
          "evidence_product": null,
          "effects": [
            "출혈",
            "작용 증강"
          ],
          "reviewed": true,
          "confidence": null,
          "ingredient": "이부프로펜"
        }
      ],
      "restrictions": [],
      "conditional_restrictions": [],
      "evidence": [],
      "verdict": "와파린과 이부프로펜을 함께 복용하면 출혈 위험이 커질 수 있습니다.",
      "notes": [],
      "advice": [
        "와파린 처방 의사나 약사에게 함께 써도 되는 약을 먼저 확인하세요.",
        "이미 복용했다면 검은 변, 잇몸·코피 출혈, 멍이 잘 드는 증상이 있는지 살피고, 나타나면 바로 진료를 받으…"
      ],
      "restriction_lines": [],
      "conditional_lines": []
    },
    "navigation": {
      "target": "interaction_graph_page",
      "drug_names": [
        "와파린",
        "이부프로펜"
      ]
    }
  },
  "message_id": "00000000-0000-0000-0000-000000000002",
  "user_message_id": "00000000-0000-0000-0000-000000000001",
  "data_version": "2026-10-22",
  "action": {
    "kind": "interactions",
    "view": "graph",
    "auto_navigate": true,
    "cited_products": [
      {
        "item_seq": "198700001",
        "name": "쿠파린정2밀리그램(와파린나트륨)",
        "role": "current"
      },
      {
        "item_seq": "197700120",
        "name": "부루펜정200밀리그램(이부프로펜)",
        "role": "target"
      }
    ]
  }
}
```

## 8. TypeScript 타입

OpenAPI(`docs/api/openapi.json`)와 생성된 타입(`docs/api/pillmate-api.d.ts`)을 저장소에 둔다. 응답 모델을 바꾸면 둘 다 다시 만든다 (`test_committed_openapi_is_current`가 확인).

```bash
python -m backend.openapi_export docs/api/openapi.json
npx openapi-typescript@7 docs/api/openapi.json -o docs/api/pillmate-api.d.ts
```

프런트 저장소에서는 파일을 복사하거나 실행 중인 백엔드에서 바로 만든다.

```bash
npx openapi-typescript@7 http://localhost:8000/openapi.json -o src/api/pillmate-api.d.ts
```

```ts
import type { components } from "./api/pillmate-api";
type ChatReply = components["schemas"]["ChatReply"];
type DrugCheck = components["schemas"]["DrugCheck"];
type Recommendation = components["schemas"]["Recommendation"];
```
