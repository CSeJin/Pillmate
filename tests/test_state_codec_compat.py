"""저장된 세션 호환 (#94): Chroma 필드를 지운 뒤에도 예전 세션 상태를 읽는다."""
from agents.core.models import Drug, RetrievalResult
from agents.conversation.state_codec import decode, encode


def _drug(seq, name, atc):
    return Drug(drug_id=seq, name_ko=name, name_en=None, ingredient=["성분"], indications="", dosage="",
                warnings="", category=None, updated_date=None, combination_contraindication=[],
                parent_text="", child_chunks=[], atc_code=atc)


def test_decode_drops_removed_fields():
    state = encode(RetrievalResult(drug=_drug("1", "약", "N02BE01"), score=1.0))
    state["fields"]["chroma_evidence"] = []          # 예전 세션에 남은 필드
    out = decode(state)
    assert isinstance(out, RetrievalResult) and out.drug.name_ko == "약" and not hasattr(out, "chroma_evidence")
