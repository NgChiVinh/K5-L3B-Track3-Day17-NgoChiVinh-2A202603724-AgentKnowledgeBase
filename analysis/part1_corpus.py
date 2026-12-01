"""Part 1 — corpus statistics (no LLM).  python -m analysis.part1_corpus"""
from collections import Counter

from kb.compile_wiki import find_near_duplicates, shingles
from kb.crawl import load_pages

pages = load_pages()
print(f"{len(pages)} pages, {sum(len(p['markdown']) for p in pages):,} chars total\n")

print("| Section | Pages | Avg chars |")
print("|---|---|---|")
by_sec = Counter(p["section"] for p in pages)
for sec, n in by_sec.most_common():
    avg = sum(len(p["markdown"]) for p in pages if p["section"] == sec) / n
    print(f"| {sec} | {n} | {avg:,.0f} |")

by_len = sorted(pages, key=lambda p: len(p["markdown"]))
print("\nShortest:", [(p["slug"], len(p["markdown"])) for p in by_len[:3]])
print("Longest :", [(p["slug"], len(p["markdown"])) for p in by_len[-3:]])

dup = find_near_duplicates(pages)
print(f"\nNear-duplicate pages (5-word shingle Jaccard >= 0.5, cross-section): {len(dup)}")
sh = {p["slug"]: shingles(p["markdown"]) for p in pages}
for d, c in sorted(dup.items()):
    j = len(sh[d] & sh[c]) / len(sh[d] | sh[c])
    print(f"  {j:.2f}  {d} -> {c}")

sym = Counter(s for p in pages for s in set(p["symbols"]))
print(f"\n{len(sym)} distinct API symbols; top 15 by number of pages:")
for s, n in sym.most_common(15):
    print(f"  {n:3d}  {s}")
print(f"\nsymbols on >= 5 pages: {sum(1 for n in sym.values() if n >= 5)}; on 1 page: {sum(1 for n in sym.values() if n == 1)}")
links = Counter(t for p in pages for t in p["links"])
print("most linked-to pages:", links.most_common(5))
