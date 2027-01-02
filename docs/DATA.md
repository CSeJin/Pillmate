# Drug RAG DE — 데이터 명세서

AI 파트와 WEB 파트가 DE 데이터를 쓰기 위한 데이터 구조, 종류, 태그, 접속 정보를 정리한 문서입니다.

- **데이터 기준일: 현재 공개본 기준일**. 확인 방법
  - S3 `gold/pgvector_dump/` 아래 가장 최근 날짜 폴더 (공개 DAG `drug_rag_publish`가 `dump_key`를 비우면 이 덤프를 씀)
  - 채팅 응답 최상위 `data_version` (`YYYY-MM-DD`, 벡터 테이블 주석 `restored from <덤프 키>`에서 읽음. 모르면 `null`)
- 비밀번호·API 키는 이 문서에 적지 않습니다. `config/.env`로 DE 파트가 개별 전달합니다.
- 사용법·Agent 흐름·검색 규칙의 자세한 설명은 노션 **「팀원 공유용 정리본」** 참고
- 환경변수 파일 위치: 저장소 루트 `config/.env` (템플릿 `config/.env.example`)

---

## 1. 아키텍처 개요

```
공공 API · 크롤링
    ↓ ingestion/ (수집)
S3 Bronze (원본)
    ↓ etl/ (정제)
S3 Silver (정제 JSON)
    ├─ load_graph.py ──────────────→ Neo4j AuraDB (그래프: 금기 판정)
    └─ Colab GPU 임베딩 (multilingual-e5-large)
           ↓ pg_dump → S3 Gold (gold/pgvector_dump/)
       PostgreSQL + pgvector (공용 EC2 서버: 검색·근거)
                    ↓
AI 파트 (Agentic RAG)  ←  graph_tools.py (판정) + vector_tools.py (검색·설명·응급 규칙)
```

| 저장소 | 역할 | 접근 방법 |
|---|---|---|
| Neo4j AuraDB | "이 약을 먹어도 되는가" 판정 (병용금기, 임부·소아·노인 제한, 성분·효능군 중복) | `graph_tools.DrugGraph` |
| PostgreSQL + pgvector | 증상 → 약 후보 검색, 약 정보, 금기 근거 문서, 질환 설명 | `vector_tools.DrugVectorDB` |
| 코드 내 규칙 | 응급 증상 1차 확인 (DB 불필요) | `DrugVectorDB.emergency_check()` |
| S3 | 원본·정제 데이터, 벡터 DB 덤프 보관 | 필요할 때만 (8장) |

---

## 2. 접속 정보

### 2-1. 벡터 DB (공용 EC2 서버)

```
host:      43.200.194.39        (탄력적 IP, 고정)
port:      5433
dbname:    drug_rag
user:      drug_reader          (조회 전용)
password:  .env 참고 (DE 파트 개별 전달)
table:     drug_documents_v2    (이름의 v2는 고정된 이름일 뿐, 데이터 기준과 무관)

임베딩 모델: intfloat/multilingual-e5-large
임베딩 차원: 1024 (정규화, 코사인 유사도)
질문 접두사: "query: {질문}"     ← 필수 (문서는 "passage: "로 임베딩됨)
```

- 서버는 **등록된 IP에서만** 접속을 받습니다. 접속이 시간 초과되면 내 IP를 DE 파트에 알려 주세요.

### 2-2. 그래프 DB (Neo4j AuraDB)

```
NEO4J_URI=neo4j+s://xxxxxxxx.databases.neo4j.io
NEO4J_USER=neo4j
NEO4J_PASSWORD=.env 참고
```

- 브라우저로 볼 때: https://browser.neo4j.io 에 위 값으로 로그인
- 쓰기 권한이 있는 계정이므로 **조회 쿼리(`MATCH … RETURN`)만** 실행

### 2-3. `.env` 형식

`graph_tools.py`, `vector_tools.py`는 자기 위치에서 위쪽 폴더로 올라가며 `config/.env`를 찾아 자동으로 읽습니다.

```bash
NEO4J_URI=neo4j+s://xxxxxxxx.databases.neo4j.io
NEO4J_USER=neo4j
NEO4J_PASSWORD=<DE 파트에 문의>

PG_HOST=43.200.194.39
PG_PORT=5433
PG_USER=drug_reader
PG_PASSWORD=<DE 파트에 문의>
VECTOR_DB=drug_rag
```

---

## 3. 사용 방법

### 3-1. 권장: 제공 함수 사용

```python
from graph_tools import DrugGraph
from vector_tools import DrugVectorDB

g, v = DrugGraph(), DrugVectorDB()

v.emergency_check("가슴이 조이고 식은땀이 나요")          # 응급 규칙 (가장 먼저)
v.search_drugs(["머리가 아프고 열이 나요", "두통 발열 해열진통제"], top_k=5)   # 일반의약품 후보
v.search_symptoms(["속이 쓰리고 신물", "위산 역류 속쓰림 가슴쓰림"])          # 질환 설명
res = g.assess(current=["200402374"], candidate="200000913", age=35, pregnant=False)  # 판정
res = v.explain_findings(res)                             # 판정 근거 문서 첨부
v.get_drug_info(item_seq="202106092")                     # 약 정보 원문

g.close(); v.close()
```

| 함수 | 용도 |
|---|---|
| `DrugGraph.assess(current, candidate, age, pregnant)` | 최종 판정 `BAN / CAUTION / OK / UNKNOWN / NOT_FOUND` + 근거 + WEB 그래프 JSON |
| `DrugGraph.find_drug(query)` | 제품명·바코드·품목기준코드 → 제품 후보 |
| `DrugVectorDB.emergency_check(text)` | 응급 규칙 → `EMERGENCY / URGENT / NONE` |
| `DrugVectorDB.search_drugs(query)` | 증상 → 일반의약품 후보 (같은 약 1개로, `item_seq` 채움) |
| `DrugVectorDB.search_symptoms(query)` | 질환·위험 신호 설명 |
| `DrugVectorDB.explain_findings(assess_result)` | 판정 결과의 금기·주의마다 식약처 근거 문서 추가 |
| `DrugVectorDB.explain_ingredient(names=, dur_types=)` | 성분 단위 금기·주의 문서 |
| `DrugVectorDB.get_drug_info(item_seq= / name=)` | 효능·용법·주의·부작용·허가 원문 |
| `DrugVectorDB.search(query, doc_types, …)` | 범용 검색 (`section`, `otc_only`, `dur_types`, `item_seqs` 필터) |
| `DrugVectorDB.describe()` | doc_type별 건수 확인 |

