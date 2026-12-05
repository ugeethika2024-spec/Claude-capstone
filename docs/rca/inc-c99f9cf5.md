# Root Cause Analysis — inc-c99f9cf5

- **Triggered by:** SRE agent event `manual_rca_request` at 2026-12-05 09:41:47
- **Tenant scope:** hosp_alpha
- **SRE mode now:** `normal` (max_hops=2)

## Telemetry snapshot at alert
```json
{
  "mode": "normal",
  "p95_ms": 0.0,
  "samples": 0,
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
  "p50_ms": 11.52,
  "p95_ms": 358.05199999999905,
  "cache_hit_ratio": 0.91,
  "avg_token_reduction": 0.973959
}
```

## Correlated findings (ranked)

1. **[HIGH]** Stage 'synthesize' dominates latency (1783 ms of 403 ms mean, 443%)
   - Remediation: LLM synthesis is the bottleneck: route to fallback model, enable prompt caching, reduce context via pruning.
2. **[HIGH]** 6 of 197 traces have faithfulness < 0.95
   - Remediation: Inspect those queries' subgraphs; raise max_hops or top_k_edges for sparse neighborhoods; add missing source triples.

## Automated actions already taken by SRE agent
- none (max_hops unchanged)
- fallback routing off
- circuit breaker closed

## Follow-ups
- Confirm recovery: SRE agent restores max_hops when P95 < 50% of SLO for a full window.
- Re-run `scripts/run_load.py` after remediation and compare P95/error rate.
