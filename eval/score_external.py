"""Gemini·GPT가 쓴 질문으로 글자 검색과 무료 언어모델(임베딩) 8종을 비교한다.
bge-m3는 torch 2.6 미만에서 모델 파일을 열지 못해 결과에서 빠진다.

    pip install torch==2.2.2 "numpy<2" "transformers>=4.51,<4.54" "sentence-transformers<4" onnxruntime==1.23.2
    python eval/score_external.py

"없다"고 안내하는 기준은 모델마다 같은 방법으로 정한다. 예상 질문 903개를 조항 하나씩 빼고 시험해,
규정이 있는 질문을 없다고 잘못 안내하는 비율이 5%가 되는 값을 쓴다. 여기 결과를 보고 고치지 않는다.
"""
import gc
import json
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.argv = sys.argv[:1]  # semantic.py가 인자를 모델 저장 위치로 읽지 않게 한다
import numpy as np
import semantic as m
import torch
from sentence_transformers import SentenceTransformer

import rag

HERE = Path(__file__).resolve().parent
CH = m.corpus.chunks
QS = [q for q in json.loads((HERE / "questions_external.json").read_text(encoding="utf-8")) if q["scored"]]
INSIDE = [(i, t) for i, c in enumerate(CH) for t in c.questions]
OWNER = np.array([i for i, _ in INSIDE])
OUTSIDE = [t for ts in json.loads((rag.CORPUS_DIR / "out_of_scope.json").read_text(encoding="utf-8")).values() for t in ts]
QWEN = "Instruct: 직원이 겪은 상황에 대한 질문을 보고, 그 상황에 적용되는 사내 규정 조항을 찾으시오\nQuery:"
MODELS = {  # 이름: (저장소, 질문 머리말, 조항 머리말)
    "KoEn-E5-Tiny": ("exp-models/dragonkue-KoEn-E5-Tiny", "query: ", "passage: "),
    "multilingual-MiniLM-L12": ("sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2", "", ""),
    "multilingual-e5-small": ("intfloat/multilingual-e5-small", "query: ", "passage: "),
    "ko-sroberta-multitask": ("jhgan/ko-sroberta-multitask", "", ""),
    "Qwen3-Embedding-0.6B": ("Qwen/Qwen3-Embedding-0.6B", QWEN, ""),
    "multilingual-e5-large": ("intfloat/multilingual-e5-large", "query: ", "passage: "),
    "bge-m3": ("BAAI/bge-m3", "", ""),
    "KURE-v1": ("nlpai-lab/KURE-v1", "", ""),
}
OUT = HERE / "results" / "external_search.json"
results = {}


def record(name, scores, none_of, low, **info):
    rows = {}
    for q in QS:
        s = scores[q["id"]]
        order = [i for i in np.argsort(-s, kind="stable") if s[i] > low]
        rank = next((r for r, i in enumerate(order, 1) if CH[i].citation in q["gold"]), None)
        rows[q["id"]] = {"rank": rank, "top3": [CH[i].citation for i in order[:3]],
                         "says_none": None if none_of is None else bool(none_of[q["id"]])}
    results[name] = {**info, "rows": rows}

    def line(src):
        yes = [rows[q["id"]] for q in QS if q["has_basis"] and q["source"] in src]
        no = [rows[q["id"]] for q in QS if not q["has_basis"] and q["source"] in src]
        ok = lambda r, k: r["rank"] is not None and r["rank"] <= k
        mrr = sum(1 / r["rank"] for r in yes if r["rank"]) / len(yes)
        none = "- | - | -" if none_of is None else (
            f'{sum(r["says_none"] for r in no)}/{len(no)} | {sum(r["says_none"] for r in yes)}/{len(yes)} | '
            f'{sum(r["says_none"] for r in no) + sum(ok(r, 3) and not r["says_none"] for r in yes)}/{len(no) + len(yes)}')
        return f"{sum(ok(r, 3) for r in yes)}/{len(yes)} | {sum(ok(r, 1) for r in yes)}/{len(yes)} | {mrr:.2f} | {none}"

    for label, src in (("전체", ("Gemini", "GPT")), ("Gemini", ("Gemini",)), ("GPT", ("GPT",))):
        print(f"| {name} | {label} | {line(src)} |", flush=True)
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(results, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def keyword(corpus):
    idx = {c.id: i for i, c in enumerate(corpus.chunks)}
    out = {}
    for q in QS:
        s = np.zeros(len(idx))
        for c, v in corpus.search(q["question"], rag.DEFAULT_ORDER, k=len(idx)):
            s[idx[c.id]] = v
        out[q["id"]] = s
    return out


def top2(x):
    return np.sort(x, axis=-1)[..., -2:].mean(-1)


if __name__ == "__main__":
    print("| 검색 | 질문 | 상위 3개 안 | 1위 | 평균 역순위 | 없다고 맞게 안내 | 답이 있는데 없다고 함 | 종합 |\n" + "|---" * 8 + "|")
    record("글자 검색", keyword(m.corpus), None, 0)
    app = rag.Corpus()
    record("글자 검색 + 예상 질문 (챗봇)", keyword(app), {q["id"]: app.out_of_scope(q["question"]) for q in QS}, 0)
    base, owner = m.passages()
    for name, (repo, qp, pp) in MODELS.items():
        try:
            model = SentenceTransformer(repo, device="cpu", model_kwargs={"torch_dtype": torch.float32})
        except Exception as e:
            print(f"| {name} | 불러오기 실패: {type(e).__name__}: {str(e)[:150]} |", flush=True)
            continue
        model.max_seq_length = min(512, model.max_seq_length or 512)
        enc = lambda xs: model.encode(xs, batch_size=8, normalize_embeddings=True, show_progress_bar=False)
        t = time.time()
        p = enc([pp + x for x in base])
        as_passage = enc([pp + x for _, x in INSIDE])  # 예상 질문을 조항 조각처럼 검색 대상에 넣는다
        inq, outq = enc([qp + x for _, x in INSIDE]), enc([qp + x for x in OUTSIDE])  # 질문끼리 비교한다
        build = time.time() - t
        t = time.time()
        qv = np.stack([enc([qp + q["question"]])[0] for q in QS])
        per = (time.time() - t) / len(QS)

        sim = inq @ inq.T
        sim[OWNER[:, None] == OWNER[None, :]] = -1  # 같은 조항의 예상 질문은 빼고 비교한다
        margin = float(np.quantile(top2(inq @ outq.T) - top2(sim), 0.95))
        none = top2(qv @ outq.T) > top2(qv @ inq.T) + margin
        info = {"params_m": round(sum(x.numel() for x in model.parameters()) / 1e6), "build_s": round(build),
                "ms_per_question": round(per * 1000), "margin": round(margin, 3)}
        for label, vecs, o, n in ((name, p, owner, None),
                                  (f"{name} + 예상 질문", np.concatenate([p, as_passage]), np.concatenate([owner, OWNER]),
                                   dict(zip([q["id"] for q in QS], none)))):
            scores = {}
            for q, v in zip(QS, qv):
                s = np.full(len(CH), -1.0)
                np.maximum.at(s, o, vecs @ v)
                scores[q["id"]] = s
            record(label, scores, n, -1, **info)
        print(f"  {name}: {info}", flush=True)
        del model
        gc.collect()
