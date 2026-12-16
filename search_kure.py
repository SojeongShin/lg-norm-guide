"""KURE-v1(한국어 임베딩 모델)로 조항을 검색한다. 로컬 앱에서 requirements-kure.txt를 설치하면 쓰인다.

웹 데모(브라우저)는 약 2GB인 모델을 내려받기 어려워 rag.Corpus의 글자 검색을 그대로 쓴다.
조항과 예상 질문의 벡터는 corpus/kure.npz에 저장해 두고, 앱에서는 질문만 벡터로 바꾼다.
규정이나 예상 질문을 고치면 다시 만든다: python search_kure.py
"""
import hashlib
import json
import re

import numpy as np
from sentence_transformers import SentenceTransformer

import rag

MODEL = "nlpai-lab/KURE-v1"
VECTORS = rag.CORPUS_DIR / "kure.npz"
# 규정에 없는 질문인지 가르는 기준. 글자 검색과 같은 방법(규정이 있는 질문을 잘못 "없다"고 할 비율 5%)으로 정했다.
OUT_OF_SCOPE_MARGIN = -0.067


def _passages(chunks):
    """긴 조항은 문장 단위로 250자 안팎씩 나누고, 조각마다 조항 이름을 붙인다."""
    texts, owner = [], []
    for i, c in enumerate(chunks):
        parts, buf = [], ""
        for s in re.split(r"(?<=[.?!])\s+|\n", c.text + ("\n" + c.summary_ko if c.summary_ko else "")):
            if buf and len(buf) + len(s) > 250:
                parts.append(buf)
                buf = ""
            buf += (" " if buf else "") + s
        for p in parts + [buf]:
            texts.append(f"{c.citation}\n{p}")
            owner.append(i)
    return texts, owner


def _top2(x):
    return float(np.sort(x)[-2:].mean())


class KureCorpus(rag.Corpus):
    search_name = "KURE-v1"

    def __init__(self, rebuild: bool = False):
        super().__init__()
        texts, owner = _passages(self.chunks)
        inside = [(i, q) for i, c in enumerate(self.chunks) for q in c.questions]
        outside = json.loads((rag.CORPUS_DIR / "out_of_scope.json").read_text(encoding="utf-8"))
        outside = [q for qs in outside.values() for q in qs]
        everything = texts + [q for _, q in inside] + outside
        key = hashlib.sha256("\0".join([MODEL] + everything).encode()).hexdigest()

        self.model = SentenceTransformer(MODEL, device="cpu")
        self.model.max_seq_length = 512
        saved = np.load(VECTORS) if VECTORS.exists() and not rebuild else None
        if saved is not None and str(saved["key"]) == key:
            vecs = saved["vecs"].astype(np.float32)
        else:  # 규정이나 예상 질문이 바뀌었으면 다시 만든다 (CPU에서 몇 분 걸림)
            vecs = self._encode(everything)
            np.savez_compressed(VECTORS, key=key, vecs=vecs.astype(np.float16))
        n = len(texts) + len(inside)
        self.vecs, self.outside = vecs[:n], vecs[n:]  # 예상 질문도 조항처럼 검색 대상에 넣는다
        self.inside = vecs[len(texts):n]
        self.owner = np.array(owner + [i for i, _ in inside])

    def _encode(self, texts):
        return self.model.encode(texts, batch_size=8, normalize_embeddings=True, show_progress_bar=False)

    def search(self, query, categories, k=3):
        """카테고리마다 가장 비슷한 조항 k개. 점수는 코사인 유사도다."""
        scores = np.full(len(self.chunks), -1.0)
        np.maximum.at(scores, self.owner, self.vecs @ self._encode([query])[0])
        results = []
        for cat in categories:
            scored = [(c, float(s)) for c, s in zip(self.chunks, scores) if c.category == cat]
            results.extend(sorted(scored, key=lambda x: -x[1])[:k])
        return results

    def out_of_scope(self, query):
        q = self._encode([query])[0]
        return _top2(self.outside @ q) > _top2(self.inside @ q) + OUT_OF_SCOPE_MARGIN


if __name__ == "__main__":
    KureCorpus(rebuild=True)
    print(f"{VECTORS} 저장 ({VECTORS.stat().st_size / 1e6:.1f}MB)")
