"""앱이 실제로 쓰는 검색 코드를 Gemini·ChatGPT 49문제로 채점한다 (글자 검색, KURE-v1).

    pip install -r requirements-kure.txt
    python eval/score_app.py
"""
import json
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import rag
from search_kure import KureCorpus

QS = [q for q in json.loads((ROOT / "eval/questions_external.json").read_text(encoding="utf-8")) if q["scored"]]


def score(corpus):
    found = none_ok = none_wrong = total = 0
    t = time.time()
    for q in QS:
        hits = sorted(corpus.search(q["question"], rag.DEFAULT_ORDER, k=len(corpus.chunks)), key=lambda x: -x[1])[:3]
        hit = any(c.citation in q["gold"] for c, _ in hits)
        none = corpus.out_of_scope(q["question"])
        if q["has_basis"]:
            found += hit
            none_wrong += none
            total += hit and not none
        else:
            none_ok += none
            total += none
    return found, none_ok, none_wrong, total, (time.time() - t) / len(QS)


if __name__ == "__main__":
    yes = sum(q["has_basis"] for q in QS)
    print("| 검색 | 정답 조항을 찾음 | 없다고 맞게 안내 | 답이 있는데 없다고 함 | 종합 | 질문당 시간 |\n" + "|---" * 6 + "|")
    for name, corpus in (("글자 검색 + 예상 질문", rag.Corpus()), ("KURE-v1 + 예상 질문", KureCorpus())):
        f, ok, wrong, total, sec = score(corpus)
        print(f"| {name} | {f}/{yes} | {ok}/{len(QS) - yes} | {wrong}/{yes} | {total}/{len(QS)} | {sec:.2f}초 |")
