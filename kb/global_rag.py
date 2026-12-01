"""Bonus — Global summaries (GraphRAG "global search", Edge et al. 2024, arXiv:2404.16130).

Local GraphRAG (graph_rag.py) starts from entities named in the question. Questions that ask
about the *whole* corpus ("which measures…", "name five languages…") have no good seed. Global
search instead pre-summarises communities of the knowledge graph and answers by map-reduce:

  index   Louvain communities on the semantic graph (pages + entities; llm, MENTIONS, MENTIONED_IN,
          RELATED, LINKS_TO edges)  ->  one summary per community (strong model, cached)
  map     each community summary -> {"score": 0-100, "points": [...]}: what it says about the question
  reduce  the highest-scoring points -> shared generate() with ANSWER_SYSTEM (same as every system)

    python -m kb.global_rag --build
    python -m kb.global_rag "Which centrality measures take link direction into account?"
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict

import networkx as nx

from . import config, llm
from .crawl import load_pages
from .flat_rag import generate
from .graph_build import load

COMMUNITY_FILE = config.OUT / "communities.json"
RESOLUTION = 1.5            # Louvain resolution: ~20 communities of 2-21 pages on this corpus
SEED = 17
MAX_FACTS_PER_COMMUNITY = 60
MAX_REDUCE_CHARS = 9000     # context budget for the reduce step (~2.2K tokens, similar to graph/hybrid)
SEMANTIC = {"MENTIONS", "MENTIONED_IN", "RELATED", "LINKS_TO"}

SUMMARY_SYSTEM = """You write a community report for a knowledge graph built from the Graph Nexus
JavaScript SDK docs. A community is a group of pages and entities that are densely connected.
Using ONLY the facts provided, reply in markdown:
# <short title naming the community's theme>
<3-5 sentence overview of what this group of pages covers>
## Findings
- <one self-contained finding per bullet; keep exact API names, option names, values and lists;
   end every bullet with its source slug(s) in square brackets, e.g. [graph-nexus-features-pdf-export]>
At most 15 findings. Prefer facts that enumerate or compare things (lists, defaults, which X do Y)."""

MAP_SYSTEM = """You help answer a question about the Graph Nexus SDK from ONE community report.
Reply with one JSON object and nothing else:
{"score": <0-100, how much this report helps answer the question; 0 if irrelevant>,
 "points": ["<a fact from the report that helps, with its [slug] citation>", ...]}