### 3-2. 직접 SQL로 검색할 때

```python
from sentence_transformers import SentenceTransformer
model = SentenceTransformer("intfloat/multilingual-e5-large")
q = model.encode("query: 두통에 먹는 약", normalize_embeddings=True).tolist()
```

```sql
SET hnsw.ef_search = 100;
SET hnsw.iterative_scan = relaxed_order;      -- 추가 필터가 있어도 결과 수 보장 (pgvector 0.8+)

SELECT name, item_seq, section, text, source_name, source_url,
       1 - (embedding <=> %(q)s::vector) AS score
FROM drug_documents_v2
WHERE doc_type = 'drug_efficacy'              -- 필수: doc_type별 인덱스를 사용
ORDER BY embedding <=> %(q)s::vector
LIMIT 5;
```

- **`doc_type` 조건은 항상 넣습니다.** 벡터 인덱스가 doc_type별 부분 인덱스라, 빠지면 전체를 읽어 느려집니다.
- 일반의약품만: `drug_permit`에서 `AND is_otc AND is_active` (e약은요 문서는 원래 일반의약품이라 `is_otc`가 비어 있음)
- 금기 종류 좁히기: `dur_ingredient`에서 `AND dur_type = 'combination_ban'`
- 같은 약의 조각이 여러 개 나올 수 있으므로 `item_seq`(없으면 `name`)로 중복 제거

---

## 4. `drug_documents_v2` 테이블 스키마

| 컬럼 | 타입 | 설명 |
|---|---|---|
| id | SERIAL | PK |
| doc_id | TEXT | 조각 고유 ID (UNIQUE) |
| doc_type | TEXT | 문서 종류 (5장) |
| chunk_index | INTEGER | 같은 문서 안의 조각 번호 |
| section | TEXT | 세부 구분 (`efficacy` / `usage` / `caution` / `side_effect`, `drug_permit`은 `summary` / `caution`) |
| text | TEXT | 임베딩 대상 텍스트. 모든 조각 앞에 `약품명: …` / `질환명: …` 머리말 |
| embedding | vector(1024) | 임베딩 벡터 |
| name | TEXT | 약품명 / 질환명 / 금기 성분명(`A + B`) |
| item_seq | TEXT | 품목기준코드 (그래프 `Drug.item_seq`와 같은 코드). 약학정보원 문서는 비어 있음 |
| source_name | TEXT | 출처명 |
| source_url | TEXT | 출처 URL |
| license | TEXT | 라이선스 |
| provider | TEXT | 제공 기관 |
| item_url | TEXT | 상세 페이지 URL (식약처 의약품안전나라, 국가건강정보포털 등) |
| manufacturer | TEXT | 제조사 (약품) |
| image_url | TEXT | 약품 이미지 URL (e약은요) |
| dur_type | TEXT | 금기 유형 (`dur_ingredient`만, 6장) |
| level | TEXT | `ban` / `caution` (`dur_ingredient`만) |
| ingredient_a | TEXT | 금기 성분 A 한글명 (`dur_ingredient`만) |
| ingredient_b | TEXT | 금기 성분 B 한글명 (병용금기만) |
| is_otc | BOOLEAN | 일반의약품 여부 (`drug_permit`만) |
| is_active | BOOLEAN | 허가 유효 여부 (`drug_permit`만) |
| data_version | TEXT | 적재 회차 (내부 관리용) |
| metadata | JSONB | 원천별 전체 메타데이터 (5장) |
| created_at | TIMESTAMP | 적재 일시 |

**인덱스**: `doc_id` UNIQUE, `doc_type` / `dur_type` / `item_seq` B-tree, doc_type별 부분 HNSW(`vector_cosine_ops`, m=16, ef_construction=64)

---

## 5. doc_type 태그와 메타데이터

| doc_type | 설명 | 건수(조각) | 출처 | 주로 쓰는 곳 |
|---|---|---|---|---|
| `drug_efficacy` | 효능 (어디에 쓰는 약인가) | 11,831 | e약은요, 약학정보원 | 약품 추천 |
| `drug_usage` | 용법·용량 + 복용 스케줄 | 12,366 | e약은요, 약학정보원 | 복용 안내 |
| `drug_caution` | 주의사항·경고 | 18,494 | e약은요, 약학정보원 | 주의 안내 |
| `drug_side_effect` | 부작용 | 5,578 | e약은요, 약학정보원 | 부작용 안내 |
| `drug_permit` | 식약처 허가 기준 제품 정보 (`summary` / `caution`) | 103,132 / 60,004 | 의약품 허가정보 | 약품 추천, 복용 안내 |
| `dur_ingredient` | 성분 단위 금기·주의 7종 | 4,639 | DUR 성분정보 | **금기 근거 설명** |
| `symptom_info` | 질환 설명 | 13,228 | 국가건강정보포털, 약학정보원 | 증상 분석 |
| `symptom_redflag` | 병원·응급실에 가야 하는 경우 (문장 추출) | 324 | 국가건강정보포털 | 위험 안내 (보조용) |
| **합계** | | **229,596** | | |

- 제품 쌍 단위 DUR(약 82만 건)은 같은 금기의 반복이라 벡터 DB에 넣지 않고, 그래프의 `DUR_FLAGGED`로만 사용합니다.
- `symptom_redflag`는 보조 자료입니다. 응급 판단은 `emergency_check()`를 먼저 사용합니다.

