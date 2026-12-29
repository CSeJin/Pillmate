# 병용 관계 검수 (#145)

허가정보에서 추출한 병용 관계(`INTERACTS_CAUTION`·`INTERACTS_CAUTION_CLASS`)의 검수 기록은 `de/scripts/etl/reviews.csv` 하나로 관리한다.

| 열 | 내용 |
|---|---|
| `subject_code`·`partner_code` | 성분 쌍 (방향 무관). 계열은 성분 → `C:계열` |
| `claude` · `claude_reason` | 1차 판정 (O/X)과 사유 |
| `review` · `note` · `updated_at` | 사람 판정. 비우면 1차 판정을 따름 |
| `source` | 처음 들어온 곳: `review_top (#72·3단계)` 317쌍, `review_sample (#144)` 140쌍, `tool` |

판정 기준: **O** = 표시되는 근거 문장이 두 약(또는 약과 계열)의 병용 주의를 말함, **X** = 아님 (부정문·자기 자신·다른 성분 문장 등). 구간별 정밀도는 `docs/label_precision.md`.

## 흐름

```bash
# 1) 추출 (CSV만, 검수 반영)
cd de/scripts/etl && PILLMATE_ENV=local python etl_label_interaction.py --review reviews.csv

# 2) 검수 화면: 직접/계열·신뢰도·검수 여부·성분 이름으로 골라 O/X 입력 → reviews.csv에 바로 저장
pip install -r de/requirements-review.txt
streamlit run de/scripts/review/review_app.py

# 3-a) 빠른 반영: ETL 없이 그래프 간선만 (O → reviewed, X → 간선 삭제)
docker compose run --rm tools python review/apply_reviews_graph.py --local

# 3-b) 정식 반영: 다음 적재 때 같은 결과
cd de/scripts/etl && PILLMATE_ENV=local python etl_label_interaction.py --review reviews.csv --upload
docker compose run --rm tools python load_graph.py --only-label --local
```

`de/scripts/review/reviews.py migrate`는 옛 검수 파일(`review_top.csv`, `review_sample.csv`)을 `reviews.csv`로 합친다 (뒤 파일 우선, 2026-12-30 이관 완료).