Use only the report. Copy exact names and values. At most 8 points."""


# --------------------------------------------------------------------------- index
def semantic_graph(g: nx.MultiDiGraph) -> nx.Graph:
    """Undirected weighted graph of pages + entities, without structural nodes and edges."""
    u_graph = nx.Graph()
    for u, v, d in g.edges(data=True):
        if d.get("layer") != "llm" and d["relation"] not in SEMANTIC:
            continue
        if {g.nodes[u].get("type"), g.nodes[v].get("type")} & {"Section", "Object"}:
            continue
        w = float(d.get("weight", 1))
        if u_graph.has_edge(u, v):
            u_graph[u][v]["weight"] += w
        else:
            u_graph.add_edge(u, v, weight=w)
    return u_graph


def communities(g: nx.MultiDiGraph) -> list[dict]:
    """Louvain communities that contain at least one page, largest first."""
    parts = nx.community.louvain_communities(semantic_graph(g), weight="weight",
                                             resolution=RESOLUTION, seed=SEED)
    out = []
    for nodes in parts:
        pages = sorted(n[5:] for n in nodes if n.startswith("page:"))
        if pages:
            out.append({"pages": pages, "entities": sorted(n for n in nodes if not n.startswith("page:"))})
    out.sort(key=lambda c: -len(c["pages"]))
    for i, c in enumerate(out):
        c["id"] = f"c{i:02d}"
    return out


def _community_facts(c: dict, g: nx.MultiDiGraph, notes: dict) -> list[tuple[str, str]]:
    """Page-note facts of the member pages, then llm triples inside the community."""
    facts = [(s, f) for s in c["pages"] for f in notes.get(s, {}).get("facts", [])]
    members = set(c["entities"]) | {f"page:{s}" for s in c["pages"]}
    for u, v, d in g.edges(data=True):
        if d.get("layer") == "llm" and u in members and v in members:
            facts.append((d["source"], f'{g.nodes[u].get("label", u)} {d["relation"]} '
                                       f'{g.nodes[v].get("label", v)} ("{d.get("evidence", "")}")'))
    return facts[:MAX_FACTS_PER_COMMUNITY]


def summarize(c: dict, g: nx.MultiDiGraph, notes: dict, titles: dict) -> str:
    pages = "\n".join(f"- {s}: {titles.get(s, s)}" for s in c["pages"])
    facts = "\n".join(f"[{s}] {f}" for s, f in _community_facts(c, g, notes))
    prompt = f"Pages in this community:\n{pages}\n\nFacts (source slug first):\n{facts}\n\nWrite the report."
    text = llm.chat(prompt, system=SUMMARY_SYSTEM, tier="strong", max_tokens=3000).strip()
    if not text:
        text = llm.chat(prompt, system=SUMMARY_SYSTEM, tier="strong", max_tokens=6000).strip()
    return text


def build() -> dict:
    from .compile_wiki import NOTES_FILE, _save_index_cost
    if not NOTES_FILE.exists():
        raise SystemExit("out/page_notes.json missing: run `python -m kb.compile_wiki` first")
    notes = json.loads(NOTES_FILE.read_text(encoding="utf-8"))
    titles = {p["slug"]: p["title"] for p in load_pages()}
    g = load()
    llm.reset_usage()
    comms = communities(g)
    print(f"  {len(comms)} communities, pages per community: {[len(c['pages']) for c in comms]}")
    for c, text in zip(comms, llm.pmap(lambda c: summarize(c, g, notes, titles), comms)):
        c["summary"] = text
        c["title"] = (re.search(r"^# (.+)$", text, re.M) or [None, c["id"]])[1].strip()
    COMMUNITY_FILE.write_text(json.dumps(comms, indent=1, ensure_ascii=False), encoding="utf-8")
    u = llm.reset_usage()
    stats = {"communities": len(comms), "resolution": RESOLUTION, "calls": u.calls,
             "input_tokens": u.input_tokens, "output_tokens": u.output_tokens,
             "llm_seconds": round(u.seconds, 1), "cost_usd": round(u.cost_usd(), 4)}
    _save_index_cost("communities", stats)
    return stats


# --------------------------------------------------------------------------- query
def _load() -> list[dict]:
    if not COMMUNITY_FILE.exists():
        raise SystemExit("out/communities.json missing: run `python -m kb.global_rag --build` first")
    return json.loads(COMMUNITY_FILE.read_text(encoding="utf-8"))


def map_step(question: str, c: dict) -> dict:
    prompt = f"Question: {question}\n\nCommunity report ({c['id']}):\n{c['summary']}"
    data = llm.parse_json(llm.chat(prompt, system=MAP_SYSTEM, tier="fast", max_tokens=600), default={})
    if not isinstance(data, dict):
        data = {}
    try:
        score = max(0.0, min(100.0, float(data.get("score", 0))))
    except (TypeError, ValueError):
        score = 0.0
    points = [str(p).strip() for p in (data.get("points") or []) if str(p).strip()] if score > 0 else []
    return {"id": c["id"], "score": score, "points": points}


def answer(question: str) -> dict:
    comms = _load()
    partial = sorted(llm.pmap(lambda c: map_step(question, c), comms, workers=8), key=lambda m: -m["score"])
    lines, used = [], []
    for m in partial:
        if not m["points"]:
            continue
        block = f"[community {m['id']}, helpfulness {m['score']:.0f}]\n" + "\n".join(f"- {p}" for p in m["points"])
        if sum(len(x) for x in lines) + len(block) > MAX_REDUCE_CHARS:
            break
        lines.append(block)
        used.append(m["id"])
    context = "\n\n".join(lines) or "(no community report was relevant)"
    known = {p["slug"] for p in load_pages()}
    pages = [s for s in dict.fromkeys(re.findall(r"\[([a-z0-9][a-z0-9-]*)", context)) if s in known]
    return {"answer": generate(question, context), "pages": pages, "communities": used,
            "context_tokens": llm.approx_tokens(context)}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="*")
    ap.add_argument("--build", action="store_true", help="detect communities and summarise them")
    args = ap.parse_args()
    if args.build:
        print(json.dumps(build(), indent=2))
    else:
        q = " ".join(args.question) or "Which centrality measures take link direction into account?"
        out = answer(q)
        print(out["answer"], "\n\ncommunities:", out["communities"], "\npages:", ", ".join(out["pages"]))
