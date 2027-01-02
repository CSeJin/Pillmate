"""
[PIPELINE] 알림 보내기 (#192) — Slack·Discord 웹훅
=====
환경변수 PILLMATE_ALERT_WEBHOOK (config/.env). 비어 있으면 보내지 않고 로그만 남긴다 (DAG를 실패시키지 않음).
  Slack incoming webhook : {"text": ...}
  Discord webhook        : {"content": ...} (주소에 discord가 있으면)
표준 라이브러리만 쓴다 (Airflow 콜백에서 import).

사용:
  python pipeline/notify.py "테스트 메시지"
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request

WEBHOOK_ENV = "PILLMATE_ALERT_WEBHOOK"
MAX_LEN = 1900          # Discord 2,000자 제한 안쪽


def report_links(run_date: str) -> str:
    """gold/reports/<날짜>/ 위치 (S3 콘솔 링크 + s3:// 경로)"""
    bucket = os.getenv("S3_BUCKET", "")
    region = os.getenv("AWS_DEFAULT_REGION", "ap-northeast-2")
    prefix = f"gold/reports/{run_date}/"
    return (f"https://s3.console.aws.amazon.com/s3/buckets/{bucket}?region={region}&prefix={prefix}"
            f"\ns3://{bucket}/{prefix}")


def payload(url: str, text: str) -> dict:
    text = text if len(text) <= MAX_LEN else text[:MAX_LEN - 1] + "…"
    return {"content": text} if "discord" in url else {"text": text}


def send(text: str, url: str | None = None, timeout: int = 10) -> bool:
    url = url if url is not None else os.getenv(WEBHOOK_ENV, "")
    if not url:
        print(f"[notify] {WEBHOOK_ENV} 없음 → 보내지 않음\n{text}", file=sys.stderr)
        return False
    req = urllib.request.Request(url, data=json.dumps(payload(url, text)).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "User-Agent": "pillmate-airflow"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return 200 <= r.status < 300
    except Exception as e:      # 알림 실패가 DAG 결과를 바꾸지 않게
        print(f"[notify] 전송 실패: {e}", file=sys.stderr)
        return False


if __name__ == "__main__":
    ok = send(" ".join(sys.argv[1:]) or "Pillmate 알림 테스트")
    print("보냄" if ok else "못 보냄")
    sys.exit(0 if ok else 1)
