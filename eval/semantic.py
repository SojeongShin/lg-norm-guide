"""무료 임베딩 모델로 의미 기반 검색을 시험한다 (개선용 질문만 사용).

    pip install onnxruntime==1.23.2 tokenizers huggingface_hub numpy
    python eval/semantic.py
"""
import json
import re
import sys
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort
from huggingface_hub import hf_hub_download
from tokenizers import Tokenizer

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import rag

# 저장소: (모델 파일, 질문 머리말, 조항 머리말, 최대 토큰, 벡터 만드는 방법)
MODELS = {
    "dragonkue-KoEn-E5-Tiny": ("exp-models/dragonkue-KoEn-E5-Tiny", "onnx/model.onnx", "query: ", "passage: ", 512, "mean"),
    "multilingual-e5-small": ("Xenova/multilingual-e5-small", "onnx/model_quantized.onnx", "query: ", "passage: ", 512, "mean"),
    "multilingual-MiniLM-L12": ("Xenova/paraphrase-multilingual-MiniLM-L12-v2", "onnx/model_quantized.onnx", "", "", 128, "mean"),
    "ko-sroberta-multitask": ("jhgan/ko-sroberta-multitask", "onnx/model.onnx", "", "", 128, "mean"),
    "bge-m3": ("Xenova/bge-m3", "onnx/model_quantized.onnx", "", "", 512, "cls"),
}
CACHE = sys.argv[1] if len(sys.argv) > 1 else None

corpus = rag.Corpus(use_questions=False)  # 예상 질문을 넣기 전 검색이 비교 기준
questions = [q for q in json.loads((ROOT / "eval/questions.json").read_text(encoding="utf-8")) if q["split"] == "dev"]


class Embedder:
    def __init__(self, repo, file, qp, pp, maxlen, pool):
        f = hf_hub_download(repo, file, cache_dir=CACHE)
        self.mb = Path(f).stat().st_size / 1e6
        self.tok = Tokenizer.from_file(hf_hub_download(repo, "tokenizer.json", cache_dir=CACHE))
        self.tok.enable_truncation(maxlen)
        pad = next(p for p in ("<pad>", "[PAD]") if self.tok.token_to_id(p) is not None)
        self.tok.enable_padding(pad_id=self.tok.token_to_id(pad), pad_token=pad)
        self.s = ort.InferenceSession(f, providers=["CPUExecutionProvider"])
        self.names = {i.name for i in self.s.get_inputs()}
        self.qp, self.pp, self.pool = qp, pp, pool

    def __call__(self, texts):
        out = []
        for i in range(0, len(texts), 8):
            enc = self.tok.encode_batch(texts[i:i + 8])
            ids = np.array([e.ids for e in enc], dtype=np.int64)
            mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
            feed = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
            h = self.s.run(None, {k: v for k, v in feed.items() if k in self.names})[0]
            v = h[:, 0] if self.pool == "cls" else (h * mask[..., None]).sum(1) / mask.sum(1, keepdims=True)
            out.append(v / np.linalg.norm(v, axis=1, keepdims=True))
        return np.concatenate(out)


def passages():
    """긴 조항은 문장 단위로 250자 안팎씩 나누고, 조각마다 조항 이름을 붙인다."""
    texts, owner = [], []
    for i, c in enumerate(corpus.chunks):
        parts, buf = [], ""
        for s in re.split(r"(?<=[.?!])\s+|\n", c.text + ("\n" + c.summary_ko if c.summary_ko else "")):
            if buf and len(buf) + len(s) > 250:
                parts.append(buf)
                buf = ""
            buf += (" " if buf else "") + s
        for p in parts + [buf]:
            texts.append(f"{c.citation}\n{p}")
            owner.append(i)
    return texts, np.array(owner)


def keyword_scores(q):
    idx = {c.id: i for i, c in enumerate(corpus.chunks)}
    s = np.zeros(len(idx))
    for c, v in corpus.search(q, rag.DEFAULT_ORDER, k=len(idx)):
        s[idx[c.id]] = v
    return s


CITE = {c.citation: i for i, c in enumerate(corpus.chunks)}
# '사례'는 상황 설명일 뿐 답이 없으므로, 걸리면 같은 주제의 '정도의 실천'을 대신 올린다
CASE = {i: CITE.get(c.citation.replace("> 사례", "> 정도의 실천"))
        for i, c in enumerate(corpus.chunks) if c.citation.endswith("> 사례")}


def case_to_rule(s, low):
    s = s.copy()
    for i, j in CASE.items():
        if j is not None:
            s[j] = max(s[j], s[i])
            s[i] = low
    return s


def rrf(*scores):
    """두 검색의 순위를 합친다(Reciprocal Rank Fusion). 점수가 0인 조항은 순위를 주지 않는다."""
    t = np.zeros(len(scores[0]))
    for s in scores:
        rank = np.empty(len(s))
        rank[np.argsort(-s, kind="stable")] = np.arange(1, len(s) + 1)
        t += np.where(s != 0, 1 / (60 + rank), 0)
    return t


def evaluate(name, score_of):
    ranks = {}
    for q in questions:
        if q["has_basis"]:
            s = score_of(q)
            order = np.argsort(-s, kind="stable")
            ranks[q["id"]] = next((r for r, i in enumerate(order, 1)
                                   if corpus.chunks[i].citation in q["gold"] and s[i] != 0), 999)
    v = list(ranks.values())
    print(f"| {name} | {sum(r <= 3 for r in v)}/{len(v)} | {sum(r == 1 for r in v)}/{len(v)} | "
          f"{sum(1 / r for r in v) / len(v):.2f} | {[k for k, r in ranks.items() if r > 3]} |", flush=True)


if __name__ == "__main__":
    texts, owner = passages()
    print(f"조항 {len(corpus.chunks)}개 → 조각 {len(texts)}개\n")
    print("| 검색 | 상위 3개 안 | 1위 | 평균 역순위 | 틀린 번호 |\n|---|---|---|---|---|")
    kw = {q["id"]: keyword_scores(q["question"]) for q in questions}
    evaluate("글자 검색", lambda q: kw[q["id"]])
    evaluate("글자 검색 + 사례→규칙", lambda q: case_to_rule(kw[q["id"]], 0.0))
    notes = []
    for name, cfg in MODELS.items():
        e = Embedder(*cfg)
        t = time.time()
        P = e([e.pp + x for x in texts])
        build = time.time() - t
        sem = {}
        t = time.time()
        for q in questions:
            sim = P @ e([e.qp + q["question"]])[0]
            s = np.full(len(corpus.chunks), -1.0)
            np.maximum.at(s, owner, sim)
            sem[q["id"]] = s
        per = (time.time() - t) / len(questions)
        evaluate(name, lambda q: sem[q["id"]])
        evaluate(f"{name} + 글자 검색", lambda q: rrf(sem[q["id"]], kw[q["id"]]))
        evaluate(f"{name} + 사례→규칙", lambda q: case_to_rule(sem[q["id"]], -1.0))
        top = lambda b: sorted(round(float(sem[q["id"]].max()), 2) for q in questions if q["has_basis"] == b)
        notes.append(f"{name}: {e.mb:.0f}MB, 조항 준비 {build:.0f}초, 질문당 {per * 1000:.0f}ms, "
                     f"최고 유사도 답 있음 {top(True)} / 답 없음 {top(False)}")
    print("\n" + "\n".join(notes))
