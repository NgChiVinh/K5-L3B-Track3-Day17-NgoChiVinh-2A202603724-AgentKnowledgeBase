"""Checkpoint 2 — fixed vs heading chunks (BM25 only, no LLM).
For every answerable question: gold-page recall in the top-k chunks, and the rank of the first
chunk that comes from a gold page (reciprocal rank -> MRR).     python -m analysis.part2_chunking"""
import json

from kb import config
from kb.retriever import get_retriever

qs = [q for q in json.loads((config.DATA / "questions.json").read_text(encoding="utf-8")) if q["gold_pages"]]
STRATS = ("fixed", "heading")
agg = {s: {"r3": 0.0, "r6": 0.0, "mrr": 0.0} for s in STRATS}
print("| id | type | fixed: first gold rank / recall@6 | heading: first gold rank / recall@6 |")
print("|---|---|---|---|")
for q in qs:
    gold = set(q["gold_pages"])
    cells = []
    for s in STRATS:
        hits = get_retriever(s).search(q["question"], 20)
        first = next((h["rank"] for h in hits if h["slug"] in gold), None)
        r3 = len({h["slug"] for h in hits[:3]} & gold) / len(gold)
        r6 = len({h["slug"] for h in hits[:6]} & gold) / len(gold)
        agg[s]["r3"] += r3
        agg[s]["r6"] += r6
        agg[s]["mrr"] += 1 / first if first else 0
        cells.append(f"{first or '>20'} / {r6:.2f}")
    print(f"| {q['id']} | {q['type']} | {cells[0]} | {cells[1]} |")
n = len(qs)
print(f"\n{n} answerable questions")
for s in STRATS:
    a = agg[s]
    print(f"{s:8s} recall@3 {a['r3'] / n:.2f}  recall@6 {a['r6'] / n:.2f}  MRR {a['mrr'] / n:.2f}")
