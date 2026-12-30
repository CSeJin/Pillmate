"""OpenAPI 스키마를 파일로 내보낸다 (#166). 프런트는 이 파일에서 TypeScript 타입을 만든다.

  python -m backend.openapi_export docs/api/openapi.json
  npx openapi-typescript@7 docs/api/openapi.json -o docs/api/pillmate-api.d.ts
"""
import json
import sys
from pathlib import Path


def export(path: str) -> None:
    from backend.main import app
    spec = app.openapi()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(spec, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    export(sys.argv[1] if len(sys.argv) > 1 else "docs/api/openapi.json")
