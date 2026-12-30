# Pillmate web

새 프런트 (Next.js 16 App Router + TypeScript). 5단계 #167에서 뼈대를 만들고, 화면은 #168~#171에서 채운다.

## 실행

```bash
cd web
npm install
npm run dev                     # http://localhost:3000
```

- 백엔드는 따로 띄운다: 저장소 루트에서 `make dev`(로컬 DB) 또는 `python run_local.py` (http://127.0.0.1:8001)
- 브라우저는 같은 출처 `/api/*`만 부르고, Next 서버가 `BACKEND_URL`(기본 `http://127.0.0.1:8001`)로 넘긴다. 다른 주소면 `BACKEND_URL=http://127.0.0.1:8000 npm run dev`
- 백엔드 `APP_ALLOWED_ORIGINS`에 웹 주소가 있어야 로그인·채팅 같은 POST가 통과한다 (기본값에 `http://localhost:3000` 포함)
- `/api` 프록시 시간 제한은 130초(`next.config.ts` `experimental.proxyTimeout`). Next 기본 30초면 상담이 끝나기 전에 끊겨(`socket hang up`) "백엔드 서버에 연결할 수 없습니다"가 뜬다. `next.config.ts`를 바꾸면 `npm run dev`를 다시 시작한다
- "백엔드 서버에 연결할 수 없습니다"가 뜨면 `.next/dev/logs/next-development.log`의 `Failed to proxy …` 줄로 원인(ECONNREFUSED = 백엔드 꺼짐·포트 다름, socket hang up = 시간 초과)을 본다

## 명령

| 명령                              | 내용                                                                  |
| --------------------------------- | --------------------------------------------------------------------- |
| `npm run dev` · `build` · `start` | 개발 서버 · 빌드 · 빌드 결과 실행                                     |
| `npm run lint`                    | ESLint (Next core-web-vitals + TypeScript, Prettier와 겹치는 규칙 끔) |
| `npm run typecheck`               | `tsc --noEmit`                                                        |
| `npm run format` · `format:check` | Prettier                                                              |
| `npm run test`                    | Vitest + Testing Library (jsdom)                                      |
| `npm run check`                   | lint + typecheck + format:check + test (PR 전에)                      |
| `npm run gen:api`                 | `../docs/api/openapi.json` → `src/api/pillmate-api.d.ts`              |

## 구조

```
src/
├── app/
│   ├── layout.tsx            # AuthProvider, 전역 스타일, icon.png(파비콘)
│   ├── login/                # 로그인 (로그인 뒤 ?next= 경로로)
│   └── (shell)/              # 왼쪽 메뉴바(기본 닫힘, + 버튼으로 열기)
│       ├── page.tsx          # 메인: 워드마크·소개·상담 시작·캡슐 그림·주의 문구 (로그인 없이 보임)
│       └── (protected)/      # 로그인 보호: chat · graph · pharmacy · profile
├── components/               # AppShell · Sidebar · RequireAuth · PagePlaceholder
├── lib/
│   ├── api.ts                # API 클라이언트 (쿠키, CSRF, 시간 초과, 오류 종류)
│   ├── auth.tsx              # 로그인 상태 (/api/auth/me · login · logout)
│   ├── copy.ts               # 고정 안내 문장 (주의 문구)
│   ├── risk.ts               # risk_label → 위험도 색 토큰
│   └── nav.ts                # 왼쪽 메뉴 (proxy.ts matcher와 같아야 함)
├── proxy.ts                  # 로그인 쿠키 없으면 /login?next=… (Next 16에서 middleware → proxy)
├── styles/tokens.css         # 디자인 토큰 (메인 #356e2c, 노션 5단계 색상표, 위험도 색)
└── api/pillmate-api.d.ts     # 생성 파일. 직접 고치지 않는다
public/brand/                 # 노션 5단계 로고: wordmark.png(PILLMATE) · capsule.png(말풍선 캡슐)
```

- 복약 일정 화면은 두지 않는다. 일반의약품 설명만으로 복약 일정을 정할 수 없다 (#172)
- 로고는 노션 원본에서 흰 배경을 투명으로 바꾸고 여백을 자른 것이다. 원본이 바뀌면 같은 방식으로 다시 만든다

## API 클라이언트 규칙

- 응답 타입은 `components["schemas"]["ChatReply"]` 등 생성 타입만 쓴다. 백엔드 응답 모델(`backend/schemas/chat.py`)을 바꾸면 `docs/api/openapi.json`을 다시 만들고(`python -m backend.openapi_export`) `npm run gen:api`
- 오류는 `ApiError.kind`로 처리한다

| kind                                                                | 상황                                             | 화면                                 |
| ------------------------------------------------------------------- | ------------------------------------------------ | ------------------------------------ |
| `unauthorized`                                                      | 401 로그인 필요·만료                             | 로그인 화면으로                      |
| `busy`                                                              | 503, 409 `busy`·`processing`                     | "서버 사용 중" 안내, 다시 시도       |
| `timeout`                                                           | 504, 클라이언트 시간 초과(기본 15초, 상담 130초) | "시간 초과" 안내, 다시 시도          |
| `conflict`                                                          | 그 밖의 409 (`profile_changed` 등)               | `code`로 분기                        |
| `unreachable`                                                       | JSON이 아닌 5xx (Next 프록시가 백엔드에 못 닿음) | "백엔드에 연결할 수 없음", 다시 시도 |
| `forbidden` · `rate_limited` · `bad_request` · `network` · `server` | 403 · 429 · 4xx · 연결 실패 · 5xx                | `message` 표시                       |

- GET이 아닌 요청에는 로그인·`/api/auth/me`에서 받은 CSRF 토큰을 `x-csrf-token`으로 붙인다 (`setCsrfToken`)

## 배포 (Vercel 미리보기)

| 설정                         | 값                                                                                    |
| ---------------------------- | ------------------------------------------------------------------------------------- |
| Root Directory               | `web`                                                                                 |
| Framework                    | Next.js (자동)                                                                        |
| 환경변수 `BACKEND_URL`       | 공개된 백엔드 주소 (Preview·Production). rewrites가 빌드 때 읽으므로 바꾸면 다시 배포 |
| 백엔드 `APP_ALLOWED_ORIGINS` | Vercel 주소 추가 (예: `https://pillmate-web.vercel.app`)                              |
| 백엔드 `APP_COOKIE_SECURE`   | `true` (https)                                                                        |

백엔드가 공개되기 전(#174)에는 미리보기에서 화면·라우팅만 확인된다. 로그인은 로컬에서 확인한다.