### 5-1. drug_efficacy / drug_usage / drug_caution / drug_side_effect

```json
{
  "name": "타이레놀정500밀리그람(아세트아미노펜)",
  "item_seq": "202106092",
  "manufacturer": "한국존슨앤드존슨판매(유)",
  "image_url": "https://...",
  "source_name": "식품의약품안전처 e약은요",
  "source_url": "https://www.data.go.kr/data/15075057/openapi.do",
  "license": "공공누리 1유형",
  "provider": "식품의약품안전처",
  "doc_type": "drug_efficacy",
  "section": "efficacy",
  "parent_doc_id": "public_202106092",
  "etl_at": "YYYY-MM-DDT…"
}
```

- 약학정보원 문서는 `source_name: "약학정보원 의약품정보"`, `license: "비상업적 참조 목적"`이며 `item_seq`가 없습니다.

**drug_usage 전용 — `structured_usage`**

```json
{
  "structured_usage": {
    "age_groups": ["만 15세 이상", "성인"],
    "dose": {"amount": "1~2", "unit": "정", "raw": "1회 1~2정"},
    "frequency": {"times_per_day": 3, "raw": "1일 3회"},
    "timing": [{"type": "식후", "minutes": 30}],
    "interval": {"min_hours": 4},
    "max_days": {"max_days": 3},
    "max_daily_dose": {"amount": "8", "unit": "정"},
    "raw": "원본 텍스트"
  }
}
```

`timing.type` 값: `식후` / `식전` / `식간` / `취침전` / `공복` / `식사와함께` / `배변후` / `승차전` / `기상후`

### 5-2. drug_permit

```json
{
  "name": "알레틴정(로라타딘)",
  "name_eng": "…",
  "item_seq": "…",
  "manufacturer": "…",
  "etc_otc": "일반의약품",
  "is_otc": true,
  "is_active": true,
  "is_finished_drug": true,
  "main_ingr_raw": "…",
  "additives_raw": "…",
  "atc_code": "…",
  "bar_codes": ["880…"],
  "edi_codes": ["…"],
  "permit_date": "…",
  "cancel_name": "",
  "official_url": "https://nedrug.mfds.go.kr/pbp/CCBBB01/getItemDetail?itemSeq=…",
  "source_name": "식품의약품안전처 의약품 제품 허가정보",
  "source_url": "https://www.data.go.kr/data/15095677/openapi.do",
  "license": "공공누리 1유형",
  "provider": "식품의약품안전처"
}
```

- `section = summary`: 허가 유효한 완제의약품의 제품 요약 (구분·주성분·효능·용법)
- `section = caution`: 허가 유효한 완제 **일반의약품**의 사용상 주의사항 원문
- `bar_codes`로 약 상자 바코드 → 제품을 찾을 수 있습니다 (일반의약품의 약 95%).

### 5-3. dur_ingredient

```json
{
  "dur_type": "combination_ban",
  "dur_desc": "병용금기",
  "level": "ban",
  "ingr_code_a": "D000762",
  "ingredient_a_kor": "이트라코나졸",
  "ingredient_a_eng": "Itraconazole",
  "ingr_code_b": "D000027",
  "ingredient_b_kor": "심바스타틴",
  "ingredient_b_eng": "Simvastatin",
  "pair_key": "D000027|D000762",
  "form_name": "",
  "reason": "근병증의 위험 증가 가능",
  "remark": "",
  "notification_date": "…",
  "pregnancy_grade": null,
  "age_base": "",
  "max_age_months": null,
  "max_qty": "",
  "max_term": "",
  "effect_name": "",
  "source_name": "식품의약품안전처 DUR(의약품 안전사용 서비스) 성분정보",
  "source_url": "https://www.data.go.kr/data/15056780/openapi.do",
  "license": "공공누리 1유형",
  "provider": "식품의약품안전처"
}
```

텍스트 예시:

```
[병용금기] 성분: 이트라코나졸 + 심바스타틴 | 사유: 근병증의 위험 증가 가능
[임부금기] 성분: 프로게스테론 | 제형: 연질캡슐제 | 등급: 1등급 | 사유: 임부에 대한 안전성 미확립.
[특정연령대금기] 성분: 아카보즈 | 제형: 정제 | 연령기준: 18세 이하 | 사유: 안전성 및 유효성 미확립
```

### 5-4. symptom_info / symptom_redflag

```json
{
  "name": "심근경색증",
  "system_code": "SO",
  "system_name": "순환기",
  "item_url": "https://health.kdca.go.kr/...",
  "brd_sid": "…",
  "has_redflag": true,
  "is_redflag": true,
  "redflag_method": "sentence_rule_v4",
  "doc_type": "symptom_redflag",
  "parent_doc_id": "portal_SO_심근경색증_redflag",
  "source_name": "국가건강정보포털",
  "source_url": "https://health.kdca.go.kr",
  "license": "공공누리",
  "provider": "질병관리청"
}
```

