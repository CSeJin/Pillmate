"""#202 질환 문서 분류(symptom-kind-v1)와 벡터 삭제 SQL (S3·DB 미접속)."""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


K = _load("symptom_kind", "de/scripts/etl/symptom_kind.py")
D = _load("drop_vector_docs", "de/scripts/pipeline/drop_vector_docs.py")


class SectionTitleTests(unittest.TestCase):
    def test_info_text(self):
        text = "질환명: 천식 | [개요] 기도 … | [증상] 기침 … | [치료] 흡입제 …"
        self.assertEqual(K.section_titles(text), ["개요", "증상", "치료"])

    def test_redflag_text(self):
        text = "질환명: 천식 | [위험 신호] [증상] 숨이 차면 즉시 병원에 가야 합니다. | [치료] 응급실 …"
        self.assertEqual(K.section_titles(text), ["증상", "치료"])

    def test_brackets_inside_body_ignored(self):
        self.assertEqual(K.section_titles("질환명: X | [개요] 수치 [참고] 범위"), ["개요"])


class ClassifyTests(unittest.TestCase):
    def test_disease_default(self):
        self.assertEqual(K.classify("천식", ["개요", "증상", "진단 및 치료"]), (K.DISEASE, "질환 구간 증상·진단·치료"))
        # 구간이 적은 질환·응급 페이지도 비질환 신호가 없으면 남김 (동상·독극물 섭취·심낭염)
        self.assertEqual(K.classify("동상", ["개요-발생원/원인", "건강에 미치는 영향", "예방 및 대처"])[0], K.DISEASE)
        self.assertEqual(K.classify("심낭염", ["요약문", "개요", "생활습관 관리"]), (K.DISEASE, "비질환 신호 없음"))

    def test_exam_by_name(self):
        kind, reason = K.classify("폐기능검사", ["개요", "검사 방법", "결과 해석"])
        self.assertEqual(kind, K.EXAM)
        self.assertIn("이름", reason)
        self.assertEqual(K.classify("위 내시경", ["개요"])[0], K.EXAM)
        self.assertEqual(K.classify("골밀도 검사(DEXA)", [])[0], K.EXAM)

    def test_exam_name_wins_over_disease_sections(self):
        self.assertEqual(K.classify("대장내시경", ["증상", "진단", "합병증"])[0], K.EXAM)

    def test_exam_by_section(self):
        self.assertEqual(K.classify("혈당 측정", ["개요", "검사 전 준비", "주의사항"])[0], K.EXAM)

    def test_disease_section_before_exam_section(self):
        # 질환 문서 안의 '검사 방법' 구간만으로 검사로 보지 않음
        self.assertEqual(K.classify("결핵", ["증상", "원인", "검사 방법"])[0], K.DISEASE)

    def test_procedure_section(self):
        kind, reason = K.classify("발치", ["개요", "치료의 적응증", "치료 방법", "치료 관련 합병증 및 부작용"])
        self.assertEqual(kind, K.EXAM)
        self.assertIn("치료의 적응증", reason)

    def test_health_info_by_section(self):
        kind, reason = K.classify("운동", ["개요-정의", "건강에 미치는 영향", "실천 방법"])
        self.assertEqual(kind, K.HEALTH_INFO)
        self.assertIn("실천 방법", reason)
        self.assertEqual(K.classify("사전연명의료결정", ["목적", "대상", "제공 절차"])[0], K.HEALTH_INFO)

    def test_health_info_by_name(self):
        self.assertEqual(K.classify("신체활동! 알려드리겠습니다!", ["개요-정의"])[0], K.HEALTH_INFO)
        self.assertEqual(K.classify("고혈압 환자의 식사요법", ["개요"])[0], K.HEALTH_INFO)
        self.assertEqual(K.classify("생활 속의 소음", ["개요-발생원/원인"])[0], K.HEALTH_INFO)
        self.assertEqual(K.classify("정상소아의 성장", ["개요"])[0], K.HEALTH_INFO)

    def test_name_rule_no_false_hit(self):
        # '왜소음경'의 '소음', '음주'가 아닌 이름
        self.assertEqual(K.classify("왜소음경(소아)", ["개요", "증상"])[0], K.DISEASE)

    def test_special_page_kept(self):
        self.assertEqual(K.classify("응급상황 대처", ["개요"], "special_emergencyMain")[0], K.DISEASE)

    def test_disease_name_with_exam_word_inside(self):
        # '검사'가 이름 끝이 아니면 이름 규칙에 안 걸림
        self.assertEqual(K.classify("검사 후 출혈", ["증상", "치료"])[0], K.DISEASE)


class PortalKindsTests(unittest.TestCase):
    def test_redflag_doc_follows_info_doc(self):
        try:
            R = _load("etl_doctype_refine", "de/scripts/etl/etl_doctype_refine.py")
        except ImportError as e:   # boto3·loguru 없는 환경
            self.skipTest(str(e))
        items = [
            {"doc_id": "portal_ETC_폐렴_info", "text": "질환명: 폐렴 | [증상] … | [치료] …",
             "metadata": {"name": "폐렴", "brd_sid": "1"}},
            {"doc_id": "portal_ETC_폐렴_redflag", "text": "질환명: 폐렴 | [위험 신호] [증상] 즉시 병원 …",
             "metadata": {"name": "폐렴", "brd_sid": "1", "has_redflag": True}},
            {"doc_id": "portal_ETC_금연_info", "text": "질환명: 금연 | [개요] … | [실천 방법] …",
             "metadata": {"name": "금연", "brd_sid": "2"}},
        ]
        kinds = R.portal_kinds(items)
        self.assertEqual(kinds["폐렴"][0], K.DISEASE)   # 위험 신호 문서 구간은 [증상]뿐이지만 이름 단위로 합침
        self.assertEqual(kinds["금연"][0], K.HEALTH_INFO)


class DropVectorDocsTests(unittest.TestCase):
    def test_pick_latest(self):
        keys = ["silver/refined/symptoms_excluded/2026-12-31/health_portal_excluded.json",
                "silver/refined/symptoms_excluded/2027-01-02/health_portal_excluded.json",
                "silver/refined/symptoms/2027-01-03/health_portal_batch_0000.json"]
        self.assertEqual(D.pick_latest(keys), keys[1])
        self.assertIsNone(D.pick_latest([]))

    def test_doc_ids_only_portal_unique(self):
        m = {"items": [{"doc_id": "portal_ETC_폐기능검사_info"}, {"doc_id": "portal_ETC_폐기능검사_info"},
                       {"doc_id": "202106092"}, {"doc_id": ""}]}
        self.assertEqual(D.doc_ids(m), ["portal_ETC_폐기능검사_info"])

    def test_sql_escapes_and_scopes(self):
        sql = D.delete_sql(["portal_ETC_O'Brien_info"])
        self.assertIn("'portal_ETC_O''Brien_info'", sql)
        self.assertIn("doc_type IN ('symptom_info', 'symptom_redflag')", sql)
        self.assertIn(D.BASE_ID_SQL, sql)
        self.assertTrue(sql.startswith("BEGIN;") and sql.endswith("COMMIT;"))


if __name__ == "__main__":
    unittest.main()
