"""drugs.json에 없는 검색 후보를 DE 데이터로 채운다 (#24-1). 평가 sym-04~07: 후보가 전부 stub으로 제외되던 문제."""
import unittest
from dataclasses import replace

from agents.config import load_config
from agents.integrations.context import DeIntegrationContext
from agents.integrations.graph_client import MockGraphClient
from agents.integrations.mapping import drug_from_de_row, enrich_from_de
from agents.integrations.vector_client import MockVectorClient
from agents.models import UserInput
from agents.recommendation_agent import decide_recommendations
from agents.reranker import rerank_results
from agents.retriever import retrieve_candidates

ROW = {"item_seq": "900000001", "name": "설멈츄정", "score": 0.9, "doc_type": "drug_efficacy", "text": "설사"}
INFO = {"name": "설멈츄정", "item_seq": "900000001",
        "sections": {"efficacy": "설사", "usage": "1회 1정", "caution": "2세 미만 금지"}}


def vector():
    v = MockVectorClient(rows=[ROW])
    v.infos = {"900000001": INFO}
    return v


class EnrichTests(unittest.TestCase):
    def test_stub_enriched_with_graph_and_pg(self):
        stub, kind = drug_from_de_row(ROW, [])
        self.assertEqual(kind, "stub")
        drug, kind = enrich_from_de(stub, ROW, vector=vector(), graph=MockGraphClient())
        self.assertEqual(kind, "de")
        self.assertEqual(drug.ingredient, ["mock-ing"])
        self.assertEqual((drug.indications, drug.dosage), ("설사", "1회 1정"))
        self.assertIn("2세 미만", drug.warnings)
        self.assertIsNone(drug.label_contraindications)   # 허가정보 주의사항이 없으면 확인 못 함 (#74)

    def test_label_contraindications_from_permit_caution(self):
        v = vector()
        v.infos = {"900000001": {**INFO, "sections": {**INFO["sections"], "permit_caution":
                   "1. 다음과 같은 사람은 이 약을 사용하지 말 것: 1) 과민증 환자 2) 아스피린 천식 환자 2. 이 약을 사용하는 동안"}}}
        drug, _ = enrich_from_de(drug_from_de_row(ROW, [])[0], ROW, vector=v, graph=MockGraphClient())
        self.assertEqual(drug.label_contraindications, ["과민증 환자", "아스피린 천식 환자"])

    def test_no_ingredients_stays_stub(self):
        stub, _ = drug_from_de_row(ROW, [])
        for st in ("NOT_FOUND", "UNKNOWN"):
            with self.subTest(status=st):
                graph = MockGraphClient(status_map={"900000001": st})
                self.assertEqual(enrich_from_de(stub, ROW, vector=vector(), graph=graph)[1], "stub")

    def test_graph_down_stays_stub(self):
        class Down(MockGraphClient):
            def check_status(self, item_seq):
                return {"item_seq": item_seq, "status": "UNAVAILABLE", "drug": None, "ingredients": []}

        stub, _ = drug_from_de_row(ROW, [])
        self.assertEqual(enrich_from_de(stub, ROW, vector=vector(), graph=Down())[1], "stub")

    def test_pg_info_missing_uses_search_snippet(self):
        stub, _ = drug_from_de_row(ROW, [])
        drug, kind = enrich_from_de(stub, ROW, vector=MockVectorClient(rows=[ROW]), graph=MockGraphClient())
        self.assertEqual((kind, drug.indications), ("de", "설사"))


    def test_missing_atc_filled_from_same_ingredient_products(self):
        """허가정보에 ATC가 없으면 같은 성분 구성 제품에서 추정한 ATC를 쓴다 (#121)."""
        from unittest.mock import patch
        stub, _ = drug_from_de_row(ROW, [])
        with patch("agents.efficacy_filter.inferred_atc", return_value={"900000001": "A07BB"}):
            drug, _ = enrich_from_de(stub, ROW, vector=vector(), graph=MockGraphClient())
        self.assertEqual((drug.atc_code, drug.atc_inferred), ("A07BB", True))


class PipelineTests(unittest.TestCase):
    def test_enriched_candidate_is_recommendable(self):
        cfg = replace(load_config(), use_de_vector=True, use_de_graph=True, use_chroma=False, de_mock=True)
        ctx = DeIntegrationContext(vector=vector(), graph=MockGraphClient(atc_map={"900000001": "A07BB"}),
                                   fallback_legacy=False, prefer_de=True)
        ui = UserInput(symptoms=["성인의 설사"], current_drug_names=["없음"], allergies=["없음"])
        retrieved, _, _ = retrieve_candidates(ui, [], top_k=3, config=cfg, de_ctx=ctx, user_text="설사", use_chroma=False)
        self.assertEqual([r.catalog_match for r in retrieved], ["de"])
        reranked = rerank_results(ui, retrieved, [], graph_client=ctx.graph, de_fallback_legacy=False)
        self.assertFalse(reranked[0].needs_extra_verification, reranked[0].rerank_reasons)
        self.assertEqual([x.retrieval.drug.name_ko for x in decide_recommendations(reranked).recommended], ["설멈츄정"])


if __name__ == "__main__":
    unittest.main()


class PermitUsageTests(unittest.TestCase):
    """e약은요 용법이 없는 제품은 허가정보 용법으로 복용법을 채운다 (#100)."""

    SUMMARY = "구분: 일반의약품 | 주성분: 감초, 당귀 | 효능: : 관절통, 요통 | 용법: : 보통 성인 1회 1포를 1일 3회 복용한다."

    def test_permit_usage(self):
        from agents.integrations.mapping import permit_usage

        self.assertEqual(permit_usage(self.SUMMARY), "보통 성인 1회 1포를 1일 3회 복용한다.")
        self.assertEqual(permit_usage("구분: 일반의약품 | 효능: 요통"), "")

    def test_dosage_falls_back_to_permit_usage(self):
        v = vector()
        v.infos = {"900000001": {**INFO, "sections": {"permit_summary": self.SUMMARY}}}
        drug, _ = enrich_from_de(drug_from_de_row(ROW, [])[0], ROW, vector=v, graph=MockGraphClient())
        self.assertEqual(drug.dosage, "보통 성인 1회 1포를 1일 3회 복용한다.")
        self.assertEqual(drug.label_usage, drug.dosage)

    def test_eyakeun_usage_wins(self):
        v = vector()
        v.infos = {"900000001": {**INFO, "sections": {**INFO["sections"], "permit_summary": self.SUMMARY}}}
        drug, _ = enrich_from_de(drug_from_de_row(ROW, [])[0], ROW, vector=v, graph=MockGraphClient())
        self.assertEqual(drug.dosage, "1회 1정")

    def test_missing_dosage_uses_template(self):
        from types import SimpleNamespace

        from agents.conversation_formatter import NO_DOSAGE, format_recommendation_message

        stub, _ = drug_from_de_row(ROW, [])
        stub.dosage = ""
        rec = SimpleNamespace(retrieval=SimpleNamespace(drug=stub, matched_symptoms=["설사"]), risk_level="low")
        result = SimpleNamespace(is_emergency=False, user_input=UserInput(symptoms=["설사"]), symptom_context=[],
                                 decision=SimpleNamespace(recommended=[rec], rejected=[], messages=[]))
        self.assertIn(f"**복용법** {NO_DOSAGE}", format_recommendation_message(result))
