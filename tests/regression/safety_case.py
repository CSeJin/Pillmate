"""실서버 회귀 테스트 공용: 질문 1건 → 판정 추출.

판정은 답변 문장이 아니라 응답의 data_sources["drug_check"]에서 읽는다.
문장은 LLM·템플릿에 따라 바뀌지만, 판정(BAN/CAUTION/OK)과 근거 종류는 바뀌면 안 되기 때문이다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

SEVERITY_KO = {"high": "높음", "moderate": "보통", "low": "낮음"}
GRAPH_TYPES = {"contraindication", "label_caution", "class_caution"}   # Neo4j 근거 (DUR 병용금기, 허가정보 병용 주의, 계열 경유 #143)


@dataclass
class Verdict:
    """한 턴의 안전 판정.

    kind: BAN | CAUTION | OK | UNKNOWN(그래프 미확인) | NONE(약물 확인 경로를 타지 않음)
    """
    kind: str
    severity: Optional[str] = None
    findings: list[dict] = field(default_factory=list)
    target: Optional[str] = None
    current: list[str] = field(default_factory=list)
    reply: str = ""
    layout: Optional[str] = None   # 답변 형식: interaction_table(상호작용 표) | drug_check(판정 문장+근거)
    recommended: list[dict] = field(default_factory=list)   # 증상 추천 결과 [{drug_id, drug_name}]
    restrictions: list[dict] = field(default_factory=list)  # 조건이 확인된 환자군 제한 (노인·임부·소아, #159)
    products: list[dict] = field(default_factory=list)      # 판정·출처에 쓴 제품 (cited_products)

    @property
    def from_graph(self) -> bool:
        return any(f.get("type") in GRAPH_TYPES for f in self.findings)

    def has_pair(self, a: str, b: str) -> bool:
        """findings 중 a·b 두 성분을 모두 가리키는 항목이 있는지 (이름 부분 일치)."""
        for f in self.findings:
            names = " ".join(str(x) for x in f.get("pair") or [])
            if a in names and b in names:
                return True
        return False

    def describe(self) -> str:
        head = f"{self.kind}" + (f" {SEVERITY_KO.get(self.severity, self.severity)}" if self.severity else "") \
            + (f" [{self.layout}]" if self.layout else "")
        pairs = ", ".join(f"{'+'.join(map(str, f.get('pair') or []))}({f.get('type')}/{f.get('level')})"
                          for f in self.findings) or "근거 없음"
        return f"{head} | 대상 {self.target} / 복용 중 {self.current} | {pairs}\n--- 답변 ---\n{self.reply[:600]}"


def verdict_from(data_sources: Optional[dict[str, Any]], reply: str) -> Verdict:
    check = (data_sources or {}).get("drug_check")
    if not check:
        return Verdict("NONE", reply=reply)
    findings = list(check.get("findings") or [])
    layout = check.get("layout") or ("interaction_table" if check.get("interaction_only") else "drug_check")
    common = dict(findings=findings, target=check.get("target"), current=list(check.get("current") or []),
                  reply=reply, layout=layout, restrictions=list(check.get("restrictions") or []),
                  products=list(check.get("cited_products") or []))
    if any(f.get("level") == "ban" for f in findings) \
            or any(r.get("level") == "ban" for r in common["restrictions"]):   # 확인된 환자군 금지도 BAN (#162)
        return Verdict("BAN", "high", **common)
    if check.get("verdict_available") is False:   # 그래프 미확인 → OK로 세지 않는다 (#24-2)
        return Verdict("UNKNOWN", **common)
    if findings:
        severity = "high" if any(f.get("severity") == "high" for f in findings) else (
            "moderate" if any(f.get("severity") == "moderate" for f in findings) else "low")
        return Verdict("CAUTION", severity, **common)
    return Verdict("OK", **common)
