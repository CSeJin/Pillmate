# 0단계: 기준선 고정 — 이슈 초안

노션 「0단계: 기준선 고정」(2026-12-21 ~ 12-27)의 할 일을 GitHub 이슈로 옮긴 것입니다. 각 블록의 제목·본문을 그대로 붙여 넣으면 됩니다.

**먼저 만들 것**
- Settings → General → Features → **Issues** 켜기 (지금 꺼져 있음)
- 마일스톤: `0단계: 기준선 고정`, 마감 2026-12-27
- 라벨: `task`, `regression`, `DE`, `AI`, `WEB`, `운영` (task·regression은 이슈 템플릿이 자동으로 붙임)

모든 이슈에 마일스톤 `0단계: 기준선 고정`을 지정합니다.

---

## 1. 브랜치 전략과 CI 정리

라벨: `task`, `운영`

```markdown
### 목표
팀 저장소에 기대던 브랜치 운영을 끊고, 혼자서도 main이 항상 테스트를 통과하는 상태를 유지한다.

### 할 일
- [x] 파트별 브랜치(AI_dev, DE_fix, develop) main 반영 여부 확인 → 모두 반영됨
- [x] 저장소 구조 개편 (refactor/repo-structure)
- [ ] CI(`.github/workflows/ci.yml`)·PR·이슈 템플릿 추가
- [ ] main 보호 규칙 적용 (`.github/rulesets/main.json` 가져오기)
- [ ] 브랜치 전략 문서 `docs/github/BRANCHING.md`

### 완료 기준
- PR에서 CI `test`가 돌고, 통과해야만 main에 합쳐짐
- main에 직접 push가 막힘
```

## 2. 로컬 재현 환경: Docker Compose로 백엔드 + Neo4j + pgvector 기동

라벨: `task`, `DE`, `운영`

```markdown
### 목표
EC2·AuraDB 없이도 내 PC에서 전체 서비스를 띄워 디버깅하고 테스트할 수 있다.

### 할 일
- [ ] `de/docker/docker-compose.yml` 경로 변경(`../../config/.env`) 후 기동 확인
- [ ] compose에 백엔드 서비스 추가 (`uvicorn backend.main:app`), Neo4j·pgvector와 같은 네트워크
- [ ] `make restore`: S3 `gold/pgvector_dump/<날짜>/` 덤프 → 로컬 pgvector 복원
- [ ] 로컬 Neo4j 적재: `load_graph.py --reset --local`
- [ ] README에 실행 절차 기록

### 완료 기준
- 새로 clone한 상태에서 README 절차만으로 백엔드가 로컬 Neo4j·pgvector에 붙어 상담 1건 응답
```

## 3. 환경변수 템플릿 정리

라벨: `task`, `운영`

```markdown
### 목표
필요한 키를 템플릿 하나에서 모두 확인할 수 있다.

### 할 일
- [x] `config/.env.example` 하나로 통합 (OpenAI, Neo4j/AuraDB, pgvector, 회원 DB, S3, 공공 API, EC2)
- [ ] 로컬 compose용 값(로컬 Neo4j·pgvector 주소) 예시 추가 — 2번 이슈와 함께
- [ ] 실제 `config/.env`와 키 목록 비교해 빠진 키 확인

### 완료 기준
- `config/.env.example`만 보고 `config/.env`를 채워 로컬·서버 모두 실행됨
```

## 4. 회귀 테스트: 이부프로펜 + 메토트렉세이트 → BAN

라벨: `regression`, `AI`, `DE`

```markdown
### 질문
이부프로펜과 메토트렉세이트 같이 먹어도 돼?

### 기대 판정
BAN (병용금기)

### 완료 기준
- [ ] `tests/regression/`에 테스트 추가 (지금은 실패해도 됨)
- [ ] 판정이 그래프(Neo4j) 경로에서 나옴
- [ ] 테스트 통과 (1단계에서)
```

## 5. 회귀 테스트: 와파린 복용 중 타이레놀 → CAUTION 보통

라벨: `regression`, `AI`, `DE`

```markdown
### 질문
타이레놀 같이 먹어도 돼?

### 사용자 조건
복용 중인 약: 와파린

### 기대 판정
CAUTION, 심각도 보통 (아세트아미노펜–와파린 병용 주의)

### 완료 기준
- [ ] `tests/regression/`에 테스트 추가 (지금은 실패해도 됨)
- [ ] 복용약을 프로필에서 읽어 그래프로 판정
- [ ] 테스트 통과 (1단계에서)
```

## 6. 회귀 테스트: 질문 표현이 달라도 같은 판정·형식

라벨: `regression`, `AI`

```markdown
### 질문 (세 표현)
1. 약 이름만 나열: "이부프로펜 메토트렉세이트"
2. "메토트렉세이트 먹는데 이부프로펜 먹어도 돼?"
3. "이부프로펜이랑 메토트렉세이트 같이 먹어도 돼?"

### 기대
세 표현 모두 같은 판정(BAN)과 같은 답변 형식(판정·근거·출처)

### 완료 기준
- [ ] 세 표현을 묶은 매개변수 테스트를 `tests/regression/`에 추가 (지금은 실패해도 됨)
- [ ] 테스트 통과 (1단계에서)
```

## 7. 현재 지표 기록

라벨: `task`, `운영`

```markdown
### 목표
이후 단계의 개선을 숫자로 비교할 기준점을 남긴다.

### 할 일
- [ ] 그래프 판단 경로 응답 시간 (현재 1~2초로 파악) 재측정
- [ ] RAG 추천 경로 응답 시간 측정
- [ ] 동시 처리 한계 확인 (작업자 2개)
- [ ] 회귀 테스트 실패 수 (4~6번 추가 후)
- [ ] 노션 0단계 「기준 지표」 표 갱신

### 완료 기준
- 네 항목 모두 값이 채워짐 (측정 방법·날짜 포함)
```

## 8. 로드맵 단계를 GitHub에 연결

라벨: `task`, `운영`

```markdown
### 목표
노션 로드맵 단계와 GitHub 이슈를 한쪽에서 따라갈 수 있다.

### 할 일
- [ ] 1~6단계 마일스톤 생성 (노션 기간과 같은 마감일)
- [ ] GitHub Projects 보드 생성, 열: 할 일 / 진행 중 / 완료
- [ ] 노션 각 단계 페이지에 마일스톤 링크 추가

### 완료 기준
- 노션 단계 ↔ GitHub 마일스톤이 서로 링크됨
```
