from tests.fixtures import LEGACY_DRUGS  # noqa: E402
import unittest
from pathlib import Path

from agents.core.config import AppConfig
from agents.safety.contraindication import check_drug_contraindication
from agents.pipeline.enhanced_pipeline import run_enhanced_pipeline_core
from agents.integrations.context import DeIntegrationContext
from agents.integrations.graph_client import MockGraphClient
from agents.integrations.mapping import item_seq_from_drug_id, resolve_current_item_seqs
from agents.integrations.safety_de import merge_assess_into_contraindication
from agents.integrations.types import AssessOutcome, DataBackend, DataProvenance, provenance_to_dict
from agents.integrations.vector_client import MockVectorClient
from agents.core.loader import load_drugs, load_symptoms
from agents.core.models import Drug, UserInput
from agents.pipeline.retriever import retrieve_candidates


def _test_config(**overrides) -> AppConfig:
    root = Path(__file__).resolve().parents[1]
    base = AppConfig(
        base_dir=root / "agents",
        data_dir=root / "data",
        de_root=root / "de",
    )
    fields = {f.name: getattr(base, f.name) for f in base.__dataclass_fields__.values()}
    fields.update(overrides)
    return AppConfig(**fields)


class MappingTests(unittest.TestCase):
    def test_item_seq_matches_drug_id(self):
        self.assertEqual(item_seq_from_drug_id("195700020"), "195700020")

    def test_resolve_current_from_ids(self):
        drugs = [Drug("195700020", "활명수", None, [], "", "", "", None, None, [], "", [])]
        ui = UserInput(symptoms=["소화불량"], current_drug_ids=["195700020"])
        seqs, notes = resolve_current_item_seqs(ui, drugs)
        self.assertEqual(seqs, ["195700020"])
        self.assertEqual(len(notes), 1)


class Neo4jSafetyMergeTests(unittest.TestCase):
    def test_ban_blocks_even_if_legacy_ok(self):
        outcome = AssessOutcome(
            ok=True,
            backend=DataBackend.MOCK,
            attempted_neo4j=True,
            payload={"verdict": "BAN", "findings": [{"message": "병용금기"}], "notes": []},
        )
        blocked, penalty, warnings, risk, backend, _, _ = merge_assess_into_contraindication(
            False, 0.0, [], "low", outcome, fallback_legacy=True
        )
        self.assertTrue(blocked)
        self.assertGreaterEqual(penalty, 10.0)
        self.assertEqual(risk, "high")
        self.assertEqual(backend, DataBackend.MOCK)

    def _caution(self, findings):
        outcome = AssessOutcome(ok=True, backend=DataBackend.MOCK, attempted_neo4j=True,
                                payload={"verdict": "CAUTION", "findings": findings, "notes": []})
        return merge_assess_into_contraindication(False, 0.0, [], "low", outcome, fallback_legacy=True)

    def test_age_unknown_elderly_caution_is_not_penalized(self):
        """#199: 나이를 모르면 노인주의만 있는 CAUTION은 작은 감점 (주의 없음 0 < 1.5 < 그 밖의 주의 3)"""
        elderly = {"type": "restriction", "group": "ELDERLY", "level": "caution", "applies": None,
                   "ingredient": "아세트아미노펜"}
        blocked, penalty, _, risk, _, notes, _ = self._caution([elderly])
        self.assertFalse(blocked)
        self.assertEqual(penalty, 1.5)
        self.assertEqual(risk, "low")
        self.assertTrue(any("노인주의" in n for n in notes))

    def test_age_unknown_product_label_does_not_count(self):
        """콜드팡코프시럽(sym-09): 아세트아미노펜 노인주의 + 주의사항 소아 금기(나이 모름, 판정을 올리지 않는 참고)"""
        elderly = {"type": "restriction", "group": "ELDERLY", "level": "caution", "applies": None}
        label = {"type": "restriction", "group": "PEDIATRIC", "level": "ban", "applies": None,
                 "form_check": "product_label"}
        _, penalty, _, _, _, _, _ = self._caution([elderly, label])
        self.assertEqual(penalty, 1.5)
        _, penalty, _, _, _, _, _ = self._caution([label])      # 참고만 있는 CAUTION은 없지만 감점 규칙은 그대로
        self.assertEqual(penalty, 3.0)

    def test_confirmed_elderly_or_other_caution_keeps_penalty(self):
        elderly_72 = {"type": "restriction", "group": "ELDERLY", "level": "caution", "applies": True}
        pediatric_unknown = {"type": "restriction", "group": "PEDIATRIC", "level": "ban", "applies": None}
        elderly_unknown = {"type": "restriction", "group": "ELDERLY", "level": "caution", "applies": None}
        interaction = {"type": "label_caution", "level": "caution", "severity": "moderate"}
        for findings in ([elderly_72], [elderly_unknown, pediatric_unknown], [elderly_unknown, interaction], []):
            _, penalty, _, risk, _, _, _ = self._caution(findings)
            self.assertEqual(penalty, 3.0, findings)
            self.assertEqual(risk, "medium")

    def test_neo4j_failure_marks_unverified_with_fallback(self):
        outcome = AssessOutcome(
            ok=False,
            backend=DataBackend.UNAVAILABLE,
            attempted_neo4j=True,
            error="connection timed out",
        )
        blocked, penalty, warnings, risk, backend, notes, _ = merge_assess_into_contraindication(
            False, 0.0, [], "low", outcome, fallback_legacy=True
        )
        self.assertFalse(blocked)
        self.assertEqual(backend, DataBackend.UNAVAILABLE)
        self.assertTrue(any("미검증" in w for w in warnings))


class MockDePipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        cls.drugs = load_drugs(LEGACY_DRUGS)
        cls.symptoms = load_symptoms(root / "data" / "symptoms.json")

    def _ctx(self, ban: bool = False) -> DeIntegrationContext:
        ban_pairs = [("195700020", "196900058")] if ban else []
        return DeIntegrationContext(
            vector=MockVectorClient(),
            graph=MockGraphClient(ban_pairs=ban_pairs),
            fallback_legacy=True,
            prefer_de=True,
        )

    def test_mock_postgresql_drives_retrieval(self):
        cfg = _test_config(use_de_vector=True, de_mock=False)
        ui = UserInput(symptoms=["소화불량"])
        results, backend, notes = retrieve_candidates(
            ui,
            self.drugs,
            top_k=2,
            config=cfg,
            de_ctx=self._ctx(),
        )
        self.assertIn(backend, (DataBackend.MOCK, DataBackend.HYBRID))
        self.assertGreaterEqual(len(results), 1)
        self.assertEqual(results[0].retrieval_source, "mock")
        self.assertIsNotNone(results[0].de_score)

    def test_neo4j_ban_excludes_recommendation(self):
        cfg = _test_config(use_de_vector=True, use_de_graph=True)
        ui = UserInput(
            symptoms=["기침"],
            current_drug_ids=["195700020"],
        )
        candidate = next(d for d in self.drugs if d.drug_id == "196900058")
        check = check_drug_contraindication(
            ui,
            candidate,
            self.drugs,
            graph_client=MockGraphClient(ban_pairs=[("195700020", "196900058")]),
            fallback_legacy=True,
        )
        self.assertTrue(check.blocked)
        self.assertEqual(check.neo4j_verdict, "BAN")

    def test_pipeline_provenance_with_mock_de(self):
        cfg = _test_config(
            use_de_vector=True,
            use_de_graph=True,
            de_mock=True,
        )
        ui = UserInput(symptoms=["소화불량", "체함"])
        result = run_enhanced_pipeline_core(
            ui,
            self.drugs,
            self.symptoms,
            top_k=2,
            config=cfg,
        )
        self.assertIsNotNone(result.data_provenance)
        self.assertIn(
            result.data_provenance.retrieval,
            (DataBackend.MOCK, DataBackend.HYBRID, DataBackend.UNAVAILABLE, DataBackend.LEGACY_JSON),
        )
        self.assertTrue(result.decision.recommended or result.decision.rejected)


class StrictDeModeTests(unittest.TestCase):
    def test_neo4j_failure_blocks_when_no_legacy_fallback(self):
        outcome = AssessOutcome(
            ok=False,
            backend=DataBackend.UNAVAILABLE,
            attempted_neo4j=True,
            error="dns failed",
        )
        blocked, penalty, warnings, risk, backend, _, _ = merge_assess_into_contraindication(
            False, 0.0, [], "low", outcome, fallback_legacy=False
        )
        self.assertTrue(blocked)
        self.assertEqual(backend, DataBackend.UNAVAILABLE)
        self.assertEqual(risk, "high")

    def test_provenance_serializes_for_api(self):
        p = DataProvenance(
            retrieval=DataBackend.MOCK,
            safety=DataBackend.NEO4J,
            notes=["summary retrieval=mock safety=neo4j"],
        )
        d = provenance_to_dict(p)
        self.assertEqual(d["retrieval"], "mock")
        self.assertEqual(d["safety"], "neo4j")
        self.assertIn("summary", d["notes"][0])


class LegacyRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        cls.drugs = load_drugs(LEGACY_DRUGS)
        cls.symptoms = load_symptoms(root / "data" / "symptoms.json")

    def test_legacy_only_when_de_disabled(self):
        cfg = _test_config(use_de_vector=False, use_de_graph=False)
        ui = UserInput(symptoms=["두통"])
        result = run_enhanced_pipeline_core(
            ui,
            self.drugs,
            self.symptoms,
            top_k=2,
            config=cfg,
        )
        self.assertEqual(result.data_provenance.retrieval, DataBackend.LEGACY_JSON)
        self.assertFalse(result.is_emergency)


if __name__ == "__main__":
    unittest.main()
