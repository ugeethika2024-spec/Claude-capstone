"""mcp-telemetry-store: incident & metric querying over the telemetry container."""
from __future__ import annotations
from mcp.server.fastmcp import FastMCP
from ..runtime import get_runtime

SERVER = "mcp-telemetry-store"
mcp = FastMCP(SERVER)


@mcp.tool()
def recent_traces(tenant_id: str, limit: int = 50) -> list[dict]:
    """Most recent per-query telemetry traces for a tenant."""
    return get_runtime().cosmos.query("telemetry", tenant_id, limit=limit, newest_first=True)


@mcp.tool()
def list_incidents(tenant_id: str, limit: int = 20) -> list[dict]:
    """SRE incidents (alerts, circuit-breaker trips) for a tenant."""
    return get_runtime().cosmos.query("incidents", tenant_id, limit=limit, newest_first=True)


@mcp.tool()
def query_metrics(tenant_id: str, limit: int = 200) -> dict:
    """Aggregate latency / token / cache metrics over recent traces."""
    import numpy as np
    tr = get_runtime().cosmos.query("telemetry", tenant_id, limit=limit, newest_first=True)
    if not tr:
        return {"n": 0}
    lat = [t["latency_ms"]["total"] for t in tr]
    return {"n": len(tr), "p50_ms": float(np.percentile(lat, 50)), "p95_ms": float(np.percentile(lat, 95)),
            "cache_hit_ratio": sum(t["cache_hit"] for t in tr) / len(tr),
            "avg_token_reduction": float(np.mean([t["tokens"]["reduction_pct"] for t in tr]))}


TOOLS = {"recent_traces": recent_traces, "list_incidents": list_incidents, "query_metrics": query_metrics}

if __name__ == "__main__":
    mcp.run()
