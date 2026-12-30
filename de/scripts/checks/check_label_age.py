"""
허가정보 제품별 연령 금기 점검 (#160) → docs/label_age.md, checks/label_age_sample.csv

load_graph.py가 Drug에 적재하는 값(label_age.age_limit)과 같은 계산을 silver 허가정보로 다시 해서
  - 유효 완제품 중 연령 금기가 뽑힌 제품 수 (일반·전문, 금지·조건부)
  - 연령 분포
  - '소아'를 금지 조항에 적었는데 나이가 없어 뽑히지 않은 제품 (규칙 밖)
  - 같은 단일 성분인데 연령 금기가 다른 제품 (타이레놀정500 vs 어린이타이레놀)
  - 확인용 제품 (타이레놀·어린이타이레놀 등)
  - 표본(일반의약품, 시드 160) → label_age_sample.csv (claude 1차 판정 · review 사람 판정)
  - 용법 대상 연령 (#175, label_age.usage_limit): 제품 수·분포, 금지 문장과 겹치는 수, 표본(시드 175) → label_usage_sample.csv
을 기록한다. 데이터·그래프는 바꾸지 않는다.

  python de/scripts/checks/check_label_age.py [--sample 40]
"""
import argparse
import csv
import hashlib
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from loguru import logger

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))
import label_age as A  # noqa: E402
from load_graph import latest_items, meta  # noqa: E402

CHECK_NAMES = ["타이레놀정500밀리그람", "타이레놀산500", "타이레놀8시간이알서방정", "어린이타이레놀현탁액", "어린이타이레놀산",
               "부루펜정", "어린이부루펜시럽", "게보린정", "판콜에이내복액"]
CHILD_WORD_RE = re.compile(r"소아|어린이|유아|영아|신생아|아동")


