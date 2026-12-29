"""병용 관계 검수 화면 (#145).

  pip install -r de/requirements-review.txt
  streamlit run de/scripts/review/review_app.py

입력: etl_label_interaction.py가 만든 CSV(label_interactions_review.csv, candidate 행) + 검수 기록(reviews.csv)
골라 보기: 직접/계열, 신뢰도(load_graph.confidence와 같은 구간), 검수 여부, 성분 이름
입력: O(근거 문장이 병용 주의를 말함) / X(아님) / 지움 + 메모 → reviews.csv에 바로 저장
반영: python de/scripts/review/apply_reviews_graph.py --local  (ETL 없이 그래프 간선만)
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import reviews as R  # noqa: E402

CANDIDATES = R.ETL / "label_interactions_review.csv"
CONFIDENCE = ("reviewed", "high", "medium", "low")


def confidence(row: dict, reviewed: bool) -> str:
    """load_graph.confidence와 같은 구간 (#144 정밀도)"""
    if reviewed:
        return "reviewed"
    if row.get("is_class") == "True":
        return "medium"
    s = int(row.get("support") or 0)
    return "high" if s >= 10 else "medium" if s >= 3 else "low"


def rows_for_review(candidates: list[dict], reviews: dict[tuple, dict]) -> list[dict]:
    """candidate 행 → 화면 행 (같은 쌍은 지지 수 큰 행 하나). 검수 결과·신뢰도를 붙임"""
    best: dict[tuple, dict] = {}
    for r in candidates:
        if r.get("candidate") != "True":
            continue
        k = R.pair_key(r["subject_code"], r["partner_code"])
        if k not in best or int(r["support"] or 0) > int(best[k]["support"] or 0):
            best[k] = r
    out = []
    for k, r in best.items():
        rv = reviews.get(k) or {}
        d = R.decision(rv)
        out.append({**r, "kind": "계열" if r.get("is_class") == "True" else "직접",
                    "verdict": d, "by": "사람" if (rv.get("review") or "").strip() else ("Claude" if d else ""),
                    "note": rv.get("note", ""), "confidence": confidence(r, d == "O")})
    return sorted(out, key=lambda x: -int(x["support"] or 0))


def filtered(rows: list[dict], kinds, confs, state: str, text: str) -> list[dict]:
    keep = []
    for r in rows:
        if kinds and r["kind"] not in kinds:
            continue
        if confs and r["confidence"] not in confs:
            continue
        if state == "미검수" and r["verdict"]:
            continue
        if state == "검수됨" and not r["verdict"]:
            continue
        if text and text not in r["subject"] and text not in r["partner"]:
            continue
        keep.append(r)
    return keep


def main():
    import streamlit as st

    st.set_page_config(page_title="Pillmate 병용 관계 검수", layout="wide")
    st.title("병용 관계 검수")
    cand_path = st.sidebar.text_input("ETL CSV", str(CANDIDATES))
    rev_path = Path(st.sidebar.text_input("검수 기록", str(R.REVIEWS)))
    candidates = R.read_csv(Path(cand_path))
    if not candidates:
        st.error(f"{cand_path} 가 없습니다. etl_label_interaction.py를 먼저 실행하세요.")
        return
    reviews = R.load(rev_path)
    rows = rows_for_review(candidates, reviews)

    kinds = st.sidebar.multiselect("종류", ["직접", "계열"], default=["직접", "계열"])
    confs = st.sidebar.multiselect("신뢰도", list(CONFIDENCE), default=["low", "medium"])
    state = st.sidebar.radio("검수", ["미검수", "검수됨", "전체"])
    text = st.sidebar.text_input("성분 이름")
    view = filtered(rows, kinds, confs, state, text)
    done = sum(bool(r["verdict"]) for r in rows)
    st.caption(f"candidate {len(rows):,}쌍 · 검수 {done:,} · 골라 본 {len(view):,}쌍")
    if not view:
        st.info("조건에 맞는 쌍이 없습니다.")
        return

    labels = [f"{r['subject']} → {r['partner']} · {r['relation']}·{r['severity']} · 지지 {r['support']} · {r['confidence']}"
              + (f" · {r['verdict']}({r['by']})" if r["verdict"] else "") for r in view[:500]]
    i = st.selectbox("쌍 (지지 수 순, 최대 500)", range(len(labels)), format_func=lambda j: labels[j])
    r = view[i]
    st.subheader(f"{r['subject']} → {r['partner']}")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("관계", r["relation"])
    c2.metric("심각도", r["severity"])
    c3.metric("지지 (일반·전문)", f"{r['support']} ({r['otc']}·{r['rx']})")
    c4.metric("신뢰도", r["confidence"])
    st.markdown("**근거 문장**")
    st.info(r["evidence"] or "(없음)")
    st.caption(f"근거 제품 품목기준코드 {r.get('evidence_seq') or '-'} · 효과 {r.get('effects') or '-'} · 조항 {r.get('articles') or '-'}")
    if r["verdict"]:
        st.write(f"현재 판정: **{r['verdict']}** ({r['by']}) {r['note']}")

    note = st.text_input("메모 (X 사유 등)", value=r["note"], key=f"note-{i}")
    b1, b2, b3 = st.columns(3)
    for col, verdict, label in ((b1, "O", "O 병용 주의 맞음"), (b2, "X", "X 아님"), (b3, "", "사람 판정 지움")):
        if col.button(label, key=f"{verdict or 'clear'}-{i}"):
            R.upsert(reviews, r, verdict, note)
            R.save(reviews, rev_path)
            st.success(f"저장: {r['subject']} → {r['partner']} = {verdict or '(지움)'}")
            st.rerun()


if __name__ == "__main__":
    main()
