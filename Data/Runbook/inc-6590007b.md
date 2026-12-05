# Root Cause Analysis — inc-6590007b

- **Triggered by:** SRE agent event `manual_rca_request` at 2026-12-05 09:19:03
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
  "p50_ms": 10.55,
  "p95_ms": 185.76199999999983,
  "cache_hit_ratio": 1.0,
  "avg_token_reduction": 1.0
}
```

## Correlated findings (ranked)

1. **[HIGH]** Stage 'cache_lookup' dominates latency (38 ms of 50 ms mean, 75%)
   - Remediation: Semantic cache scan is slow: move to Redis vector index / HNSW.

## Automated actions already taken by SRE agent
- none (max_hops unchanged)
- fallback routing off
- circuit breaker closed

## Follow-ups
- Confirm recovery: SRE agent restores max_hops when P95 < 50% of SLO for a full window.
- Re-run `scripts/run_load.py` after remediation and compare P95/error rate.
