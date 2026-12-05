# KPI Evaluation Report

Gold set: 16 questions (8 multi-hop, 2–3 hop) over synthetic corpus; tenants alpha+beta.

| KPI | Result | Target | Pass |
|---|---|---|---|
| Context Recall@K (gold triples in pruned context) | 1.000 | ≥ 0.90 | True |
| Faithfulness (claims supported by cited edges) | 1.000 | ≥ 0.95 | True |
| Multi-hop accuracy (all gold edges cited + facts present) | 100.0% (n=8) | ≥ 88% | True |
| Token reduction — pruning only (cold) | 89.3% | ≥ 40% | True |
| Token reduction — blended, 50% cache-hit workload (assumption) | 94.7% | ≥ 40% | True |
| P95 latency, cold (in-process, single request at a time) | 252 ms | < 2500 ms | True |
| P95 latency, semantic-cache hit | 7 ms | < 400 ms | True |

Exact-repeat cache hit ratio: 100%; paraphrase semantic hits at cosine ≥ 0.94: 3/4.

**Definitions.** Token baseline = full text of every chunk backing every edge reachable within max_hops (naive graph-RAG context). Optimized = compact cited triples after top-K/relevance pruning. Faithfulness uses the in-graph `citation_verifier` (rule-based: citation exists, backs the edge, and the claim names the edge's entities) — it is a structural groundedness check, not an LLM judge. Gold set is small and synthetic; treat numbers as regression metrics, not clinical validation.

| id | type | recall(ctx) | recall(ans) | correct | faith | red. | ms |
|---|---|---|---|---|---|---|---|
| Q01 | single | 1.00 | 1.00 | True | 1.00 | 97% | 251 |
| Q02 | single | 1.00 | 1.00 | True | 1.00 | 95% | 233 |
| Q03 | single | 1.00 | 1.00 | True | 1.00 | 83% | 210 |
| Q04 | single | 1.00 | 1.00 | True | 1.00 | 97% | 242 |
| Q05 | single | 1.00 | 1.00 | True | 1.00 | 75% | 209 |
| Q06 | single | 1.00 | 1.00 | True | 1.00 | 98% | 180 |
| Q07 | single | 1.00 | 1.00 | True | 1.00 | 98% | 168 |
| Q08 | multi | 1.00 | 1.00 | True | 1.00 | 92% | 211 |
| Q09 | multi | 1.00 | 1.00 | True | 1.00 | 84% | 200 |
| Q10 | multi | 1.00 | 1.00 | True | 1.00 | 71% | 256 |
| Q11 | multi | 1.00 | 1.00 | True | 1.00 | 92% | 180 |
| Q12 | multi | 1.00 | 1.00 | True | 1.00 | 91% | 190 |
| Q13 | multi | 1.00 | 1.00 | True | 1.00 | 72% | 204 |
| Q14 | multi | 1.00 | 1.00 | True | 1.00 | 85% | 232 |
| Q15 | single | 1.00 | 1.00 | True | 1.00 | 97% | 154 |
| Q16 | multi | 1.00 | 1.00 | True | 1.00 | 88% | 231 |
