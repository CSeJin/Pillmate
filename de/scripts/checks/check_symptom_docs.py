"""질환 문서 분류 점검 (#202): silver/symptoms 문서를 질환 / 검사 / 생활·건강정보로 나눠 세기.

분류 규칙은 de/scripts/etl/symptom_kind.py (symptom-kind-v1). ETL(etl_doctype_refine.py v3)과 같은 함수를 씀.
S3만 읽고 아무것도 올리지 않는다.

실행: PILLMATE_ENV=local python de/scripts/checks/check_symptom_docs.py
      결과: docs/symptom_docs.md, docs/symptom_docs.csv (이름별 분류·근거·구간 이름)
"""
from __future__ import annotations

import csv
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "de" / "scripts"))
sys.path.insert(0, str(ROOT / "de" / "scripts" / "etl"))
from etl_doctype_refine import clean_text, latest_keys, portal_kinds  # noqa: E402
from symptom_kind import DISEASE, KIND_LABELS, KIND_VERSION, disease_sections, section_titles  # noqa: E402
from utils_s3 import download_json  # noqa: E402

OUT_MD = ROOT / "docs" / "symptom_docs.md"
OUT_CSV = ROOT / "docs" / "symptom_docs.csv"
PORTAL, KPIC = "silver/symptoms/health_portal/", "silver/symptoms/health_kr_disease/"


def load(prefix: str) -> tuple[list, str]:
    keys = latest_keys(prefix)
    items = [it for k in keys for it in download_json(k).get("items", [])]
    date = keys[0].split("/")[-2] if keys else "-"
    return items, date


def main() -> int:
    portal, pdate = load(PORTAL)
    kpic, kdate = load(KPIC)
    kinds = portal_kinds(portal)

    by_name = defaultdict(lambda: {"docs": 0, "redflag": 0, "system": "", "titles": []})
    for it in portal:
        m = it.get("metadata", {}) or {}
        r = by_name[clean_text(m.get("name", ""))]
        r["docs"] += 1
        r["redflag"] += bool(m.get("has_redflag"))
        r["system"] = r["system"] or m.get("system_code", "")
        r["titles"] += [t for t in section_titles(it.get("text", "")) if t not in r["titles"]]

    kind_names = Counter(kinds[n][0] for n in by_name)
    kind_docs, kind_red = Counter(), Counter()
    sys_kind = defaultdict(Counter)
    for n, r in by_name.items():
        k = kinds[n][0]
        kind_docs[k] += r["docs"]
        kind_red[k] += r["redflag"]
        sys_kind[r["system"] or "-"][k] += 1

    L = [f"# 질환 문서 분류 ({KIND_VERSION})", "",
         f"- 생성: {datetime.now():%Y-%m-%d %H:%M} · `de/scripts/checks/check_symptom_docs.py`",
         f"- 원천: 국가건강정보포털 `{PORTAL}{pdate}` · 약학정보원 질병정보 `{KPIC}{kdate}`(분류 안 함, 모두 질환)",
         "- 규칙: 특별 페이지 → 질환 / 이름이 검사 꼴·'치료의 적응증' 구간 → 검사·시술 / 실천 방법·제공 절차 등 구간, "
         "생활·건강정보 꼴 이름 → 생활·건강정보 / 증상 없이 검사 안내 구간 → 검사·시술 / 나머지 → 질환 "
         "(`de/scripts/etl/symptom_kind.py`). 비질환 신호가 있을 때만 뺀다",
         "- ETL `etl_doctype_refine.py` v3가 질환만 `silver/refined/symptoms`에 남기고, 뺀 doc_id는 "
         "`silver/refined/symptoms_excluded/health_portal_excluded.json`", "",
         "## 국가건강정보포털", "", "| 분류 | 이름 | 문서 | 위험 신호 문서 |", "|---|---:|---:|---:|"]
    for k in (DISEASE, "exam", "health_info"):
        L.append(f"| {KIND_LABELS[k]} | {kind_names[k]:,} | {kind_docs[k]:,} | {kind_red[k]:,} |")
    L += [f"| **합계** | {len(by_name):,} | {len(portal):,} | {sum(kind_red.values()):,} |", "",
          f"약학정보원 질병정보 문서 {len(kpic):,}건 (모두 질환)", "",
          "### 신체계통별 (이름 수)", "", "| 계통 | 질환 | 검사 | 생활·건강정보 |", "|---|---:|---:|---:|"]
    for s in sorted(sys_kind):
        c = sys_kind[s]
        L.append(f"| {s} | {c[DISEASE]} | {c['exam']} | {c['health_info']} |")

    def rows(pred):
        return sorted((n for n in by_name if pred(n)), key=lambda n: (by_name[n]["system"], n))

    for k in ("exam", "health_info"):
        L += ["", f"## 제외: {KIND_LABELS[k]}", "", "| 계통 | 이름 | 근거 | 문서(위험 신호) | 구간 이름 |", "|---|---|---|---|---|"]
        for n in rows(lambda n, k=k: kinds[n][0] == k):
            r = by_name[n]
            L.append(f"| {r['system']} | {n} | {kinds[n][1]} | {r['docs']}({r['redflag']}) | {' · '.join(r['titles'][:8])} |")
    # 검토용: 질환 구간(증상·원인…)이 하나도 없는데 남은 항목 (구간이 적은 질환·응급 페이지 또는 놓친 비질환)
    L += ["", "## 검토: 질환 구간 없이 질환으로 남은 항목", "", "| 계통 | 이름 | 구간 이름 |", "|---|---|---|"]
    for n in rows(lambda n: kinds[n][0] == DISEASE and not disease_sections(by_name[n]["titles"])
                  and kinds[n][1] != "특별 페이지"):
        L.append(f"| {by_name[n]['system']} | {n} | {' · '.join(by_name[n]['titles'][:8])} |")

    OUT_MD.write_text("\n".join(L) + "\n", encoding="utf-8")
    with OUT_CSV.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["system_code", "name", "kind", "reason", "docs", "redflag_docs", "titles"])
        for n in rows(lambda n: True):
            r = by_name[n]
            w.writerow([r["system"], n, kinds[n][0], kinds[n][1], r["docs"], r["redflag"], " · ".join(r["titles"])])
    print(f"포털 이름 {len(by_name):,} → 질환 {kind_names[DISEASE]:,} · 검사 {kind_names['exam']:,} · "
          f"생활·건강정보 {kind_names['health_info']:,} / 문서 {len(portal):,} 중 제외 {len(portal) - kind_docs[DISEASE]:,}")
    print(f"보고서: {OUT_MD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
