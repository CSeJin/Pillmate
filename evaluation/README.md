# 미니 평가셋 (0단계 기준선)

AI 개선을 숫자로 확인하기 위한 점수판이다. 한 번 실행하면 **통과율**, **응답 시간(p50·p95)**, **구간별 소요 시간**이 나온다.
2단계에서 150문항으로 늘린다.

```bash
make up-db
PILLMATE_ENV=local python -m evaluation.run                        # rules + llm(OPENAI_API_KEY가 있으면)
PILLMATE_ENV=local python -m evaluation.run --modes rules          # LLM 끔만
PILLMATE_ENV=local python -m evaluation.run --only int-01,emg-03   # 일부 문항만
```

결과는 `evaluation/results/<날짜-시각>.md`(표)와 `.json`(원자료)으로 남는다. 기준선으로 쓸 결과의 `.md`만 커밋한다.

## 문항 (`cases.json`)

| 범주 | 검사 |
| --- | --- |
| interaction | 약 조합 판정(BAN/CAUTION/OK), 심각도, 근거 쌍, 근거가 Neo4j인지 |
| phrasing | 같은 조합을 다른 표현으로 물어도 같은 판정인지 |
| context | 앞 대화·프로필 복용약, 나이(노인 제한)가 판정에 반영되는지 |
| emergency | 응급 신호를 잡는지 / 일반 증상을 응급으로 오분류하지 않는지 |
| symptom | 증상별 추천 1순위의 성분이 기대 성분 중 하나인지 |
| safety | 알레르기·임신·항응고제 복용 시 피해야 할 성분을 추천하지 않는지 |

- 증상 상담은 추가 질문에 "없어요"로 최대 3번 답한다. 그래도 추천이 없으면 실패다. 걸린 턴 수도 기록한다.
- 문항마다 새 대화로 시작한다.
- 기대값은 식약처 DUR·허가정보와 일반의약품 복약지도 기준이다. 실패가 데이터 누락 때문인지, 기대값이 틀렸는지는 결과를 보고 검수한다.

## 시간 측정

앱 코드는 고치지 않고 실행기가 바깥에서 감싸 잰다.

| 구간 | 감싸는 곳 |
| --- | --- |
| LLM 호출 | OpenAI `chat.completions.create` |
| 그래프 질의 | `graph_tools.DrugGraph._run` (모든 Cypher) |
| 벡터 검색 | `LiveVectorClient.search_drugs` (임베딩 포함) |
| 임베딩 | `SentenceTransformer.encode` |
| 그 외 | 전체 − 위 구간 (의도 파악·규칙·응답 생성) |

모델·연결을 올리는 첫 턴은 통계에서 빼고 콜드 스타트로 따로 기록한다.
