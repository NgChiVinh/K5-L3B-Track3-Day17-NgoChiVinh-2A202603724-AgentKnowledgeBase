"""Part 6 — GraphRAG: answer by walking the knowledge graph, not by ranking chunks.

    seeds     entities/symbols named in the question  +  pages BM25 likes best
    expand    breadth-first walk up to `hops`, skipping structural edges and hub nodes
    textualize  typed facts  "head -[REL]-> tail  (source; evidence)"  + best chunk per reached page

Global/community summaries (Edge et al., 2024) are a stretch goal; this is the *local* variant.

    python -m kb.graph_rag "Can I use the 3D view together with map mode?"
    python -m kb.graph_rag --related "map mode"
"""
from __future__ import annotations

import argparse
import re
from collections import deque
from functools import lru_cache

from . import llm
from .flat_rag import generate
from .graph_build import canon, load
from .retriever import get_retriever, tokenize

SKIP_RELATIONS = {"IN_SECTION", "NEXT", "MEMBER_OF"}   # structural: they connect everything to everything
HUB_DEGREE = 40                                        # do not expand *through* nodes busier than this
MAX_FACTS = 40
MAX_PAGES = 6


@lru_cache(maxsize=1)
def graph():
    return load()


def _label(g, n: str) -> str:
    return g.nodes[n].get("label", n)


# --------------------------------------------------------------------------- seeds
def seeds(question: str, g=None, k_pages: int = 3) -> list[str]:
    """Return seed node ids for the question, most specific first, no duplicates:
      1. every Symbol / Entity node whose canonical label occurs in the question
         (match whole words; for single-word labels require length >= 4 to avoid noise),
      2. the pages of the top-`k_pages` BM25 chunks for the question ("page:<slug>").
    """
    g = g or graph()
    text = canon(question)
    out: list[str] = []
    for label, ids in _label_index(g):                  # longest labels first
        if " " not in label and len(label) < 4:
            continue
        pat = r"(?<![a-z0-9_.])" + re.escape(label) + r"(?![a-z0-9_])"
        m = re.search(pat, text)
        if not m:
            continue
        out.extend(ids)
        # blank the match so a shorter label inside it ("map" in "map mode") cannot seed again
        text = text[:m.start()] + " " * (m.end() - m.start()) + text[m.end():]
    pages: list[str] = []
    for c in get_retriever().search(question, k_pages * 3):
        pid = f"page:{c['slug']}"
        if pid in g and pid not in pages:
            pages.append(pid)
        if len(pages) == k_pages:
            break
    return list(dict.fromkeys(out + pages))


def _label_index(g) -> list[tuple[str, list[str]]]:
    """[(canonical label, [node ids])] for Symbol/Entity nodes, longest label first."""
    by_label: dict[str, list[str]] = {}
    for n, d in g.nodes(data=True):
        if d.get("type") in ("Page", "Section", "Object"):
            continue
        label = canon(str(d.get("label", "")))
        if label:
            by_label.setdefault(label, []).append(n)
    return sorted(by_label.items(), key=lambda kv: (-len(kv[0]), kv[0]))


# --------------------------------------------------------------------------- expand
def expand(g, start: list[str], hops: int = 2) -> tuple[set[str], list[tuple]]:
    """Breadth-first walk from the seeds over edges in BOTH directions (g.out_edges and
    g.in_edges), up to `hops` steps. Ignore edges whose relation is in SKIP_RELATIONS.
    A node with total degree > HUB_DEGREE may be reached but is not expanded further
    (seeds are always expanded). Returns (visited nodes, list of traversed edges as
    (u, v, data) tuples, each edge once)."""
    start = [s for s in dict.fromkeys(start) if s in g]
    seed_set = set(start)
    visited: set[str] = set(start)
    seen_edges: set[tuple] = set()
    edges: list[tuple] = []
    frontier = deque((s, 0) for s in start)
    while frontier:
        n, depth = frontier.popleft()
        if depth >= hops:
            continue
        if n not in seed_set and g.degree(n) > HUB_DEGREE:
            continue                                   # reached, but never walk *through* a hub
        for u, v, k, d in list(g.out_edges(n, keys=True, data=True)) + list(g.in_edges(n, keys=True, data=True)):
            if d.get("relation") in SKIP_RELATIONS:
                continue
            if (u, v, k) not in seen_edges:
                seen_edges.add((u, v, k))
                edges.append((u, v, d))
            other = v if u == n else u
            if other not in visited:
                visited.add(other)
                frontier.append((other, depth + 1))
    return visited, edges


# --------------------------------------------------------------------------- textualize
def _edge_score(d: dict, question_tokens: set[str], g, u, v) -> float:
    """Prefer semantic (llm) edges and edges whose endpoints share words with the question."""
    words = set(tokenize(_label(g, u) + " " + _label(g, v)))
    return {"llm": 3.0, "derived": 1.0}.get(d.get("layer"), 0.5) + len(words & question_tokens)


