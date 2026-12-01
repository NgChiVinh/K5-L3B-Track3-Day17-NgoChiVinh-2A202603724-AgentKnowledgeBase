"""Checkpoint 5 — graph statistics and triple filter rates.  python -m analysis.part5_graph_stats
Re-reads the model's raw extraction replies from the LLM cache (no new calls once the graph is built)."""
import json
import random
from collections import Counter

from kb.crawl import load_pages
from kb.graph_build import load, raw_triples, validate_triples

g = load()
print(f"{g.number_of_nodes()} nodes, {g.number_of_edges()} edges\n")
print("| node type | count |\n|---|---|")
for t, n in Counter(d.get("type") for _, d in g.nodes(data=True)).most_common():
    print(f"| {t} | {n} |")
print("\n| relation | layer | count |\n|---|---|---|")
for (r, l), n in Counter((d["relation"], d.get("layer")) for *_, d in g.edges(data=True)).most_common():
    print(f"| {r} | {l} | {n} |")
print("\nedges per layer:", dict(Counter(d.get("layer") for *_, d in g.edges(data=True))))

reasons, valid_all, rejected_all = Counter(), [], []
for p in load_pages():
    valid, rejected = validate_triples(raw_triples(p), p)
    valid_all += valid
    rejected_all += [(r, t, p["slug"]) for r, t in rejected]
    reasons.update(r for r, _ in rejected)
total = len(valid_all) + len(rejected_all)
print(f"\nraw triples {total}: kept {len(valid_all)} ({len(valid_all) / total:.1%})")
for r in ("ontology", "evidence", "malformed"):
    print(f"  rejected {r:9s} {reasons[r]:4d} ({reasons[r] / total:.1%})")
print("relations kept:", dict(Counter(t["relation"] for t in valid_all).most_common()))

random.seed(17)
print("\nsample rejected (reason | page | triple):")
for r, t, s in random.sample(rejected_all, min(8, len(rejected_all))):
    print(f"  {r:9s} | {s} | {t.get('head')} -[{t.get('relation')}]-> {t.get('tail')} | ev: {str(t.get('evidence'))[:90]!r}")
print("\nsample kept triples:")
for t in random.sample(valid_all, min(25, len(valid_all))):
    print(f"  [{t['source']}] {t['head']} ({t['head_type']}) -[{t['relation']}]-> {t['tail']} ({t['tail_type']})"
          f" | {t['evidence'][:100]!r}")
json.dump({"kept": len(valid_all), "total": total, "reasons": reasons}, open("out/triple_stats.json", "w"), indent=1)
