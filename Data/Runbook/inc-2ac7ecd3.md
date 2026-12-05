# Root Cause Analysis — inc-2ac7ecd3

- **Triggered by:** SRE agent event `mode_normal_to_degraded` at 2026-12-05 09:03:42
- **Tenant scope:** hosp_alpha
- **SRE mode now:** `degraded` (max_hops=1)

## Telemetry snapshot at alert
```json
{
  "mode": "degraded",
  "p95_ms": 2002.3,
  "samples": 27,
  "error_rate": 0.0,
  "rate_limits_30s": 0,
  "ru_utilization": 0.0,
  "inflight": 10,
  "max_hops": 2,
  "breaker_open": false,
  "mcp_failures_60s": 0
}
```

## Aggregate metrics (mcp-telemetry-store)
```json
{
  "n": 118,
  "p50_ms": 7.6,
  "p95_ms": 4332.063499999958,
  "cache_hit_ratio": 0.3135593220338983,
  "avg_token_reduction": 0.5665033898305085
}
```

## Correlated findings (ranked)

1. **[MEDIUM]** Stage 'red_team_guard' dominates latency (406 ms of 840 ms mean, 48%)
   - Remediation: Profile this stage.

## Automated actions already taken by SRE agent
- max_hops throttled to **1**
- fallback model routing enabled
- circuit breaker closed

## Follow-ups
- Confirm recovery: SRE agent restores max_hops when P95 < 50% of SLO for a full window.
- Re-run `scripts/run_load.py` after remediation and compare P95/error rate.
