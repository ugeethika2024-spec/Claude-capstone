# Root Cause Analysis — inc-c6de03ea

- **Triggered by:** SRE agent event `unit_test_alert` at 2026-12-05 09:35:24
- **Tenant scope:** hosp_alpha
- **SRE mode now:** `normal` (max_hops=2)

## Telemetry snapshot at alert
```json
{
  "mode": "normal",
  "p95_ms": 0.0,
  "samples": 8,
  "error_rate": 0.0,
  "rate_limits_30s": 0,
  "ru_utilization": 0.0,
  "inflight": 0,
  "max_hops": 2,
  "breaker_open": false,
  "mcp_failures_60s": 0
}
```

## Aggregate metrics (mcp-telemetry-store)
```json
{
  "n": 200,
  "p50_ms": 10.61,
  "p95_ms": 224.19449999999998,
  "cache_hit_ratio": 0.96,
  "avg_token_reduction": 0.9907315
}
```

## Correlated findings (ranked)

1. **[HIGH]** Stage 'synthesize' dominates latency (1653 ms of 215 ms mean, 767%)
   - Remediation: LLM synthesis is the bottleneck: route to fallback model, enable prompt caching, reduce context via pruning.
2. **[HIGH]** 2 of 199 traces have faithfulness < 0.95
   - Remediation: Inspect those queries' subgraphs; raise max_hops or top_k_edges for sparse neighborhoods; add missing source triples.

## Automated actions already taken by SRE agent
- none (max_hops unchanged)
- fallback routing off
- circuit breaker closed

## Follow-ups
- Confirm recovery: SRE agent restores max_hops when P95 < 50% of SLO for a full window.
- Re-run `scripts/run_load.py` after remediation and compare P95/error rate.
