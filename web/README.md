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
│       └── (protected)/      # 로그인 보호: chat · graph · pharmacy(카카오맵 #170) · profile
│   └── signup/kakao/         # 카카오 첫 로그인 동의 화면 (#182)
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

## 배포 (Vercel + EC2 백엔드, #174)

웹은 Vercel, 백엔드는 EC2 컨테이너. 브라우저는 Vercel 주소의 `/api/*`만 부르고 Vercel이 `BACKEND_URL`로 넘기므로 로그인 쿠키는 Vercel 주소의 1st-party 쿠키가 된다.

| 위치        | 설정                                                                                                           | 값                                                                                                                          |
| ----------- | -------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| Vercel      | Root Directory                                                                                                 | `web`                                                                                                                       |
| Vercel      | Framework                                                                                                      | Next.js (자동)                                                                                                              |
| Vercel      | `BACKEND_URL`                                                                                                  | `http://<EC2 공인 IP>:8000` (끝 `/` 없이). rewrites가 빌드 때 읽으므로 바꾸면 다시 배포                                     |
| EC2         | `APP_ALLOWED_ORIGINS`                                                                                          | Vercel 주소 (예: `https://pillmate-web.vercel.app`). POST 출처 확인에 쓰인다                                                |
| EC2         | `APP_COOKIE_SECURE`                                                                                            | `true`                                                                                                                      |
| Vercel      | `NEXT_PUBLIC_KAKAO_JS_KEY`                                                                                     | 카카오 JavaScript 키 (약국 지도, #170). 빌드 때 들어가므로 바꾸면 다시 배포                                                 |
| EC2         | `KAKAO_REST_API_KEY` · `KAKAO_CLIENT_SECRET` · `KAKAO_REDIRECT_URI` · `KAKAO_ADMIN_KEY`                        | 약국 검색·카카오 로그인(#182). Redirect URI = `https://<Vercel 주소>/api/auth/kakao/callback`, Admin 키는 탈퇴 때 연결 해제 |
| 카카오 콘솔 | REST API 키 → 리다이렉트 URI·클라이언트 시크릿 / JavaScript 키 → SDK 도메인 / 카카오맵·카카오 로그인 사용 설정 | localhost는 등록되지 않아 지도·카카오 로그인은 배포 주소에서만 확인                                                         |
| EC2         | 보안 그룹                                                                                                      | 인바운드 TCP 8000                                                                                                           |

EC2 백엔드 실행 (저장소 루트, 설정은 `config/.env` 하나):

```bash
docker build -f docker/backend.Dockerfile -t pillmate-backend .
docker run -d --name pillmate-backend --restart unless-stopped \
  --env-file config/.env -p 8000:8000 -v pillmate-models:/models -e HF_HOME=/models pillmate-backend
docker logs -f pillmate-backend    # "LLM 사용 가능" 확인
```

- 회원 DB migration(V003 등)은 배포 전에 적용: `de/db/app/migrate.sh --status`로 확인 → `./migrate.sh` (`de/db/app/README.md`)
- 메모리 4GB 서버는 `CHAT_MAX_WORKERS=1` (엔진 프로세스마다 E5-large 약 2.3GB). 동시에 두 번째 상담이 오면 "서버 사용 중"
- 진행 이벤트(동작 과정 패널)는 API 프로세스 메모리에 있으므로 workers 1(기본값)로 둔다
- `compose.yaml`은 로컬 재현용(DB 주소를 로컬 컨테이너로 덮어씀)이라 EC2에서는 쓰지 않는다
- Vercel CDN은 백엔드 응답을 최대 120초 기다린다. 백엔드 상담 한도도 120초라 그보다 길면 `unreachable`로 보인다
- 컨테이너 없이: `pip install -r requirements.txt` → `uvicorn backend.main:app --host 0.0.0.0 --port 8000`
