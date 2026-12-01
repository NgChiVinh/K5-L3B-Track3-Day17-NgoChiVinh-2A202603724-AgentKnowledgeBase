"""Checkpoint 3 — agentic traces + LLM calls vs flat.  python -m analysis.part3_traces [ids...]
After the benchmark has run, every call here is a cache hit (free)."""
import json
import sys

from kb import agentic_rag, config, flat_rag, llm

qs = {q["id"]: q for q in json.loads((config.DATA / "questions.json").read_text(encoding="utf-8"))}
ids = sys.argv[1:] or list(qs)
rows = []
for qid in ids:
    q = qs[qid]
    llm.reset_usage()
    out = agentic_rag.answer(q["question"])
    ua = llm.reset_usage()
    flat_rag.answer(q["question"])
    uf = llm.reset_usage()
    acts = " -> ".join(["search(question)"] + [f"{t['action']}({t['arg'][:40]})" if t["action"] != "answer"
                                               else "answer" for t in out["trace"]])
    rows.append((qid, q["type"], out["steps"], out["stop"], acts, ua.calls, uf.calls,
                 ua.input_tokens + ua.output_tokens, uf.input_tokens + uf.output_tokens))
    print(f"{qid} [{q['type']}] steps={out['steps']} stop={out['stop']} sufficient={out['sufficient']}")
    print(f"   {acts}")
    print(f"   calls agentic {ua.calls} vs flat {uf.calls}; tokens {ua.input_tokens}+{ua.output_tokens} vs "
          f"{uf.input_tokens}+{uf.output_tokens}; pages {out['pages']}")
    print(f"   answer: {out['answer'][:160]!r}")
n = len(rows)
print(f"\nmean over {n}: calls agentic {sum(r[5] for r in rows) / n:.2f} vs flat {sum(r[6] for r in rows) / n:.2f}; "
      f"tokens agentic {sum(r[7] for r in rows) / n:.0f} vs flat {sum(r[8] for r in rows) / n:.0f}")
from collections import Counter
print("stop reasons:", Counter(r[3] for r in rows), "| steps:", Counter(r[2] for r in rows))
print("questions that used follow_links:", [r[0] for r in rows if "follow_links" in r[4]])
