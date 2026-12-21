# 브랜치 전략: main + 작업 브랜치

혼자 개발하는 기준입니다. `main`은 항상 테스트가 통과하고 배포할 수 있는 상태로 둡니다.

## 브랜치

| 이름 | 용도 | 예 |
| --- | --- | --- |
| `main` | 기준 브랜치. 직접 push 금지, PR로만 합침 | |
| `feature/<이슈번호>-<요약>` | 새 기능 | `feature/12-graph-only-safety` |
| `fix/<이슈번호>-<요약>` | 버그 수정, 회귀 테스트 통과시키기 | `fix/4-ibuprofen-mtx-ban` |
| `test/<이슈번호>-<요약>` | 테스트만 추가 (회귀 테스트로 문제 고정 등) | `test/6-regression-ban` |
| `chore/<요약>` | 구조·설정·문서·CI | `chore/ci` |
| `data/<요약>` | DE 데이터 재수집·그래프 재적재처럼 데이터가 바뀌는 작업 | `data/2027-01-silver` |

- 팀 저장소(upstream)의 `AI_dev`, `DE_fix`, `develop`, `debug`는 모두 `main`에 이미 합쳐져 있습니다(앞선 커밋 0개). 이 저장소에서는 더 쓰지 않습니다.
- 브랜치는 이슈 하나에 하나. PR 본문에 `Closes #번호`를 적으면 합칠 때 이슈가 닫힙니다.

## 흐름

1. 이슈 생성 (템플릿: 작업 / 회귀 테스트)
2. `git switch -c fix/4-ibuprofen-mtx-ban main`
3. 커밋 → push → `main`으로 PR
4. CI(`test`) 통과 확인 → **Squash and merge** → 브랜치 삭제

커밋 메시지는 지금처럼 `feat:`, `fix:`, `refactor:`, `chore:`, `test:`, `docs:` 접두사를 씁니다.

## main 보호 규칙 (GitHub 설정, 1회)

Settings → Rules → Rulesets → New ruleset → **Import a ruleset** → `.github/rulesets/main.json`

- 삭제·강제 push 금지
- PR 필수 (승인 0명: 혼자라 본인 PR을 합칠 수 있게), 병합 방식은 squash만
- 필수 상태 검사 `test`, 최신 main 기준으로 통과해야 함

필수 검사 `test`는 `.github/workflows/ci.yml`이 main에 들어간 뒤 첫 실행부터 인식됩니다. 규칙은 CI가 main에 합쳐진 다음 가져오세요.

Settings → General → Pull Requests에서 **Allow squash merging**만 켜고, **Automatically delete head branches**도 켜 두면 흐름과 맞습니다.