- `symptom_redflag`: 질환 설명에서 "병원·응급실에 가야 하는 경우" 문장만 규칙으로 뽑아 모은 문서 (`질환명: … | [위험 신호] …`)
- `symptom_info`: 질환 설명 전체 (개요·증상·진단·치료·예방 등)
- 국가건강정보포털의 검사·시술 안내와 생활·건강정보 글은 ETL에서 뺀다 (`symptom-kind-v1`, #202). `metadata.doc_kind`(`disease`)·`doc_kind_reason`·`doc_kind_version`으로 남긴 근거를 볼 수 있다. 분류 기준과 제외 목록은 [symptom_docs.md](symptom_docs.md)

**system_code 값**

| system_code | system_name | | system_code | system_name |
|---|---|---|---|---|
| `NE` | 뇌신경 | | `HH` | 호흡기 |
| `JU` | 정신건강 | | `SO` | 순환기 |
| `NU` | 눈 | | `SW` | 소화기 |
| `KO` | 귀코목 | | `MH` | 면역 |
| `KU` | 구강 | | `SA` | 비뇨기 |
| `BB` | 뼈근육 | | `SS` | 생식기 |
| `PB` | 피부 | | `ETC` | 기타 (신체계통 미지정 질환) |
| `NB` | 내분비 | | `EM` | 응급 (응급상황 대처, 심폐소생술) |

- 수집 범위: 포털 항목 677개(2026-12-31) 중 질환 489개 + 심근경색증·뇌졸중·뇌졸중 이후의 삶·응급상황 대처·심폐소생술 페이지. 검사·시술 107·생활·건강정보 81개는 제외

---

## 6. dur_type 값

| dur_type | 설명 | level |
|---|---|---|
| `combination_ban` | 병용금기 | ban |
| `pregnancy_ban` | 임부금기 (`pregnancy_grade` 1등급이 가장 엄격) | ban |
| `age_specific_ban` | 특정연령대금기 (`age_base`, `max_age_months`) | ban |
| `elderly_caution` | 노인주의 (약 77%는 사유 없음) | caution |
| `dose_caution` | 용량주의 (`max_qty`) | caution |
| `dosing_period_caution` | 투여기간주의 (`max_term`) | caution |
| `effect_duplicate` | 효능군중복 (`effect_name`) | caution |

| dur_type | 건수 |
|---|---|
| combination_ban | 1,769 |
| pregnancy_ban | 1,428 |
| dose_caution | 637 |
| effect_duplicate | 375 |
| age_specific_ban | 229 |
| elderly_caution | 106 |
| dosing_period_caution | 95 |

---

## 7. 그래프 스키마 (Neo4j)

```
           (임부 / 소아·청소년 / 노인)
                  PatientGroup
                       ▲
                       │ RESTRICTED_FOR (성분 기준 제한)
                       │ DUR_FLAGGED   (식약처가 제품별로 지정)
                       │
 Drug ──CONTAINS──▶ Ingredient ◀──CONTRAINDICATED_WITH──▶ Ingredient ◀──CONTAINS── Drug
(제품)              (성분)         (병용금기)                (성분)                 (제품)
                       │
                       ├──BELONGS_TO──▶ EffectGroup (효능군)
                       ├──MEMBER_OF──▶ DrugClass (약효 계열)
                       └──INTERACTS_CAUTION_CLASS──▶ DrugClass (성분 문서가 적은 계열 경고)
```

| 구분 | 이름 | 개수 | 주요 속성 |
|---|---|---|---|
| 노드 | `Drug` | 42,746 | `item_seq`, `name`, `etc_otc`, `is_otc`, `is_active`, 바코드, 식약처 링크, 제품별 연령 금기 `label_min_age_months`·`label_age_level`(ban·caution)·`label_age_evidence`·`label_age_source`(허가정보·e약은요 중 높은 나이, label-age-v1, #160), 용법 대상 연령 `label_usage_min_age_months`·`label_usage_evidence`·`label_usage_source`(label-age-v2, #175) |
| 노드 | `Ingredient` | 5,626 | `code`(D코드), `name_kor`, `name_eng`, 1일 최대투여량, 최대투여기간 |
| 노드 | `PatientGroup` | 3 | 임부, 소아·청소년, 노인 |
| 노드 | `EffectGroup` | 9 | 효능군 |
| 관계 | `CONTAINS` | 89,912 | 제품 → 성분 |
| 관계 | `CONTRAINDICATED_WITH` | 1,250 | 성분 ↔ 성분 병용금기 (`reasons`, 시간 조건, 출처) |
| 관계 | `RESTRICTED_FOR` | 1,483 | 성분 → 환자군 (`level`, 등급, 기준 나이) |
| 관계 | `DUR_FLAGGED` | 19,923 | 제품 → 환자군 (서방형 전용 금기 등 제품별 지정) |
| 관계 | `BELONGS_TO` | 374 | 성분 → 효능군 |
| 노드 | `DrugClass` | 79 | `name`, 별칭, ATC 접두어, 근거, `judge`(계열 경유 판정에 씀, 넓은 계열 13개는 false) (`data/drug_classes.json`, #141·#143) |
| 관계 | `MEMBER_OF` | | 성분 → 약효 계열 (`atc`, `by`: ATC 또는 직접 적은 근거) |
| 관계 | `INTERACTS_CAUTION_CLASS` | | 성분 → 약효 계열. 그 성분의 허가 문서가 계열로 적은 병용 경고 (`relations`: caution·contra·consult, `exclude`: '(… 제외)' 성분, 근거). label-rules-v9 (#142) |

- 유효 완제 일반의약품 8,566개 중 8,510개(99.3%)가 성분까지 연결되어 금기 검사가 가능합니다. 나머지는 `UNKNOWN`으로 판정됩니다.
- 금기 판정은 반드시 `assess()`로 합니다. 벡터 검색 결과로 판정하지 않습니다.
- 허가정보 제품별 연령 금기(#160): 성분 DUR에 없는 함량·제형별 금기(타이레놀정500 '12세 미만 복용 금지'). 허가정보와 e약은요 주의사항 중 더 높은 나이를 쓰고(타이레놀정500의 문장은 e약은요에만 있음), `check_profile`이 소아 제한 한 줄(출처 "식약처 허가정보·e약은요 (제품 주의사항)")로 넣고, 같은 제품에 DUR 소아 금지가 걸리면 DUR만 씁니다. 추출 규칙 `de/scripts/label_age.py`, 점검 `docs/label_age.md`.
- 용법 대상 연령(#175): 금지 문장 없이 용법에만 '만 12세 이상 소아 및 성인'이 적힌 제품(타이레놀산500). 허가정보·e약은요 용법에서 용량이 적힌 가장 낮은 나이를 하한으로 두고, 더 어린 사람의 말(구간 밖 'N세 미만', 나이 없는 소아, 체중별 용량만)이 있으면 정하지 않습니다. 금지 문장·DUR 소아 제한이 이 나이에 걸리지 않을 때만 확인된 나이가 하한보다 어리면 소아 제한(level `usage`, 위험도 보통, 출처 "제품 용법")이고, 추천에서는 제외합니다. 나이를 모르면 쓰지 않습니다.
- 계열 경유 병용 주의(`class_caution`, #143): 두 성분 사이에 직접 관계(병용금기·병용 주의)가 없을 때만, 한쪽 문서의 계열 경고(`INTERACTS_CAUTION_CLASS`, consult만인 관계 제외)와 다른 쪽의 `MEMBER_OF`로 CAUTION. BAN으로 올리지 않고, 심각도는 간선 그대로 표시하되 추천 제외는 직접 관계만.

---

## 8. 검색 규칙

| 규칙 | 이유 |
|---|---|
| 1. 질문을 의학 용어로 바꿔 **원문과 함께** 검색 (필수) | "속이 쓰리고 신물이 올라와요" 단독 → 관련 0%, "위산 역류 속쓰림 가슴쓰림" → 100% |
| 2. 금기 검색은 `dur_type`으로 좁히기 | 필터 없이 병용금기를 물으면 임부금기 문서가 위에 나옴 |
| 3. 금기 판정은 `assess()`만 | 의미 검색은 약 분류를 정확히 구분하지 못함 |
| 4. 추천은 일반의약품만 (`otc_only=True`) | 필터 없으면 전문의약품이 섞임 |
| 5. 응급은 `emergency_check()` 먼저 | 검색은 놓칠 수 있음 |

- 유사도 점수는 대부분 0.83~0.91에 몰려 있습니다. 고정 기준점("0.85 이상")보다 **순위**로 사용하세요.

---

## 9. 출처 및 라이선스

| 출처 | 라이선스 | 상업 이용 | 쓰는 곳 |
|---|---|---|---|
| 식품의약품안전처 e약은요 | 공공누리 1유형 | ✅ 가능 | 약 문서 |
| 식품의약품안전처 의약품 제품 허가정보 | 공공누리 1유형 | ✅ 가능 | 그래프 제품·성분, `drug_permit` |
| 식품의약품안전처 DUR 성분정보 | 공공누리 1유형 | ✅ 가능 | 그래프 금기, `dur_ingredient` |
| 식품의약품안전처 DUR 품목정보 | 공공누리 1유형 | ✅ 가능 | 그래프 `DUR_FLAGGED` |
| 국가건강정보포털 (질병관리청) | 공공누리 4유형 | ⚠️ 출처표시 + 비상업 + 변경금지 | `symptom_*` |
| 약학정보원 | 비상업적 참조 목적 | ⚠️ 비상업 한정 | 약 문서, `symptom_info` 일부 |

- 답변에는 `source_name`과 `source_url`(또는 `item_url`)을 함께 표시합니다.

---

## 10. S3 데이터 레이크 구조

```
s3://drug-rag-datalake-331145994962/
├── bronze/                                   ← 원본 (API 응답·크롤링 결과)
│   ├── api/
│   │   ├── public_data/YYYY-MM-DD/           ← e약은요
│   │   ├── drug_permit/{op}/YYYY-MM-DD/      ← 의약품 허가정보 (제품·주성분)
│   │   ├── dur/YYYY-MM-DD/                   ← DUR 품목정보
│   │   └── dur_ingredient/{dur_type}/YYYY-MM-DD/  ← DUR 성분정보
│   └── crawl/
│       ├── health_portal/YYYY-MM-DD/         ← 국가건강정보포털 ({system_code}_{brd_sid}.json)
│       └── health_kr/YYYY-MM-DD/             ← 약학정보원
├── silver/                                   ← 정제 JSON ({"count", "items": [...]})
│   ├── drugs/
│   │   ├── public_drug/                      ← e약은요 (+ structured_usage)
│   │   ├── health_kr_drug/                   ← 약학정보원
│   │   └── drug_permit/                      ← 허가정보 제품
│   ├── drug_ingredients/                     ← 제품별 주성분
│   ├── dur_ingredient/{dur_type}/            ← DUR 성분정보 7종
│   ├── dur_ingredient/code_map/              ← 원료코드 → DUR 성분코드 매핑
│   ├── dur_interactions/{dur_type}/          ← DUR 품목정보 7종 (제품 쌍)
│   ├── symptoms/
│   │   ├── health_portal/
│   │   └── health_kr_disease/
│   ├── drug_classes/                         ← 약효 계열 사전 (build_drug_classes.py --upload)
│   ├── label_interactions/                   ← 허가정보 병용 주의 (etl_label_interaction.py --upload)
│   ├── derived/{drug_lexicon,atc_inferred,herbal_ingredients}/  ← 그래프에서 만든 data/*.json 사본 (#191)
│   └── refined/                              ← doc_type별로 나눈 문서 (임베딩 입력)
│       ├── drugs/                            ← {source}_batch_NNNN.json
│       ├── symptoms/
│       └── symptoms_excluded/                ← 질환 문서에서 뺀 doc_id (#202)
└── gold/
    ├── reports/YYYY-MM-DD/                   ← silver_check·silver_compare·changes·silver_fingerprint·portal_crawl·graph_load·catalog_graph_diff·graph_check·change_summary
    ├── vector_{RUN_ID}/parts/                ← 임베딩 체크포인트 (parquet)
    └── pgvector_dump/
        └── YYYY-MM-DD/
            └── drug_rag_v3.dump              ← 벡터 DB 덤프 (PostgreSQL 15 형식). 가장 최근 날짜가 공개본
```

- 각 경로 아래에 `YYYY-MM-DD` 날짜 폴더가 있습니다. 현재 기준은 위 「데이터 기준일」 확인 방법을 따르며, ETL은 실행 날짜(`RUN_DATE`) 폴더만 읽습니다.
- 약학정보원(`health_kr`)은 2026-09-01 수집본을 그대로 사용합니다.
- S3 데이터는 서비스 개발에 필요하지 않습니다. 필요하면 DE 파트에 다운로드 링크를 요청하세요.
---

## 11. 수집 기준일과 파생물 갱신

### 11-1. 수집 기준일 (silver)

| 기준일 | 내용 | 비고 |
|---|---|---|
| 2026-10-22 | 이전 기준 수집본 | |
| 2026-12-31 | #189 새 수집본 (정기 실행의 첫 기준) | **현재 공개본** (#190: 벡터 덤프 `gold/pgvector_dump/2026-12-31/drug_rag_v2.dump` 238,534청크, AuraDB 재적재, 응답 `data_version` 2026-12-31) |

- 새 수집본과 이전 수집본 건수 비교: `PILLMATE_ENV=local python de/scripts/pipeline/compare_silver.py --base 2026-10-22 --new <RUN_DATE>`

### 11-2. 새로 수집할 때 순서

1. Airflow 띄우기 (`de/docker`, 프로젝트 이름 `pillmate-de`). 루트 `compose.yaml`과 포트가 겹치므로 루트는 먼저 `docker compose down`
   `docker compose --env-file ../../config/.env up -d` → `airflow-init`이 메타DB·관리자·풀을 만듦
2. `drug_rag_pipeline` 실행 (`run_date`를 넣어 고정). 수집 → ETL → `check_silver`·`compare_silver` → 파생물 → 그래프 한 번 적재 → 점검까지 DAG 한 번으로 끝난다 (#191)

| 순서 | DAG 작업 | 스크립트 | 결과 |
|---|---|---|---|
| 1 | `compare_silver` | `pipeline/compare_silver.py --upload` | `gold/reports/<날짜>/silver_compare.md` (허가정보 바로 앞 날짜와 건수 비교) |
| 2 | `derive_silver.build_drug_classes` | `checks/build_drug_classes.py --upload` | `data/drug_classes.json`, `docs/drug_classes.md`, `silver/drug_classes/<날짜>` |
| 3 | `derive_silver.label_interaction` | `etl/etl_label_interaction.py --review etl/reviews.csv --upload` | `silver/label_interactions/<날짜>` (계열 사전은 silver에서 읽음) |
| 4 | `load_graph_local` | `load_graph.py --reset --local` | 로컬 Neo4j, `gold/reports/<날짜>/graph_load_local.json` (적재 통계, 직전 대비 경고) |
| 5 | `derive_graph.*` | `pipeline/export_drug_lexicon.py`·`checks/build_atc_inferred.py`·`checks/build_herbal_ingredients.py` (`--target local --upload`) | `data/drug_lexicon.json`·`atc_inferred.json`·`herbal_ingredients.json`, `docs/`, `silver/derived/<이름>/<날짜>` |
| 6 | `diff_catalog_graph` | `pipeline/diff_catalog_graph.py --products-only --max-gap-ratio <max_catalog_gap>` | `gold/reports/<날짜>/catalog_graph_diff.{md,json}` (검색 대상 제품이 그래프에 없거나 성분 없는 비율) |
| 7 | `check_graph_local` | `pipeline/check_graph.py --target local` | `gold/reports/<날짜>/graph_check_local.json` |

3. DAG가 저장소(`/opt/airflow/repo` 마운트)의 `data/*.json`·`docs/`를 고쳐 둔다 → `git status`로 확인하고 브랜치·PR로 반영
4. 계열 사전(`build_drug_classes.py`)이나 검수 기록(`etl/reviews.csv`)만 바꿨을 때: `from_derive=true`, `run_date`=그 silver 날짜로 실행 → 수집·ETL·silver 검사를 건너뛰고 2번부터
5. 점검(`check_silver`, 약 이름 사전의 평가셋 이름 누락, `diff_catalog_graph`, `check_graph`)이 실패하면 DAG가 실패로 끝난다. 적재 통계 경고(`CONTAINS_염이름매칭연결`·code_map 원료 사라짐 등 30% 넘는 변화)는 실패시키지 않고 로그·리포트로 남긴다

PC에서 하나씩 돌릴 때(모두 `PILLMATE_ENV=local RUN_DATE=<날짜>`)는 위 스크립트를 같은 순서로. 그래프에서 만드는 5번은 `--target local`(로컬 `pillmate-de` Neo4j). 라벨 ETL로 사전 변경을 올리기 전에 CSV만 보려면 `--classes-file ../../data/drug_classes.json`(업로드 없이)

- 루트 compose의 Neo4j 볼륨은 `pillmate-de`의 `drug_graph`와 다르다. 파생물은 DE 그래프에서 만들고, 서비스 확인은 `make graph` 뒤
- PC에서 돌리면 셸의 `RUN_DATE`가 폴더 날짜가 됨. DAG 안에서는 모든 업로드가 DAG의 `RUN_DATE`를 씀. 2026-12-31 수집 때는 `load_graph.py`가 `config/.env`의 빈 `RUN_DATE=`로 덮어 2027-01-01 폴더에 올라가 옮김 (지금은 `override=False`로 고침)
- Windows Git Bash에서 출력을 파이프(`tee` 등)로 넘기면 `PYTHONUTF8=1` 필요 (cp949로 이모지 출력 실패)
- `data/safety_rules.json`·`symptom*.json`·`skip_phrases.json`은 손으로 관리하는 규칙이라 수집과 무관

### 11-3. 바뀐 개수 (2026-10-22 → 2026-12-31)

수집 (silver, `compare_silver.py`)

| 항목 | 2026-10-22 | 2026-12-31 | 차이 |
|---|---:|---:|---:|
| 허가 제품 전체 | 42,711 | 42,676 | -35 (-0.1%) |
| 일반의약품 (유효) | 8,566 | 8,575 | +9 |
| 전문의약품 (유효) | 26,588 | 26,613 | +25 |
| 취소·취하 | 7,557 | 7,488 | -69 |
| 허가 주성분 행 | 89,300 | 88,778 | -522 (-0.6%) |
| DUR 성분 병용금기 | 1,769 | 2,067 | +298 (+16.8%) |
| DUR 성분 임부금기 | 1,428 | 1,431 | +3 |
| DUR 성분 연령금기 | 229 | 259 | +30 (+13.1%) |
| DUR 성분 노인주의 | 106 | 140 | +34 (+32.1%) |
| DUR 성분 용량주의 / 투여기간주의 / 효능군중복 | 637 / 95 / 375 | 632 / 92 / 398 | -5 / -3 / +23 |
| DUR 원료코드 매핑 | 2,867 | 2,912 | +45 |
| DUR 품목 병용금기 (제품 쌍) | 788,796 | 786,048 | -2,748 (-0.3%) |
| DUR 품목 임부금기 / 연령금기 / 노인주의 | 15,982 / 2,576 / 1,973 | 16,031 / 2,784 / 2,299 | +49 / +208 / +326 |
| DUR 품목 용량주의 / 투여기간주의 / 효능군중복 | 6,604 / 648 / 7,052 | 6,393 / 525 / 7,093 | -211 / -123 (-19.0%) / +41 |
| e약은요 문서 | 4,726 | 4,732 | +6 |

파생물

| 파일 | 이전 | 2026-12-31 | 바뀐 점 |
|---|---:|---:|---|
| `data/drug_lexicon.json` 성분 / 제품 별칭 | 6,423 / 44,215 | 6,476 / 44,311 | +53 / +96 |
| `data/drug_classes.json` 계열 / 성분 | 79 / 1,620 | 79 / 1,622 | 25개 계열 구성 변경 (중추신경억제제 +4 −5 등) |
| `silver/label_interactions` 후보 | | 19,115 | `etl_label_interaction.py` v9 규칙·`reviews.csv` 검수 반영 |
| `data/atc_inferred.json` 추정 제품 | 314 | 306 | +38 / −46 (허가 ATC가 채워지거나 성분 구성이 바뀐 제품) |
| `data/herbal_ingredients.json` 한약재 성분 | 318 | 310 | +1 / −9 (작약가루·진피·황련·인삼 연조엑스 등) |

DUR 성분 코드 정리 (2026-12-31 수집에서 확인)

- 식약처가 염·수화물 이름의 DUR 성분을 기본 이름으로 합침 (로페라미드염산염 D000222 → 로페라미드 D001496 등 DUR 코드 26개 사라짐, 40개 생김). code_map에서도 원료코드 38개가 빠짐
- `load_graph.py`: code_map·이름으로 못 찾은 원료는 염 표기를 떼고 DUR 성분의 **대표 이름**과 같을 때만 연결(`CONTAINS_염이름매칭연결`). 원래 원료명은 그 성분의 별칭으로 남김
- 결과: 원료 126개·제품 행 1,272개(일반약 283)가 DUR 성분에 새로 연결 (라니티딘염산염 225·황산망간수화물 122·로페라미드염산염 20 등). 목록 확인은 `diag_salt.py` 방식으로
- 노인주의 성분이 34개 늘어남 (아세트아미노펜·졸피뎀·알프라졸람·코데인·옥시코돈 등). 나이를 모를 때 아세트아미노펜 제품도 CAUTION이 됨 → 평가 sym-09(몸살) rules 1순위가 감바로과립으로 바뀜

그래프 (`check_graph.py`, 로컬·AuraDB 같음, #190 `--reset` 재적재): Drug 42,711 · Ingredient 5,157 · CONTAINS 89,526 · CONTRAINDICATED_WITH 1,504 · RESTRICTED_FOR 1,529 · DUR_FLAGGED 20,487, 일반의약품 성분 연결 99.3%

### 11-4. 공개 순서 (재임베딩 → 로컬 비교 → 운영 교체, #190)

| 순서 | 할 일 | 결과 |
|---|---|---|
| 1 | Colab `de/colab/drug_rag_embedding_v2.ipynb` (`DATA_DATE` 비우면 `silver/drugs/drug_permit/` 최신 날짜) | `gold/vector_v2/<DATA_DATE>/parts/`, `gold/pgvector_dump/<DATA_DATE>/drug_rag_v2.dump` |
| 2 | 새 덤프를 다른 DB에 복원: `docker compose run --rm -e VECTOR_DB=drug_rag_new tools python pipeline/restore_vector_local.py` | 로컬 `drug_rag_new` |
| 3 | `PILLMATE_ENV=local python de/scripts/eval/compare_vector_dates.py --base-db drug_rag --new-db drug_rag_new` | `de/eval_results/compare_dates_*.md` (청크 수·원문서 수·검색 1순위) |
| 4 | 로컬 서비스 DB 교체: `make restore` (받아 둔 덤프 재사용) → `drug_rag_new`는 지움 | 로컬 `drug_rag` = 새 기준일 |
| 5 | `drug_rag_publish` `dry_run=true` → `dry_run=false`, `confirm=PUBLISH` (팀원 공지 뒤) | AuraDB·EC2 벡터 교체. `RUN_DATE` = 덤프 폴더 날짜 = silver 날짜 |
| 6 | 배포 주소 응답 `data_version`이 새 날짜인지 확인 (캐시 10분) | |

- 체크포인트는 수집 기준일마다 폴더가 따로다. 예전처럼 `gold/vector_v2/parts/` 하나면 새 수집본의 허가정보·DUR 파일(`batch_0000` 등 같은 이름)을 '이미 완료'로 건너뛰어 예전 임베딩이 그대로 들어간다
- 덤프 폴더는 실행 날짜가 아니라 `DATA_DATE`다. 공개 DAG가 덤프 폴더 날짜를 `RUN_DATE`로 써서 AuraDB 적재와 같은 silver를 읽는다
- 로컬 그래프를 `--reset` 없이 다시 적재하면 예전 적재의 노드가 남는다. #190 때 로컬이 염 이름 연결(#189) 전 상태(Ingredient 5,283: `M:` 원료 126개에 제품 1,272개 연결)라 AuraDB와 판정이 달랐다 → 비교·기준점 전에는 `make graph`(`--reset`)로 맞추고 `check_graph.py` 수를 AuraDB와 비교
- Airflow 이미지(2.9.1)의 시스템 루트 인증서에 AuraDB 인증서(SSL.com) 루트가 없어 TLS 검증이 실패한다 → `de/docker/docker-compose.yml`의 `SSL_CERT_FILE`(certifi). `neo4j+ssc://`로 검증을 끄지 않는다
- EC2 회원 DB(`pg_hba.conf`)는 위에서부터 처음 맞는 줄만 적용된다. 백엔드 컨테이너가 공인 IP로 접속하므로 `hostssl drug_app app_runtime 43.200.194.39/32` 줄이 `drug_app … reject` 줄보다 위에 있어야 한다

### 11-5. 질환 문서 분류와 벡터에서 빼기 (#202)

| 순서 | 할 일 | 결과 |
|---|---|---|
| 1 | `RUN_DATE=<날짜> PILLMATE_ENV=local python de/scripts/checks/check_symptom_docs.py` | `docs/symptom_docs.md`·`.csv` (분류별 수·제외 목록·검토할 항목) |
| 2 | `etl_doctype_refine.py --target symptoms` (DAG `refine_doctype`) | 질환만 `silver/refined/symptoms/<날짜>`, 뺀 doc_id는 `silver/refined/symptoms_excluded/<날짜>/health_portal_excluded.json` |
| 3 | 재임베딩 없이 벡터에서 빼기: `PILLMATE_ENV=local python de/scripts/pipeline/drop_vector_docs.py [--target ec2] [--dry-run]` | `drug_documents_v2`에서 그 doc_id의 조각만 DELETE (검색 중단 없음) |

- 규칙(`de/scripts/etl/symptom_kind.py`): 비질환 신호가 있을 때만 뺀다. 이름이 검사 꼴·'치료의 적응증' 구간 → 검사·시술, 실천 방법·제공 절차 등 구간이나 생활·건강정보 꼴 이름 → 생활·건강정보, 나머지 → 질환. 구간이 적은 질환·응급 페이지(동상·독극물 섭취·심낭염)는 남는다
- S3 덤프는 바꾸지 않으므로 같은 덤프로 다시 복원하면 뺀 문서가 돌아온다 → 복원 뒤 3번을 다시 실행. 다음 재임베딩부터는 silver에 없으므로 덤프에도 없다
- 2026-12-31 적용: symptom_info 16,471 → 12,782조각, symptom_redflag 697 → 632조각

### 11-6. 정기 실행·변경 감지·알림 (#192)

`drug_rag_pipeline`은 매주 일요일 02:00(KST, `SCHEDULE`)에 돈다. `catchup=False`라 PC가 꺼져 놓친 회차는 건너뛴다. 정기 실행의 `RUN_DATE`는 예약 시각(`data_interval_end`)의 날짜, 수동 실행은 실행한 날. 첫 정기 실행은 2027-01-03 02:00(`START_DATE` 2026-12-27 02:00 + 1주). `START_DATE`를 더 이르게 두면 `catchup=False`여도 배포하자마자 지난 구간 1회가 돈다

| 데이터 | 갱신 방식 | 비고 |
|---|---|---|
| DUR 성분·DUR 품목·허가정보·e약은요 | 전체 (회차마다 새 `RUN_DATE` 폴더) | 금기·허가 변경을 바로 반영 |
| 국가건강정보포털 | 증분 (`crawl_health_portal.py --incremental`) | 목록은 새로 받고, 직전 수집본에 있는 질환 페이지는 S3 복사, 새 질환만 크롤링. 마지막 전체 크롤링이 28일 넘으면 전체. `portal_full=true`면 항상 전체. 결과 `gold/reports/<날짜>/portal_crawl.json`(mode·base·full_date·stats) |

| DAG 작업 | 하는 일 | 실패하면 |
|---|---|---|
| `detect_changes` | `check_silver`의 원천마다 직전 날짜와 건수·내용 해시(항목 정렬 sha256, `etl_at` 등 실행 시각 필드 제외) 비교 → `gold/reports/<날짜>/changes.json`. 바뀐 원천이 없으면 그래프·파생물 단계를 건너뜀(ShortCircuit). `from_derive`·`force_derive`면 비교 생략 | 재시도 2회 |
| `change_summary` | 신규·삭제 품목·유효 일반의약품 증감·허가 취소 전환, 병용금기·병용 주의 간선 증감(`graph_check_local.json` 관계 수), 파생물 항목 수 → `change_summary.md`·`.json`, 알림. 건너뛴 회차에도 실행(`none_failed`) | 재시도 1회 |

- 재시도: 수집 3회(10분 → 20분 → 40분), 나머지 2회(5분 → 10분), 점검(`check_silver`·`export_drug_lexicon`·`diff_catalog_graph`·`check_graph_local`)은 0회
- 알림: `config/.env`의 `PILLMATE_ALERT_WEBHOOK`(Slack incoming webhook 또는 Discord webhook). 태스크가 마지막 재시도까지 실패하면 태스크·원인·로그·`gold/reports/<날짜>/` 링크, 성공하면 변경 요약. 비어 있으면 보내지 않음. 확인: `python de/scripts/pipeline/notify.py "테스트"`
- 의도적 실패 확인: `{"from_derive": true, "run_date": "2026-12-31", "max_catalog_gap": 0.001}`로 실행 → `diff_catalog_graph`(0.65% > 0.1%) 검증 실패 알림
- 바뀐 것은 코드·규칙뿐이고 데이터는 같으면 `detect_changes`가 건너뛰므로, 사전·검수 기록 변경은 `from_derive`, 그 밖은 `force_derive`
