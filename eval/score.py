"""평가용 질문으로 조항 검색 점수를 잰다.

    .venv/bin/python eval/score.py          # 개선용 20개
    .venv/bin/python eval/score.py test     # 최종 10개 (마지막에만)

답이 있는 질문: 네 문서를 합쳐 점수 상위 3개 안에 정답 조항이 하나라도 있으면 맞음.
답이 없는 질문: 데모 화면이 조항을 보여 주지 않고 "찾지 못했다"고 하면 맞음.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import demo
import rag

split = sys.argv[1] if len(sys.argv) > 1 else "dev"
questions = [q for q in json.loads((ROOT / "eval/questions.json").read_text(encoding="utf-8")) if q["split"] == split]
assert questions, f"질문 없음: {split}"
corpus = rag.Corpus()
cats = rag.DEFAULT_ORDER
hit1 = hit3 = hint = none_ok = 0
rr = 0.0
answerable = [q for q in questions if q["has_basis"]]

for q in questions:
    ranked = sorted(corpus.search(q["question"], cats, k=len(corpus.chunks)), key=lambda x: -x[1])
    retrieved = corpus.search(q["question"], cats)  # 앱이 실제로 쓰는 문서별 상위 3개
    if q["has_basis"]:
        rank = next((i for i, (c, _) in enumerate(ranked, 1) if c.citation in q["gold"]), None)
        ok = rank is not None and rank <= 3
        hit1 += rank == 1
        hit3 += ok
        rr += 1 / rank if rank else 0
        in_hint = any(c.citation in q["gold"] for c, _ in retrieved)
        hint += in_hint
        print(f'{"O" if ok else "X"} {q["id"]:>2} 정답 순위 {rank or "-":>3} 힌트 {"O" if in_hint else "X"} | {q["question"]}')
    else:
        shown = demo.answer(corpus, q["question"], [""], cats, retrieved, False)["cards"]
        ok = not shown
        none_ok += ok
        print(f'{"O" if ok else "X"} {q["id"]:>2} (답 없음) 조항 {sum(len(c["sources"]) for c in shown)}개 표시 | {q["question"]}')
    if not ok:
        for c, s in ranked[:3]:
            print(f"        {s:6.2f} {c.citation}")

n, m = len(answerable), len(questions) - len(answerable)
print(f"\n[{split}] 상위 3개 안 {hit3}/{n} · 1위 {hit1}/{n} · 평균 역순위 {rr / n:.2f} · 앱 힌트(문서별 3개) 안 {hint}/{n}"
      f" · 답 없음 안내 {none_ok}/{m}")