def textualize(g, question: str, nodes: set[str], edges: list[tuple]) -> tuple[str, list[str]]:
    """Turn the subgraph into LLM context. Returns (context text, page slugs used).

    * Facts: keep llm-layer and RELATED/LINKS_TO/MENTIONS edges, rank them with _edge_score,
      keep the top MAX_FACTS, one line each:
          Chart.layout -[REQUIRES]-> chart.load   [graph-nexus-api-chart-layout] "evidence..."
      (llm edges carry an evidence quote; other edges just the source slug).
    * Passages: for the reached pages (page:<slug> nodes), rank them by how many kept facts
      cite them, keep MAX_PAGES, and add the best BM25 chunk *from that page* for the question.
      Format passages as "[slug] text" so generate() can cite them.
    """
    qtok = set(tokenize(question))
    kept = [(u, v, d) for u, v, d in edges
            if d.get("layer") == "llm" or d.get("relation") in FACT_RELATIONS]
    kept.sort(key=lambda e: -_edge_score(e[2], qtok, g, e[0], e[1]))
    kept = kept[:MAX_FACTS]

    def name(n: str) -> str:                           # pages by slug so the generator can cite them
        return n[5:] if n.startswith("page:") else _label(g, n)

    lines, cites = [], {}
    for u, v, d in kept:
        if d.get("layer") == "llm":
            srcs = [d.get("source", "")]
            line = f'{name(u)} -[{d["relation"]}]-> {name(v)}   [{srcs[0]}] "{d.get("evidence", "")}"'
        else:
            srcs = [n[5:] for n in (u, v) if n.startswith("page:")] or [d.get("source", "")]
            line = f'{name(u)} -[{d["relation"]}]-> {name(v)}   [{", ".join(srcs)}]'
        lines.append(line)
        for s in srcs:
            if s and f"page:{s}" in g:
                cites[s] = cites.get(s, 0) + 1

    reached = [n[5:] for n in nodes if n.startswith("page:")]
    candidates = list(dict.fromkeys(list(cites) + reached))
    # rank = how many kept facts cite the page + how well its best chunk matches the question
    # (BM25, scaled to 0..3) so a well-linked but off-topic page cannot crowd out the relevant ones
    rel = {s: _page_bm25(s, question) for s in candidates}
    top = max(rel.values(), default=0) or 1.0
    ranked = sorted(candidates, key=lambda s: -(cites.get(s, 0) + 3 * rel[s] / top))[:MAX_PAGES]
    passages = [p for p in (_best_chunk(s, question) for s in ranked) if p]
    context = ("Graph facts (head -[RELATION]-> tail   [source page] \"evidence\"):\n"
               + ("\n".join(lines) or "(none)")
               + "\n\nPassages:\n" + "\n\n".join(f"[{c['slug']}] {c['text']}" for c in passages))
    llm_sources = [d.get("source", "") for _, _, d in kept if d.get("layer") == "llm"]
    used = list(dict.fromkeys([c["slug"] for c in passages] + [s for s in llm_sources if s]))
    return context, used


FACT_RELATIONS = {"RELATED", "LINKS_TO", "MENTIONS"}


@lru_cache(maxsize=1)
def _chunks_by_page() -> dict[str, list[int]]:
    by: dict[str, list[int]] = {}
    for i, c in enumerate(get_retriever().chunks):
        by.setdefault(c["slug"], []).append(i)
    return by


def _best_chunk(slug: str, question: str) -> dict | None:
    """The heading chunk of `slug` that BM25 scores highest for the question (first chunk if none match)."""
    ids = _chunks_by_page().get(slug)
    if not ids:
        return None
    r = get_retriever()
    scores = _question_scores(question)
    return r.chunks[max(ids, key=lambda i: (scores[i], -i))]


def _page_bm25(slug: str, question: str) -> float:
    ids = _chunks_by_page().get(slug)
    scores = _question_scores(question)
    return max((scores[i] for i in ids), default=0.0) if ids else 0.0


@lru_cache(maxsize=64)
def _question_scores(question: str) -> tuple[float, ...]:
    return tuple(get_retriever().bm25.scores(tokenize(question)))


# --------------------------------------------------------------------------- answer
def answer(question: str, hops: int = 2, hybrid: bool = False) -> dict:
    """GraphRAG answer. hybrid=True also appends the flat-RAG top-4 chunks (graph + text)."""
    g = graph()
    start = seeds(question, g)
    nodes, edges = expand(g, start, hops)
    context, pages = textualize(g, question, nodes, edges)
    if hybrid:
        extra = [c for c in get_retriever().search(question, 4) if c["slug"] not in pages]
        context += "\n\n" + "\n\n".join(f"[{c['slug']}] {c['text']}" for c in extra)
        pages += list(dict.fromkeys(c["slug"] for c in extra))
    return {"answer": generate(question, context), "pages": pages, "seeds": start[:10],
            "subgraph": {"nodes": len(nodes), "edges": len(edges)},
            "context_tokens": llm.approx_tokens(context)}


def related(entity: str, g=None) -> list[str]:
    """Every semantic (llm-layer) edge touching an entity, for exploration in class."""
    g = g or graph()
    key = canon(entity)
    nodes = [n for n, d in g.nodes(data=True) if canon(d.get("label", "")) == key]
    out = []
    for n in nodes:
        for u, v, d in list(g.out_edges(n, data=True)) + list(g.in_edges(n, data=True)):
            if d.get("layer") == "llm":
                out.append(f"{_label(g, u)} -[{d['relation']}]-> {_label(g, v)}  [{d['source']}]")
    return sorted(set(out))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="*")
    ap.add_argument("--related")
    ap.add_argument("--hybrid", action="store_true")
    args = ap.parse_args()
    if args.related:
        print("\n".join(related(args.related)) or "(no semantic edges: did you build with the LLM layer?)")
    else:
        q = " ".join(args.question) or "Can I use the 3D view together with map mode?"
        out = answer(q, hybrid=args.hybrid)
        print(out["answer"], "\n\npages:", ", ".join(out["pages"]))
        print("seeds:", out["seeds"], "| subgraph:", out["subgraph"])
