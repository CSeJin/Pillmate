#!/usr/bin/env bash
# ============================================================
# backend_mem.sh — 백엔드 컨테이너 프로세스별 메모리 (#196)
# ============================================================
# 사용 (EC2): ops/backend_mem.sh
# 역할: API(uvicorn) / 임베딩(E5, 환경변수에 임베딩 주소 없음) / 엔진(주소 있음) / 기타(resource_tracker 등)
# 엔진 수(CHAT_MAX_WORKERS)를 정할 때: 임베딩 1개 + 엔진 N개 + PostgreSQL shared_buffers가 메모리 안에 들어가야 한다
# ============================================================
set -euo pipefail
NAME="${1:-pillmate-backend}"
docker exec -i "$NAME" python - <<'PY'   # -i: 표준 입력(아래 스크립트)을 넘긴다
import os
rows = []
for pid in sorted((p for p in os.listdir("/proc") if p.isdigit()), key=int):
    try:
        cmd = open(f"/proc/{pid}/cmdline", "rb").read().replace(b"\0", b" ").decode(errors="replace")
        env = open(f"/proc/{pid}/environ", "rb").read()
        rss = next(int(l.split()[1]) for l in open(f"/proc/{pid}/status") if l.startswith("VmRSS:"))
    except (OSError, StopIteration):
        continue
    if "python" not in cmd and "uvicorn" not in cmd:
        continue
    if "uvicorn" in cmd:
        role = "API"
    elif "resource_tracker" in cmd:
        role = "기타"
    elif "spawn_main" in cmd:
        role = "엔진" if b"PILLMATE_EMBED_ADDRESS=" in env else "임베딩"
    else:
        continue      # 이 스크립트 자신
    rows.append((role, int(pid), rss // 1024))
total = 0
for role, pid, mb in rows:
    total += mb
    print(f"{role:<6} pid {pid:<6} {mb:>6} MB")
print(f"합계          {total:>6} MB")
PY
free -m | awk 'NR<=2'
