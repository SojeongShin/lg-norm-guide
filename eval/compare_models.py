"""Claude 모델과 규정 전달 방식을 바꿔 가며 답변 정확도, 비용, 시간을 비교한다.

    .venv/bin/python eval/compare_models.py count            # 토큰 수만 확인 (무료)
    .venv/bin/python eval/compare_models.py run opus --limit 1
    .venv/bin/python eval/compare_models.py run opus sonnet haiku opus-search
    .venv/bin/python eval/compare_models.py summary

- 개선용 20개로 비교한다. 최종 10개는 마지막에만 --split test로 잰다.
- 지금까지 쓴 금액이 --max-usd(기본 5달러)에 가까워지면 멈춘다.
- 이미 받은 답은 다시 부르지 않는다. 결과는 eval/results/에 쌓인다.
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import anthropic
import rag

OUT = ROOT / "eval" / "results"
EFFORT = "low"  # 앱 기본값과 같게 두고 모델만 바꾼다
MAX_TOKENS = 8000

# 100만 토큰당 달러: 입력, 5분 캐시 쓰기, 캐시 읽기, 출력 (2026-12 요금표)
PRICE = {
    "claude-opus-5-5": (4.0, 5.0, 0.20, 20.0),
    "claude-sonnet-5-5": (2.0, 2.5, 0.10, 10.0),
    "claude-haiku-5-5": (0.10, 0.125, 0.01, 0.50),
}
HAIKU_LONG = (0.50, 0.625, 0.05, 2.50)  # 프롬프트가 10만 토큰을 넘을 때

# 이름: (모델, 규정 전달 방식)
CONFIGS = {
    "opus": ("claude-opus-5-5", "full"),
    "sonnet": ("claude-sonnet-5-5", "full"),
    "haiku": ("claude-haiku-5-5", "full"),
    "opus-search": ("claude-opus-5-5", "search"),
}

corpus = rag.Corpus()


def build_request(config: str, question: str) -> dict:
    model, mode = CONFIGS[config]
    cats = rag.DEFAULT_ORDER
    retrieved = corpus.search(question, cats)
    if mode == "full":
        # 질문을 연달아 보내므로 1시간 대신 더 싼 5분 캐시를 쓴다
        system = [{**b, "cache_control": {"type": "ephemeral"}} for b in rag.build_system(corpus)]
    else:
        docs = "\n\n".join(f"[[출처: {c.citation}]]\n{c.text}" + (f"\n(한글 요약: {c.summary_ko})" if c.summary_ko else "")
                           for c, _ in retrieved)
        system = [{"type": "text", "text": f"{rag.SYSTEM_RULES}\n\n<규범문서>\n{docs}\n</규범문서>"}]
    return {
        "model": model,
        "system": system,
        "messages": [{"role": "user", "content": rag.build_user_turn(question, cats, retrieved, False)}],
        "output_config": {"effort": EFFORT, "format": {"type": "json_schema", "schema": rag.RESPONSE_SCHEMA}},
    }


def cost(model: str, u: dict) -> float:
    prompt = u["input"] + u["cache_write"] + u["cache_read"]
    p = HAIKU_LONG if model == "claude-haiku-5-5" and prompt > 100_000 else PRICE[model]
    return (u["input"] * p[0] + u["cache_write"] * p[1] + u["cache_read"] * p[2] + u["output"] * p[3]) / 1e6


def ask(client, config: str, q: dict) -> dict:
    req = build_request(config, q["question"])
    start = time.monotonic()
    with client.messages.stream(max_tokens=MAX_TOKENS, **req) as stream:
        msg = stream.get_final_message()
    seconds = time.monotonic() - start
    u = {"input": msg.usage.input_tokens, "output": msg.usage.output_tokens,
         "cache_write": msg.usage.cache_creation_input_tokens or 0,
         "cache_read": msg.usage.cache_read_input_tokens or 0}
    row = {"id": q["id"], "model": msg.model, "stop_reason": msg.stop_reason, "seconds": round(seconds, 1),
           "usage": u, "usd": cost(req["model"], u), "answer": None}
    if msg.stop_reason == "end_turn":
        row["answer"] = json.loads(next(b.text for b in msg.content if b.type == "text"))
    return row


def grade(q: dict, row: dict) -> dict:
    """정답 조항 인용, 근거 유무 판단, 없는 조항 인용 수를 자동으로 확인한다."""
    a = row["answer"]
    if a is None:
        return {"ok": False, "fake": 0, "cited": 0}
    sources = [s for c in a["cards"] if c["relevance"] != "none" for s in c["sources"]] if a["has_basis"] else []
    matched = [corpus.match_source(s) for s in sources]
    if q["has_basis"]:
        ok = a["has_basis"] and any(m and m.citation in q["gold"] for m in matched)
    else:
        ok = not a["has_basis"]
    return {"ok": ok, "fake": sum(m is None for m in matched), "cited": len(sources)}


def path(config: str, split: str) -> Path:
    return OUT / f"{split}_{config}.json"


def load(p: Path) -> list[dict]:
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []


def spent() -> float:
    return sum(r["usd"] for p in OUT.glob("*.json") for r in load(p))


def questions(split: str) -> list[dict]:
    return [q for q in json.loads((ROOT / "eval/questions.json").read_text(encoding="utf-8")) if q["split"] == split]


def make_client():
    env = ROOT / ".env"  # git에 올라가지 않는 파일
    if not os.environ.get("ANTHROPIC_API_KEY") and env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition("=")
            if k.strip() == "ANTHROPIC_API_KEY":
                return anthropic.Anthropic(api_key=v.strip().strip("\"'"))
    return anthropic.Anthropic()


def run(client, configs, split, limit, max_usd):
    OUT.mkdir(exist_ok=True)
    for config in configs:
        p = path(config, split)
        rows = load(p)
        done = {r["id"] for r in rows}
        todo = [q for q in questions(split) if q["id"] not in done][:limit]
        for q in todo:
            # 가장 비싼 경우(캐시 새로 쓰기 + 긴 답)를 1.1달러로 잡아 한도를 넘지 않게 한다
            reserve = {"claude-opus-5-5": 1.1, "claude-sonnet-5-5": 0.55, "claude-haiku-5-5": 0.15}[CONFIGS[config][0]]
            if spent() + reserve > max_usd:
                print(f"한도 {max_usd}달러에 가까워져 멈춥니다. 지금까지 {spent():.2f}달러")
                return
            row = ask(client, config, q)
            rows.append(row)
            p.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            g = grade(q, row)
            print(f'{config} {q["id"]:>2} {"O" if g["ok"] else "X"} {row["seconds"]:>5.1f}초 ${row["usd"]:.4f} {row["usage"]}', flush=True)
    print(f"지금까지 쓴 금액: {spent():.2f}달러")


def summary(split):
    qs = {q["id"]: q for q in questions(split)}
    print("| 구성 | 답 있는 질문 | 답 없는 질문 | 없는 조항 인용 | 인용 수(평균) | 보낸 토큰(중앙값) | 질문당 비용(캐시 적중) | 걸린 시간(중앙값) |")
    print("|---|---|---|---|---|---|---|---|")
    mid = lambda v: sorted(v)[len(v) // 2]
    for config in CONFIGS:
        rows = [r for r in load(path(config, split)) if r["id"] in qs]
        if not rows:
            continue
        gs = [(qs[r["id"]], r, grade(qs[r["id"]], r)) for r in rows]
        yes = [g["ok"] for q, _, g in gs if q["has_basis"]]
        no = [g["ok"] for q, _, g in gs if not q["has_basis"]]
        warm = [r for r in rows if r["usage"]["cache_write"] < 5000]  # 첫 질문(캐시 쓰기) 제외
        usd = f'${sum(r["usd"] for r in warm) / len(warm):.4f}' if warm else "-"
        sent = mid([r["usage"]["input"] + r["usage"]["cache_write"] + r["usage"]["cache_read"] for r in rows])
        print(f'| {config} | {sum(yes)}/{len(yes)} | {sum(no)}/{len(no)} | {sum(g["fake"] for *_, g in gs)} | '
              f'{sum(g["cited"] for *_, g in gs) / len(gs):.1f} | {sent:,} | {usd} | {mid([r["seconds"] for r in rows])}초 |')
        wrong = [q["id"] for q, _, g in gs if not g["ok"]]
        if wrong:
            print(f"<!-- {config} 틀린 번호: {wrong} -->")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["count", "run", "summary"])
    ap.add_argument("configs", nargs="*", default=[])
    ap.add_argument("--split", choices=["dev", "test"], default="dev")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--max-usd", type=float, default=5.0)
    a = ap.parse_args()
    names = a.configs or list(CONFIGS)
    if bad := set(names) - set(CONFIGS):
        ap.error(f"없는 구성: {bad}")
    if a.cmd == "summary":
        return summary(a.split)
    client = make_client()
    if a.cmd == "count":
        q = questions("dev")[0]["question"]
        for n in names:
            req = build_request(n, q)
            print(n, client.messages.count_tokens(**req).input_tokens)
    else:
        run(client, names, a.split, a.limit, a.max_usd)


if __name__ == "__main__":
    main()
