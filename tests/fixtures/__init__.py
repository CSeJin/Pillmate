"""테스트 전용 데이터.

legacy_drugs.json: 예전 OTC 카탈로그(drugs.json). 서비스는 더 이상 읽지 않는다 (#24-4, 판단 근거는 Neo4j·PostgreSQL).
규칙 기반 검색·안전 검사 단위 테스트의 고정 입력으로만 쓴다.
"""
from pathlib import Path

LEGACY_DRUGS = Path(__file__).with_name("legacy_drugs.json")
