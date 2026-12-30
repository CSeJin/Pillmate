"""응답 `data_version`: 지금 공개본 벡터 데이터의 기준일 (YYYY-MM-DD, #166).

1) 벡터 테이블 COMMENT `restored from gold/pgvector_dump/<날짜>/…dump` (restore_vector_local·publish_vector가 남김)
2) `data_version` 컬럼이 날짜 형식이면 그 값
3) 둘 다 없거나 DB에 접속하지 못하면 None
날짜는 코드에 두지 않는다. 데이터 교체 뒤에도 재시작 없이 바뀌도록 짧게만 캐시한다.
"""
from __future__ import annotations

import re
import threading
import time
from typing import Optional

from backend.services.medicines import TABLE, MedicineDatabaseUnavailable, medicine_repository

_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})")
_DUMP_DATE = re.compile(r"pgvector_dump/(\d{4}-\d{2}-\d{2})/")
TTL_SECONDS = 600
_lock = threading.Lock()
_cache: dict = {"at": None, "value": None}


def parse_data_version(comment: Optional[str], column: Optional[str]) -> Optional[str]:
    """테이블 COMMENT의 덤프 날짜 → data_version 컬럼의 날짜 → None."""
    if m := _DUMP_DATE.search(comment or ""):
        return m.group(1)
    if m := _DATE.fullmatch((column or "").strip()):
        return m.group(1)
    return None


def _read() -> Optional[str]:
    with medicine_repository() as repo:
        comment = repo._rows("SELECT obj_description(to_regclass(%s), 'pg_class') AS c", (TABLE,))
        column = repo._rows(f"SELECT data_version AS v FROM {TABLE} WHERE data_version IS NOT NULL LIMIT 1", ())
    return parse_data_version(comment[0]["c"] if comment else None, column[0]["v"] if column else None)


def current_data_version(now=time.monotonic) -> Optional[str]:
    with _lock:
        at = _cache["at"]
        if at is not None and now() - at < TTL_SECONDS:
            return _cache["value"]
    try:
        value = _read()
    except (MedicineDatabaseUnavailable, Exception):   # 기준일을 못 읽어도 상담 응답은 막지 않는다
        value = None
    with _lock:
        _cache.update(at=now(), value=value)
    return value
