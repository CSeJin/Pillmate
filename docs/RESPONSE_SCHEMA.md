# 약 확인 응답 스키마 (`data_sources.drug_check`)

약 조합·복용 가능 질문(예: "와파린 먹는데 이부프로펜 먹어도 돼?", "이부프로펜 메토트렉세이트")의 응답이다.
질문 표현과 관계없이 같은 형식이다 (#25). 5단계 프런트는 `message`(마크다운) 대신 아래 필드로 카드를 그릴 수 있다.

## 답변 순서 (`message`)

1. **판정 문장** + `(위험도: …)`
2. **판단 근거**: 병용금기·병용 주의, 조건이 확인된 환자군 제한, 알레르기, 그래프 미연결 안내
3. **대신 이렇게 하세요**
4. **참고 (해당되는 경우)**: 조건이 확인되지 않은 환자군 제한 (예: 나이를 모를 때 "65세 이상이라면 …")
5. **관련 주의사항 (의약품 허가정보)**: 질문한 약·사용자 프로필과 관련된 조항만, 항목 단위로
6. **출처**

## 필드

| 필드 | 형식 | 설명 |
| --- | --- | --- |
| `layout` | `"verdict"` | 답변 형식. 표현과 무관하게 하나 |
| `risk_level` | `high` · `moderate` · `unknown` · `low` | 위험도 (내부 값) |
| `risk_label` | `금기` · `높음` · `보통` · `확인 불가` · `OK` | 화면 표기. 병용금기가 있으면 `금기` |
| `verdict_available` | bool | `false`면 그래프에 접속하지 못해 판정 불가 (`risk_label` = `확인 불가`) |
| `graph_status` | `success` · `failed` · `warning` · `skipped` | Neo4j 조회 결과. `skipped`: 복용약 없음 |
| `target` | str | 확인 대상 약 |
| `current` | str[] | 판정에 쓴 상대 약 (복용약 + 조합 질문의 상대 약) |
| `current_stated` | str[] | 사용자가 복용 중이라고 말한 약만. 대화 상태의 복용약으로 저장되는 값 |
| `findings` | object[] | 상호작용 근거. `pair`, `level`(`ban`·`caution`), `severity`(`high`·`moderate`), `type`(`contraindication`·`label_caution`), `message`, `source`, `evidence_seq`, `evidence_product` |
| `restrictions` | object[] | 조건이 확인된 환자군 제한. `group`(표시명), `code`(`ELDERLY`·`PEDIATRIC`·`PREGNANT`), `level`, `message`, `source` |
| `conditional_restrictions` | object[] | 조건이 확인되지 않은 환자군 제한 (같은 형식) |
| `evidence` | object[] | 관련 허가정보 조항. `label`, `text`, `item_seq`, `product` |
| `cited_products` | object[] | 출처 제품. `item_seq`, `name`, `role`(`current`·`target`) |
| `products` | object[] | 대상 약 제품 후보 (Neo4j `find_drug` 순서: 허가 유효 일반의약품 먼저) |
| `interaction_only` | bool | 라우터가 상호작용 질문으로 분류했는지 (형식에는 영향 없음, 하위 호환) |

## 위험도 결정

| 조건 | `risk_label` |
| --- | --- |
| DUR 병용금기 | 금기 |
| 병용 주의(심각도 높음), 확인된 환자군 금기, 알레르기 성분 | 높음 |
| 병용 주의(보통), 확인된 환자군 주의 | 보통 |
| 복용약이 있는데 그래프에 접속하지 못함 | 확인 불가 |
| 위에 해당 없음 | OK (데이터에 모든 상호작용이 담긴 것은 아니라고 함께 안내) |
