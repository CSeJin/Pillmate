"""임베딩 프로세스 테스트용 가짜 E5 (#196). 문장 길이로 만든 정규화 벡터 (numpy 없이)."""
import math


def vec(text, normalize=True):
    v = [float(len(text)), 1.0, 0.0]
    if normalize:
        n = math.sqrt(sum(x * x for x in v))
        v = [x / n for x in v]
    return v


class FakeE5:
    def encode(self, texts, normalize_embeddings=True):
        if any(t == "query: boom" for t in texts):
            raise ValueError("boom")
        return [vec(t, normalize_embeddings) for t in texts]


def load():
    return FakeE5()
