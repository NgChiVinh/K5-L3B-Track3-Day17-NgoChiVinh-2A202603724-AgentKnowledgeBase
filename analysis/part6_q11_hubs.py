"""Checkpoint 6 — q11 subgraph vs flat top-6, and the effect of removing the hub cut-off.
python -m analysis.part6_q11_hubs [--answer]   (--answer also generates answers: 2-4 LLM calls)"""
import json
import sys

from kb import config, graph_rag
from kb.flat_rag import format_chunks, generate
from kb.retriever import get_retriever

q = next(x for x in json.loads((config.DATA / "questions.json").read_text(encoding="utf-8")) if x["id"] == "q11")
gold = set(q["gold_pages"])
g = graph_rag.graph()
print(q["question"], "\ngold:", sorted(gold))

flat = list(dict.fromkeys(c["slug"] for c in get_retriever().search(q["question"], 6)))
print("\nflat top-6 pages:", flat, f"-> gold recall {len(gold & set(flat)) / len(gold):.2f}")


def run(label: str) -> str:
    s = graph_rag.seeds(q["question"], g)
    nodes, edges = graph_rag.expand(g, s, 2)
    ctx, pages = graph_rag.textualize(g, q["question"], nodes, edges)
    reached = sorted(n[5:] for n in nodes if n.startswith("page:"))
    hubs = sorted(n for n in nodes if g.degree(n) > 40)
    print(f"\n== {label}: seeds {s[:8]}")
    print(f"   subgraph {len(nodes)} nodes / {len(edges)} edges; {len(reached)} pages reached; hubs reached {hubs[:6]}")
    print(f"   gold pages reached: {sorted(gold & set(reached))}")
    print(f"   pages in context: {pages}  -> gold recall {len(gold & set(pages)) / len(gold):.2f}")
    print(f"   context ~{len(ctx) // 4} tokens")
    return ctx


ctx_cut = run(f"with hub cut-off (HUB_DEGREE={graph_rag.HUB_DEGREE})")
old = graph_rag.HUB_DEGREE
graph_rag.HUB_DEGREE = 10 ** 9
ctx_nocut = run("WITHOUT hub cut-off")
graph_rag.HUB_DEGREE = old

if "--answer" in sys.argv:
    for label, ctx in (("hub cut-off", ctx_cut), ("no cut-off", ctx_nocut),
                       ("flat", format_chunks(get_retriever().search(q["question"], 6)))):
        print(f"\n--- answer with {label}:\n{generate(q['question'], ctx)}")
