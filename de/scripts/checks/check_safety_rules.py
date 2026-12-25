"""data/safety_rules.json의 성분마다 허가정보에 근거 문장이 있는지 대조한다 (#63).

실행: PILLMATE_ENV=local python de/scripts/checks/check_safety_rules.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from agents.config import load_config  # noqa: E402
from agents.safety_rules import load_rules  # noqa: E402
from agents.service_agents import _de_products, clause_with  # noqa: E402


def main() -> None:
    config = load_config()
    cache: dict = {}
    for rule in load_rules():
        print(f"\n## {rule['label']}")
        for name in rule["ingredients"]:
            products = cache.setdefault(name, _de_products(config, name, limit=3))
            hit = next(((p, s) for p in products if (s := clause_with(p.warnings or "", rule["evidence"]))), None)
            if hit:
                print(f"- {name}: [{hit[0].drug_id}] {hit[1][:120]}")
            else:
                print(f"- {name}: 근거 문장 없음 (제품 {len(products)}건)")


if __name__ == "__main__":
    main()
