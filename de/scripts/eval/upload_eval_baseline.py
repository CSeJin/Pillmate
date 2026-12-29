"""평가셋과 기준점 결과를 S3 gold/eval/<버전>/에 올린다 (#45, #84).

사용:  PILLMATE_ENV=local python de/scripts/eval/upload_eval_baseline.py evaluation/results/<날짜-시각>.md [--version eval-v4]

평가셋·정답 파일은 태그 뒤 고치지 않으므로 이미 있으면 건너뛰고, 결과 파일이 이미 있을 때만 멈춘다 (#136).
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
VERSIONS = ("eval-v1", "eval-v2", "eval-v3", "eval-v4")
DEFAULT_VERSION = "eval-v4"


def plan(result_md: Path, version: str = DEFAULT_VERSION) -> list[tuple[Path, str]]:
    """올릴 (파일, S3 키) 목록. 결과는 md와 같은 이름의 json을 함께 올린다."""
    prefix = f"gold/eval/{version}"
    n = version.split("-v")[-1]
    files = [(ROOT / "evaluation" / name, f"{prefix}/{name}")
             for name in (f"eval-v{n}.json", f"qrels-v{n}.json")]
    files += [(p, f"{prefix}/results/{p.name}") for p in (result_md, result_md.with_suffix(".json"))]
    return files


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("result_md", type=Path)
    ap.add_argument("--version", choices=VERSIONS, default=DEFAULT_VERSION)
    ap.add_argument("--force", action="store_true", help="이미 있는 키를 덮어쓰고, -dirty 결과도 올린다")
    args = ap.parse_args(argv)

    files = plan(args.result_md, args.version)
    missing = [str(p) for p, _ in files if not p.is_file()]
    if missing:
        print(f"파일이 없습니다: {', '.join(missing)}")
        return 1
    if "-dirty" in args.result_md.read_text(encoding="utf-8")[:1000] and not args.force:
        print("수정된 작업 트리에서 잰 결과(-dirty)라 기준점으로 올리지 않습니다.")
        return 1

    sys.path.insert(0, str(ROOT / "de" / "scripts"))
    from utils_s3 import BUCKET, get_s3_client, key_exists

    if not BUCKET:
        print("S3_BUCKET이 설정되지 않았습니다 (config/.env).")
        return 1
    existing = {key for _, key in files if key_exists(key)}
    results = [key for _, key in files if key in existing and "/results/" in key]
    if results and not args.force:
        print(f"이미 있어 올리지 않습니다: {', '.join(results)}")
        return 1
    files = [(p, k) for p, k in files if args.force or k not in existing]   # 고정된 평가셋·정답은 다시 올리지 않는다
    for key in sorted(k for k in existing if "/results/" not in k and not args.force):
        print(f"이미 있음(건너뜀): {key}")

    client = get_s3_client()
    for path, key in files:
        client.put_object(Bucket=BUCKET, Key=key, Body=path.read_bytes())
        print(f"s3://{BUCKET}/{key}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
