"""Checkpoint 7 — bootstrap CIs, accuracy on the graph-bonus group, break-even of indexing,
and a judge spot-check sheet.   python -m analysis.part7_stats"""
import json
import random
from collections import defaultdict
from itertools import combinations

from kb import config

rows = [json.loads(l) for l in (config.OUT / "bench_results.jsonl").read_text(encoding="utf-8").splitlines()]
latest = {(r["system"], r["id"]): r for r in rows}
systems = [s for s in ["closed_book", "flat", "agentic", "wiki", "graph", "hybrid"] if any(k[0] == s for k in latest)]
ids = sorted({k[1] for k in latest})
score = {s: {i: latest[(s, i)]["score"] for i in ids if (s, i) in latest} for s in systems}

# ---- bootstrap 95% CI of the accuracy difference between two systems (paired, per question)
random.seed(0)
B = 1000
samples = [[random.choice(ids) for _ in ids] for _ in range(B)]
print("Paired bootstrap (1000 resamples of the 25 questions), accuracy difference A - B:")
print("| A | B | diff | 95% CI | significant? |\n|---|---|---|---|---|")
for a, b in combinations(systems, 2):
    diff = sum(score[a][i] - score[b][i] for i in ids) / len(ids)
    ds = sorted(sum(score[a][i] - score[b][i] for i in smp) / len(smp) for smp in samples)
    lo, hi = ds[int(0.025 * B)], ds[int(0.975 * B) - 1]
    print(f"| {a} | {b} | {diff:+.1%} | [{lo:+.1%}, {hi:+.1%}] | {'yes' if lo > 0 or hi < 0 else 'no'} |")

# ---- bonus group: multi_hop + cross_component + conflict
grp = [i for i in ids if latest[(systems[0], i)]["type"] in ("multi_hop", "cross_component", "conflict")]
print(f"\nmulti_hop+cross_component+conflict ({len(grp)} q):",
      {s: f"{sum(score[s][i] for i in grp) / len(grp):.0%}" for s in systems})

# ---- per-question cost and break-even
per_q = {s: sum(latest[(s, i)]["cost_usd"] for i in ids) / len(ids) for s in systems}
tok_q = {s: sum(latest[(s, i)]["input_tokens"] + latest[(s, i)]["output_tokens"] for i in ids) / len(ids) for s in systems}
costs = json.loads((config.OUT / "index_costs.json").read_text(encoding="utf-8"))
print("\ncost per question (USD):", {s: round(c, 5) for s, c in per_q.items()})
print("tokens per question:", {s: round(t) for s, t in tok_q.items()})
for idx, sys_names in (("wiki", ["wiki"]), ("graph", ["graph", "hybrid"])):
    if idx not in costs:
        continue
    ic = costs[idx]["cost_usd"]
    for s in sys_names:
        for base in ("flat", "agentic"):
            saving = per_q[base] - per_q[s]
            n = f"{ic / saving:,.0f} questions" if saving > 0 else "never (not cheaper per question)"
            print(f"break-even {s} vs {base}: index {ic:.4f} USD, saving/q {saving:+.5f} USD -> {n}")

# ---- judge spot-check sheet: 5 answers with different scores/systems for a human to verify
random.seed(5)
pool = [r for r in latest.values() if r["system"] in ("flat", "agentic", "graph", "wiki") and r["type"] != "unanswerable"]
pick = []
for target in (0.0, 0.5, 1.0, 1.0, 0.0):
    cands = [r for r in pool if r["score"] == target and r not in pick] or [r for r in pool if r not in pick]
    pick.append(random.choice(cands))
qs = {q["id"]: q for q in json.loads((config.DATA / "questions.json").read_text(encoding="utf-8"))}
with open(config.OUT / "judge_spotcheck.md", "w", encoding="utf-8") as f:
    f.write("# Judge spot-check: verify each score by hand\n\n")
    for r in pick:
        q = qs[r["id"]]
        exp = q["expected"] if isinstance(q["expected"], str) else "\n".join(f"- {e}" for e in q["expected"])
        f.write(f"## {r['id']} · {r['system']} · judge score {r['score']}\n\n**Q:** {q['question']}\n\n"
                f"**Expected:**\n{exp}\n\n**Answer:**\n{r['answer']}\n\n**Judge reason:** {r['reason']}\n\n"
                "**My score:** ___  agree? ___\n\n---\n\n")
print("\nwrote out/judge_spotcheck.md with", [(r["id"], r["system"], r["score"]) for r in pick])
