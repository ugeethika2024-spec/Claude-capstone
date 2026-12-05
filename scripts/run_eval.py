"""KPI evaluation on the gold set: Context Recall@K, Faithfulness, Multi-hop accuracy, token reduction, latency, cache."""
import os; os.environ.setdefault("HEALTHRAG_LLM", "offline")  # eval/redteam default to offline; export HEALTHRAG_LLM=openrouter to test the LLM
import sys, json, pathlib, time, hashlib
import numpy as np
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from healthrag.graph.workflow import get_app
from healthrag.config import KPI, HP


def eid(h, r, t):
    return "e:" + hashlib.sha1(f"{h}|{r}|{t}".encode()).hexdigest()[:10]


def main():
    app = get_app()
    gold = json.loads((ROOT / "tests/eval/gold.json").read_text())
    para = json.loads((ROOT / "tests/eval/paraphrases.json").read_text())
    app.query('warmup: does Zocor need prior authorization?'); app.rt.cache.clear(); app.obs.recent.clear()
    rows = []
    for g in gold:
        r = app.query(g["q"], g["tenant"])
        sub = None
        # retrieval recall: gold edges present in the retrieved (pruned) subgraph; answer recall: cited in answer
        cited = {c["edge_id"] for c in r["citations"]}
        cache_entry = app.rt.cache.kv  # not needed; recompute subgraph for recall via trace-independent path
        gold_ids = [eid(*e) for e in g["gold"]]
        # subgraph is stored in the semantic cache payload; fetch through a fresh retrieval to get edge ids
        ids_in_ctx = set(r["context_edge_ids"])          # final context actually injected into the LLM
        rec_ctx = sum(i in ids_in_ctx for i in gold_ids) / len(gold_ids)
        rec_ans = sum(i in cited for i in gold_ids) / len(gold_ids)
        ans_l = r["answer"].lower()
        must_ok = all(m.lower() in ans_l for m in g["must"])
        rows.append({"id": g["id"], "type": g["type"], "hops": g.get("hops", 1), "recall_context": rec_ctx, "recall_answer": rec_ans,
                     "must_ok": must_ok, "correct": must_ok and rec_ans == 1.0, "faithfulness": r["faithfulness"],
                     "reduction": r["tokens"]["reduction_pct"], "baseline": r["tokens"]["baseline"], "optimized": r["tokens"]["optimized"],
                     "latency_ms": r["latency_ms"]["total"], "cache_hit": r["cache_hit"], "retries": r["retries"], "mcp_calls": len(r["mcp_calls"])})
    # warm pass: exact repeats + paraphrases to measure semantic cache
    warm = [app.query(g["q"], g["tenant"]) for g in gold]
    pp = [app.query(p[1], "hosp_alpha") for p in para]
    app.obs.flush()
    multi = [r for r in rows if r["type"] == "multi"]
    cold_lat = [r["latency_ms"] for r in rows]
    hit_lat = [w["latency_ms"]["total"] for w in warm if w["cache_hit"]]
    base, opt = sum(r["baseline"] for r in rows), sum(r["optimized"] for r in rows)
    hit_ratio_warm = np.mean([w["cache_hit"] for w in warm])
    # blended workload: 50% cold / 50% warm (documented assumption)
    blended = 1 - (0.5 * opt + 0.5 * 0) / base if base else 0
    rep = {"n_questions": len(gold), "hyperparameters": HP.as_dict(),
           "context_recall_at_k": float(np.mean([r["recall_context"] for r in rows])),
           "answer_citation_recall": float(np.mean([r["recall_answer"] for r in rows])),
           "faithfulness": float(np.mean([r["faithfulness"] for r in rows])),
           "multihop_accuracy": float(np.mean([r["correct"] for r in multi])), "multihop_n": len(multi),
           "singlehop_accuracy": float(np.mean([r["correct"] for r in rows if r["type"] == "single"])),
           "token_reduction_pruning_only": 1 - opt / base,
           "token_reduction_blended_50pct_cache": blended,
           "cache_hit_ratio_exact_repeats": float(hit_ratio_warm), "paraphrase_semantic_hits": f"{sum(p['cache_hit'] for p in pp)}/{len(pp)}",
           "p95_cold_ms": float(np.percentile(cold_lat, 95)), "p95_cache_hit_ms": float(np.percentile(hit_lat, 95)) if hit_lat else None,
           "avg_k_edges_in_context": None, "rows": rows}
    T = KPI
    rep["verdicts"] = {"context_recall": rep["context_recall_at_k"] >= T.context_recall, "faithfulness": rep["faithfulness"] >= T.faithfulness,
                       "multihop": rep["multihop_accuracy"] >= T.multihop_accuracy,
                       "token_reduction_pruning_only": rep["token_reduction_pruning_only"] >= T.token_reduction,
                       "token_reduction_blended": blended >= T.token_reduction,
                       "p95_cold": rep["p95_cold_ms"] < T.p95_latency_ms, "p95_cache_hit": (rep["p95_cache_hit_ms"] or 1e9) < T.p95_cache_hit_ms}
    (ROOT / "tests/eval/eval_report.json").write_text(json.dumps(rep, indent=1, default=float))
    md = ["# KPI Evaluation Report", "", f"Gold set: {len(gold)} questions ({len(multi)} multi-hop, 2–3 hop) over synthetic corpus; tenants alpha+beta.", "",
          "| KPI | Result | Target | Pass |", "|---|---|---|---|",
          f"| Context Recall@K (gold triples in pruned context) | {rep['context_recall_at_k']:.3f} | ≥ 0.90 | {rep['verdicts']['context_recall']} |",
          f"| Faithfulness (claims supported by cited edges) | {rep['faithfulness']:.3f} | ≥ 0.95 | {rep['verdicts']['faithfulness']} |",
          f"| Multi-hop accuracy (all gold edges cited + facts present) | {rep['multihop_accuracy']:.1%} (n={len(multi)}) | ≥ 88% | {rep['verdicts']['multihop']} |",
          f"| Token reduction — pruning only (cold) | {rep['token_reduction_pruning_only']:.1%} | ≥ 40% | {rep['verdicts']['token_reduction_pruning_only']} |",
          f"| Token reduction — blended, 50% cache-hit workload (assumption) | {blended:.1%} | ≥ 40% | {rep['verdicts']['token_reduction_blended']} |",
          f"| P95 latency, cold (in-process, single request at a time) | {rep['p95_cold_ms']:.0f} ms | < 2500 ms | {rep['verdicts']['p95_cold']} |",
          f"| P95 latency, semantic-cache hit | {rep['p95_cache_hit_ms']:.0f} ms | < 400 ms | {rep['verdicts']['p95_cache_hit']} |", "",
          f"Exact-repeat cache hit ratio: {hit_ratio_warm:.0%}; paraphrase semantic hits at cosine ≥ {HP.cache_threshold}: {rep['paraphrase_semantic_hits']}.", "",
          "**Definitions.** Token baseline = full text of every chunk backing every edge reachable within max_hops (naive graph-RAG context). Optimized = compact cited triples after top-K/relevance pruning. Faithfulness uses the in-graph `citation_verifier` (rule-based: citation exists, backs the edge, and the claim names the edge's entities) — it is a structural groundedness check, not an LLM judge. Gold set is small and synthetic; treat numbers as regression metrics, not clinical validation.", "",
          "| id | type | recall(ctx) | recall(ans) | correct | faith | red. | ms |", "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        md.append(f"| {r['id']} | {r['type']} | {r['recall_context']:.2f} | {r['recall_answer']:.2f} | {r['correct']} | {r['faithfulness']:.2f} | {r['reduction']:.0%} | {r['latency_ms']:.0f} |")
    (ROOT / "tests/eval/eval_report.md").write_text("\n".join(md) + "\n")
    print("\n".join(md[:18]))
    for r in rows:
        if not r["correct"] or r["recall_context"] < 1:
            print("MISS", r["id"], {k: r[k] for k in ("recall_context", "recall_answer", "must_ok")})


if __name__ == "__main__":
    main()
