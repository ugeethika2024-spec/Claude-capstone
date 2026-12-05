"""RCA Agent: event-driven diagnostic LangGraph subgraph triggered by SRE alerts.
collect (via mcp-telemetry-store + gateway stats) -> correlate -> report (markdown with remediation)."""
from __future__ import annotations
import threading, time, datetime as dt
from typing import TypedDict
import numpy as np
from langgraph.graph import StateGraph, START, END
from ..config import ROOT, HP, KPI

DOCS = ROOT / "docs"


class RCAState(TypedDict, total=False):
    incident: dict
    tenant: str
    metrics: dict
    traces: list
    findings: list
    report: str
    path: str


def build_rca_graph(gateway, sre, cosmos):
    def collect(s: RCAState):
        t = s.get("tenant", "hosp_alpha")
        m = gateway.call("mcp-telemetry-store", "query_metrics", tenant_id=t, limit=200)
        tr = gateway.call("mcp-telemetry-store", "recent_traces", tenant_id=t, limit=200)
        return {"metrics": m, "traces": tr}

    def correlate(s: RCAState):
        tr, f = s["traces"], []
        snap = sre.snapshot()
        live = [x for x in tr if not x.get("blocked")]
        if live:
            stages: dict[str, list] = {}
            for x in live:
                for k, v in x["latency_ms"].items():
                    if k != "total":
                        stages.setdefault(k, []).append(v)
            tot = np.mean([x["latency_ms"]["total"] for x in live])
            dom = sorted(((k, float(np.mean(v))) for k, v in stages.items()), key=lambda kv: -kv[1])[:3]
            if dom:
                k, v = dom[0]
                f.append({"cause": f"Stage '{k}' dominates latency ({v:.0f} ms of {tot:.0f} ms mean, {100*v/max(tot,1):.0f}%)", "severity": "high" if v > 0.5 * tot else "medium",
                          "fix": {"retrieve": "Check graph traversal fan-out: lower max_hops / top_k_edges, verify subgraph cache hit rate.",
                                  "synthesize": "LLM synthesis is the bottleneck: route to fallback model, enable prompt caching, reduce context via pruning.",
                                  "embed_cache": "Query embedding is slow: enlarge embedding LRU, batch embeddings, or move to GPU/ONNX.",
                                  "cache_lookup": "Semantic cache scan is slow: move to Redis vector index / HNSW.",
                                  "verify": "Citation verification is slow: batch claims."}.get(k, "Profile this stage.")})
            lf = [x for x in live if x.get("faithfulness") is not None and x["faithfulness"] < KPI.faithfulness]
            if lf:
                f.append({"cause": f"{len(lf)} of {len(live)} traces have faithfulness < {KPI.faithfulness}", "severity": "high",
                          "fix": "Inspect those queries' subgraphs; raise max_hops or top_k_edges for sparse neighborhoods; add missing source triples."})
            hit = np.mean([x["cache_hit"] for x in live])
            if hit < 0.2 and snap["p95_ms"] > KPI.p95_latency_ms * 0.8:
                f.append({"cause": f"Low semantic-cache hit ratio ({hit:.0%}) while latency is elevated", "severity": "medium",
                          "fix": f"Warm cache with frequent queries; consider lowering cache cosine threshold from {HP.cache_threshold} (accuracy tradeoff) or normalizing queries."})
        if snap["mcp_failures_60s"]:
            fails = gateway.recent_failures()
            f.append({"cause": f"{len(fails)} MCP tool failures/timeouts in last 60s (e.g. {fails[-1][1]}.{fails[-1][2]}: {fails[-1][5]})", "severity": "high",
                      "fix": "Check MCP server health/network; raise timeout only after finding the slow dependency; circuit-break the failing server."})
        if snap["rate_limits_30s"]:
            f.append({"cause": f"{snap['rate_limits_30s']} HTTP 429 rate-limit events in the last 30s", "severity": "high",
                      "fix": "Fallback model routing is active; add retry with jitter, raise provisioned RU/s or LLM quota."})
        if snap["ru_utilization"] > 0.8 or cosmos.throttle_count:
            f.append({"cause": f"Cosmos RU pressure (utilization {snap['ru_utilization']:.0%}, {cosmos.throttle_count} throttled requests)", "severity": "high",
                      "fix": "Raise RU/s or enable autoscale; cache subgraphs; avoid cross-partition queries."})
        if snap["inflight"] >= 0.9 * 64:
            f.append({"cause": f"Concurrency saturation ({snap['inflight']} in flight)", "severity": "high", "fix": "Scale out replicas / raise worker count; load-shedding is protecting P95."})
        if not f:
            f.append({"cause": "No dominant anomaly found in recent telemetry (possible transient spike).", "severity": "low", "fix": "Continue monitoring."})
        return {"findings": f}

    def report(s: RCAState):
        inc, snap = s["incident"], sre.snapshot()
        ts = dt.datetime.fromtimestamp(inc["ts"]).strftime("%Y-%m-%d %H:%M:%S")
        L = [f"# Root Cause Analysis — {inc['id']}", "",
             f"- **Triggered by:** SRE agent event `{inc['kind']}` at {ts}",
             f"- **Tenant scope:** {s.get('tenant')}", f"- **SRE mode now:** `{snap['mode']}` (max_hops={snap['max_hops']})", "",
             "## Telemetry snapshot at alert", "```json", __import__("json").dumps(inc["data"], indent=2, default=str), "```", "",
             "## Aggregate metrics (mcp-telemetry-store)", "```json", __import__("json").dumps(s["metrics"], indent=2, default=str), "```", "",
             "## Correlated findings (ranked)", ""]
        order = {"high": 0, "medium": 1, "low": 2}
        for i, x in enumerate(sorted(s["findings"], key=lambda x: order[x["severity"]]), 1):
            L += [f"{i}. **[{x['severity'].upper()}]** {x['cause']}", f"   - Remediation: {x['fix']}"]
        L += ["", "## Automated actions already taken by SRE agent",
              f"- max_hops throttled to **{snap['max_hops']}**" if snap["max_hops"] == 1 else "- none (max_hops unchanged)",
              "- fallback model routing enabled" if snap["mode"] != "normal" else "- fallback routing off",
              "- circuit breaker OPEN (cache-only / 1-hop service)" if snap["breaker_open"] else "- circuit breaker closed", "",
              "## Follow-ups", "- Confirm recovery: SRE agent restores max_hops when P95 < 50% of SLO for a full window.",
              "- Re-run `scripts/run_load.py` after remediation and compare P95/error rate."]
        md = "\n".join(L) + "\n"
        (DOCS / "rca").mkdir(parents=True, exist_ok=True)
        p = DOCS / "rca" / f"{inc['id']}.md"
        p.write_text(md)
        (DOCS / "RCA_report.md").write_text(md)
        try:
            cosmos.upsert("incidents", s.get("tenant", "hosp_alpha"), {"id": f"rca-{inc['id']}", "kind": "rca_report", "path": str(p), "findings": s["findings"], "ts": time.time()})
        except Exception:
            pass
        return {"report": md, "path": str(p)}

    g = StateGraph(RCAState)
    g.add_node("collect", collect); g.add_node("correlate", correlate); g.add_node("report", report)
    g.add_edge(START, "collect"); g.add_edge("collect", "correlate"); g.add_edge("correlate", "report"); g.add_edge("report", END)
    return g.compile()


class RCATrigger:
    """Debounced background trigger wired to SREAgent.on_alert."""
    def __init__(self, gateway, sre, cosmos, min_interval=20.0):
        self.graph = build_rca_graph(gateway, sre, cosmos)
        self.last = 0.0
        self.min_interval = min_interval
        self.reports: list[str] = []
        self._lock = threading.Lock()

    def fire(self, incident: dict, tenant="hosp_alpha", block=False):
        with self._lock:
            if time.time() - self.last < self.min_interval:
                return None
            self.last = time.time()
        def run():
            out = self.graph.invoke({"incident": incident, "tenant": tenant})
            self.reports.append(out["path"])
            return out
        if block:
            return run()
        threading.Thread(target=run, daemon=True, name="rca").start()
