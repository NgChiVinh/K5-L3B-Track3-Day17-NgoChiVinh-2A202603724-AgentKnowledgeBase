# Benchmark results

25 questions · generator = MODEL_STRONG (`gpt-5-nano`) · judge = same model, judge cost excluded

prices (USD per 1M tokens in / out, as recorded per row): strong 0.05 / 0.4 · fast 0.05 / 0.4

| system | accuracy | gold-page recall | latency (s) | LLM calls | tokens in / out | cost / q (USD) | errors |
|---|---|---|---|---|---|---|---|
| closed_book | 42% | 0% | 2.23 | 1.0 | 51 / 119 | 0.0000 | 0 |
| flat | 80% | 93% | 1.42 | 1.0 | 999 / 83 | 0.0001 | 0 |
| agentic | 74% | 94% | 3.76 | 2.6 | 2498 / 243 | 0.0002 | 0 |
| wiki | 54% | 94% | 1.84 | 1.0 | 2432 / 87 | 0.0002 | 0 |
| graph | 78% | 92% | 1.51 | 1.0 | 2725 / 90 | 0.0002 | 0 |
| hybrid | 80% | 98% | 1.54 | 1.0 | 2797 / 87 | 0.0002 | 0 |
| global | 36% | 68% | 27.95 | 20.0 | 22055 / 1536 | 0.0017 | 0 |

## Accuracy by question type

| type | closed_book | flat | agentic | wiki | graph | hybrid | global |
|---|---|---|---|---|---|---|---|
| aggregation (n=2) | 0% | 75% | 50% | 25% | 50% | 75% | 50% |
| conflict (n=1) | 50% | 50% | 50% | 50% | 50% | 50% | 50% |
| cross_component (n=3) | 50% | 83% | 100% | 67% | 100% | 67% | 33% |
| multi_hop (n=4) | 38% | 62% | 62% | 25% | 62% | 75% | 25% |
| single_hop (n=13) | 46% | 85% | 73% | 58% | 81% | 85% | 31% |
| unanswerable (n=2) | 50% | 100% | 100% | 100% | 100% | 100% | 75% |

## One-off indexing cost

| index | LLM calls | tokens in / out | LLM time (s) | cost (USD) |
|---|---|---|---|---|
| wiki | 132 | 212467 / 55427 | 415.5 | 0.0328 |
| graph | 110 | 116859 / 80164 | 504.4 | 0.0379 |
| communities | 19 | 32820 / 18681 | 123.5 | 0.0091 |

## Per-question scores

| id | type | closed_book | flat | agentic | wiki | graph | hybrid | global |
|---|---|---|---|---|---|---|---|---|
| q01 | single_hop | 0.5 | 0.5 | 0.5 | 0.0 | 1.0 | 1.0 | 0.0 |
| q02 | single_hop | 0.0 | 1.0 | 1.0 | 0.0 | 1.0 | 1.0 | 0.5 |
| q03 | single_hop | 0.5 | 1.0 | 0.5 | 1.0 | 0.5 | 0.5 | 0.0 |
| q04 | single_hop | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 0.5 |
| q05 | single_hop | 0.5 | 1.0 | 1.0 | 0.5 | 1.0 | 1.0 | 0.0 |
| q06 | multi_hop | 0.5 | 1.0 | 0.5 | 0.0 | 1.0 | 1.0 | 0.5 |
| q07 | aggregation | 0.0 | 0.5 | 0.5 | 0.5 | 0.5 | 0.5 | 0.0 |
| q08 | single_hop | 0.5 | 1.0 | 0.0 | 0.5 | 1.0 | 1.0 | 0.5 |
| q09 | cross_component | 0.5 | 1.0 | 1.0 | 0.5 | 1.0 | 1.0 | 0.0 |
| q10 | cross_component | 1.0 | 0.5 | 1.0 | 0.5 | 1.0 | 0.5 | 0.0 |
| q11 | conflict | 0.5 | 0.5 | 0.5 | 0.5 | 0.5 | 0.5 | 0.5 |
| q12 | single_hop | 0.5 | 1.0 | 0.5 | 0.5 | 0.5 | 1.0 | 0.0 |
| q13 | single_hop | 0.0 | 0.0 | 0.5 | 0.5 | 0.5 | 0.0 | 0.5 |
| q14 | cross_component | 0.0 | 1.0 | 1.0 | 1.0 | 1.0 | 0.5 | 1.0 |
| q15 | single_hop | 0.5 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 0.0 |
| q16 | single_hop | 0.5 | 1.0 | 1.0 | 1.0 | 0.5 | 1.0 | 0.0 |
| q17 | multi_hop | 0.5 | 0.5 | 0.5 | 0.5 | 0.5 | 0.5 | 0.5 |
| q18 | multi_hop | 0.5 | 0.5 | 1.0 | 0.5 | 0.5 | 1.0 | 0.0 |
| q19 | single_hop | 0.5 | 0.5 | 0.5 | 0.0 | 0.5 | 0.5 | 0.5 |
| q20 | single_hop | 0.5 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 |
| q21 | aggregation | 0.0 | 1.0 | 0.5 | 0.0 | 0.5 | 1.0 | 1.0 |
| q22 | single_hop | 0.5 | 1.0 | 1.0 | 0.5 | 1.0 | 1.0 | 0.5 |
| q23 | multi_hop | 0.0 | 0.5 | 0.5 | 0.0 | 0.5 | 0.5 | 0.0 |
| q24 | unanswerable | 0.5 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 |
| q25 | unanswerable | 0.5 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 0.5 |

Prices come from PRICE_* in .env at run time (placeholders unless you set them); indexing cost is priced when the index is built. Latency = max(wall time, recorded LLM time): cache hits replay the original call latency.