def contra_child_without_age(caution: str) -> str | None:
    """금지 조항에 소아 계열 말은 있는데 나이가 없는 문장 (규칙 밖 확인용)"""
    for in_contra, body in A._scopes(caution):
        if not in_contra:
            continue
        for sent in A._sentences(body):
            if CHILD_WORD_RE.search(sent) and not A.sentence_ages(sent) and not A._NOT_CLAIM_RE.search(sent):
                return sent[:160]
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sample", type=int, default=40)
    ap.add_argument("--out", default=str(ROOT / "docs" / "label_age.md"))
    ap.add_argument("--sample-out", default=str(HERE / "label_age_sample.csv"))
    ap.add_argument("--usage-sample-out", default=str(HERE / "label_usage_sample.csv"))
    args = ap.parse_args()

    products = latest_items("silver/drugs/drug_permit/")
    ingr_rows = latest_items("silver/drug_ingredients/")
    easy = {meta(d).get("item_seq"): d.get("text") or "" for d in latest_items("silver/drugs/public_drug/")}
    ingr_of: dict[str, set] = defaultdict(set)
    for r in ingr_rows:
        m = meta(r)
        if m.get("item_seq") and m.get("ingr_name_kor"):
            ingr_of[m["item_seq"]].add(m["ingr_name_kor"].strip())

    rows, no_age, usage_rows = [], [], []
    stats = Counter()
    for p in products:
        m = meta(p)
        seq = m.get("item_seq")
        if not seq or not (m.get("is_active") and m.get("is_finished_drug")):
            continue
        kind = "일반" if m.get("is_otc") else "전문"
        caution = (p.get("sections") or {}).get("caution") or ""
        stats[(kind, "제품")] += 1
        lim = A.best_limit(caution, easy.get(seq, ""))
        use = A.usage_limit((p.get("sections") or {}).get("usage") or "", easy.get(seq, ""))
        if use:
            stats[(kind, "용법 대상 연령")] += 1
            stats[(kind, "용법 " + use["source"])] += 1
            if lim:
                stats[(kind, "용법·금지 둘 다")] += 1
                stats[(kind, "용법이 더 높음")] += use["months"] > lim["months"]
            usage_rows.append({"item_seq": seq, "name": m.get("name", ""), "kind": kind, **use,
                               "ban_months": lim["months"] if lim else None})
        if lim:
            stats[(kind, "연령 금기")] += 1
            stats[(kind, lim["level"])] += 1
            stats[(kind, lim["source"])] += 1
            rows.append({"item_seq": seq, "name": m.get("name", ""), "kind": kind, **lim,
                         "ingredients": sorted(ingr_of.get(seq, set()))})
        else:
            s = contra_child_without_age(caution)
            if s:
                stats[(kind, "나이 없는 소아 금지")] += 1
                no_age.append((m.get("name", ""), seq, kind, s))

    by_seq = {r["item_seq"]: r for r in rows}
    use_seq = {r["item_seq"]: r for r in usage_rows}
    otc_rows = [r for r in rows if r["kind"] == "일반"]

    # 같은 단일 성분, 다른 연령 금기 (일반의약품)
    single: dict[str, dict] = defaultdict(dict)
    for p in products:
        m = meta(p)
        seq = m.get("item_seq")
        ings = ingr_of.get(seq, set())
        if m.get("is_otc") and m.get("is_active") and m.get("is_finished_drug") and len(ings) == 1:
            single[next(iter(ings))][seq] = (m.get("name", ""), (by_seq.get(seq) or {}).get("months"))
    differ = []
    for ing, prods in single.items():
        vals = {v for _, v in prods.values()}
        if len(vals) > 1:
            differ.append((ing, len(prods), sorted(vals, key=lambda v: -1 if v is None else v), prods))
    differ.sort(key=lambda x: -x[1])

    # 확인용 제품
    named = []
    for want in CHECK_NAMES:
        hit = [(meta(p).get("name", ""), meta(p).get("item_seq")) for p in products
               if re.sub(r"\s+", "", meta(p).get("name", "")).startswith(want) and meta(p).get("is_active")]
        hit.sort(key=lambda x: (len(x[0]), x[1]))
        if hit:
            name, seq = hit[0]
            r = by_seq.get(seq)
            u = use_seq.get(seq)
            named.append((want, name, seq, A.age_text(r["months"]) if r else "없음", r["level"] if r else "",
                          r["source"] if r else "", r["evidence"] if r else "",
                          A.usage_age_text(u["months"]) if u else "없음"))
        else:
            named.append((want, "(제품 없음)", "", "", "", "", "", ""))

    # 표본
    prev = {}
    if Path(args.sample_out).exists():
        with open(args.sample_out, encoding="utf-8-sig") as f:
            prev = {(r["item_seq"], r["evidence"]): r for r in csv.DictReader(f)}
    rnd = random.Random(160)
    sample = rnd.sample(otc_rows, min(args.sample, len(otc_rows)))
    with open(args.sample_out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["item_seq", "name", "age", "level", "source", "evidence", "claude", "review", "note"])
        for r in sample:
            old = prev.get((r["item_seq"], r["evidence"])) or {}
            w.writerow([r["item_seq"], r["name"], A.age_text(r["months"]), r["level"], r["source"], r["evidence"],
                        old.get("claude", ""), old.get("review", ""), old.get("note", "")])

    # 용법 대상 연령 표본 (일반의약품, 시드 175)
    uprev = {}
    if Path(args.usage_sample_out).exists():
        with open(args.usage_sample_out, encoding="utf-8-sig") as f:
            uprev = {(r["item_seq"], r["evidence"]): r for r in csv.DictReader(f)}
    otc_usage = [r for r in usage_rows if r["kind"] == "일반"]
    # 시드 175 해시 순: 규칙을 고쳐 일부 제품이 빠져도 나머지 표본은 그대로 남는다 (random.sample은 전부 바뀜)
    usample = sorted(otc_usage, key=lambda r: hashlib.sha1(f"175:{r['item_seq']}".encode()).hexdigest())[:args.sample]
    with open(args.usage_sample_out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["item_seq", "name", "usage_age", "ban_age", "source", "evidence", "claude", "review", "note"])
        for r in usample:
            old = uprev.get((r["item_seq"], r["evidence"])) or {}
            w.writerow([r["item_seq"], r["name"], A.usage_age_text(r["months"]),
                        A.age_text(r["ban_months"]) if r["ban_months"] else "", r["source"], r["evidence"],
                        old.get("claude", ""), old.get("review", ""), old.get("note", "")])
    ujudged = [v for v in uprev.values() if (v.get("review") or v.get("claude"))]
    uok = sum((v.get("review") or v.get("claude")) == "O" for v in ujudged)
    udist = Counter(A.usage_age_text(r["months"]) for r in otc_usage)

    judged = [v for v in prev.values() if (v.get("review") or v.get("claude"))]
    ok = sum((v.get("review") or v.get("claude")) == "O" for v in judged)
    dist = Counter(A.age_text(r["months"]) for r in otc_rows)
    L = [f"# 허가정보 제품별 연령 금기 ({A.RULE_VERSION}) · 용법 대상 연령 ({A.USAGE_RULE_VERSION})", "",
         "`de/scripts/checks/check_label_age.py` 출력. silver 허가정보 주의사항(유효 완제품)과 e약은요 주의사항·경고를 `de/scripts/label_age.py`(best_limit)로 계산, "
         "load_graph가 Drug.label_min_age_months·label_age_level·label_age_evidence로 적재하는 값과 같음.", "",
         "## 제품 수", "", "| 구분 | 제품 | 연령 금기 | 금지(ban) | 조건부(caution) | 출처 허가정보 | 출처 e약은요 | 나이 없는 소아 금지(규칙 밖) |",
         "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for k in ("일반", "전문"):
        L.append(f"| {k} | {stats[(k, '제품')]:,} | {stats[(k, '연령 금기')]:,} | {stats[(k, 'ban')]:,} | "
                 f"{stats[(k, 'caution')]:,} | {stats[(k, 'permit')]:,} | {stats[(k, 'easy')]:,} | {stats[(k, '나이 없는 소아 금지')]:,} |")
    L += ["", "## 연령 분포 (일반의약품)", "", "| 연령 | 제품 |", "| --- | --- |"]
    L += [f"| {a} | {n:,} |" for a, n in dist.most_common(15)]
    L += ["", "## 확인용 제품", "", "| 찾은 이름 | 제품 | 품목기준코드 | 연령 금기 | 등급 | 출처 | 근거 | 용법 대상 |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    L += ["| " + " | ".join(map(str, x)) + " |" for x in named]
    L += ["", f"## 같은 단일 성분, 다른 연령 금기 (일반의약품, {len(differ)}개 성분 중 제품 많은 10개)", "",
          "| 성분 | 제품 수 | 연령 금기 값 | 예 |", "| --- | --- | --- | --- |"]
    for ing, n, vals, prods in differ[:10]:
        ex = []
        for v in vals[:3]:
            name = next(nm for nm, mv in prods.values() if mv == v)
            ex.append(f"{name}({'없음' if v is None else A.age_text(v)})")
        L.append(f"| {ing} | {n} | {', '.join('없음' if v is None else A.age_text(v) for v in vals)} | {'; '.join(ex)} |")
    L += ["", "## 나이 없는 소아 금지 (규칙 밖, 일반의약품 10개)", "", "| 제품 | 품목기준코드 | 문장 |", "| --- | --- | --- |"]
    L += [f"| {n} | {s} | {t} |" for n, s, k, t in [x for x in no_age if x[2] == "일반"][:10]]
    L += ["", f"## 표본 (일반의약품 {len(sample)}개, 시드 160)", "",
          f"`{Path(args.sample_out).name}` — claude 열에 1차 판정(O 맞음 / X 틀림), 바꾼 것만 review 열. "
          "이미 판정한 표본이 있으면 그 판정을 이어 씀(같은 item_seq·근거).", ""]
    if judged:
        L += [f"이전 표본 판정(규칙 변경 전 표본 포함): O {ok} / {len(judged)}", ""]
    L += ["", f"## 용법 대상 연령 ({A.USAGE_RULE_VERSION}, #175)", "",
          "`label_age.usage_limit`: 허가정보 용법·e약은요 용법에서 용량이 적힌 가장 낮은 나이. 더 어린 사람의 말"
          "(구간 밖 'N세 미만', 나이 없는 소아·영아, 체중별 용량만)이 있으면 정하지 않음. load_graph가 Drug.label_usage_min_age_months로 적재. "
          "판정은 금지 문장·DUR 소아 제한이 이 나이에 걸리지 않을 때만 소아 제한(usage, 위험도 보통), 추천은 제외.", "",
          "| 구분 | 용법 대상 연령 | 출처 허가정보 | 출처 e약은요 | 금지 문장도 있음 | 그중 용법이 더 높음 |", "| --- | --- | --- | --- | --- | --- |"]
    for k in ("일반", "전문"):
        L.append(f"| {k} | {stats[(k, '용법 대상 연령')]:,} | {stats[(k, '용법 permit')]:,} | {stats[(k, '용법 easy')]:,} | "
                 f"{stats[(k, '용법·금지 둘 다')]:,} | {stats[(k, '용법이 더 높음')]:,} |")
    L += ["", "| 대상 (일반의약품) | 제품 |", "| --- | --- |"]
    L += [f"| {a} | {n:,} |" for a, n in udist.most_common(12)]
    L += ["", f"### 표본 (일반의약품 {len(usample)}개, 시드 175)", "",
          f"`{Path(args.usage_sample_out).name}` — claude 열에 1차 판정(O 용법이 그 나이부터만 용량을 정함 / X 아님), 바꾼 것만 review 열. "
          "이전 표본 판정은 같은 item_seq·근거면 이어 쓴다.", ""]
    if ujudged:
        L += [f"표본 판정(현재 표본 파일): O {uok} / {len(ujudged)}", ""]
    L += ["규칙을 고치며 본 표본 (#175):", "",
          "| 표본 | 판정 | X 원인 → 수정 |", "| --- | --- | --- |",
          "| 1차 (random 시드 175) | O 37 / 40 | 네일라카 3 '발톱의 경우에는 9~12개월이다'(치료 기간) → 개월 구간 앞뒤 기간 말 제외 |",
          "| 2차 (random 시드 175) | O 38 / 40 | 머시론 '임신 4~6개월 사이', 엘레비트 '2~3 개월 후' → 사이·후·이내·뒤, 임신·분만 제외 |",
          "| 3차 (해시 순 시드 175, 현재 규칙) | O 40 / 40 | - |", ""]
    Path(args.out).write_text("\n".join(L) + "\n", encoding="utf-8")
    logger.info(f"→ {args.out}, {args.sample_out}")
    for k in ("일반", "전문"):
        logger.info(f"  {k}: 제품 {stats[(k, '제품')]:,} · 연령 금기 {stats[(k, '연령 금기')]:,} · 용법 대상 연령 {stats[(k, '용법 대상 연령')]:,}")


if __name__ == "__main__":
    main()
