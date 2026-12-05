"""FastAPI service + static UI (3D KG explorer, LangGraph DAG visualizer, Observability/SRE/RCA dashboard)."""
from __future__ import annotations
import time
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from ..config import HP, KPI, TENANTS, DEFAULT_TENANT, ROOT
from .. import config

STATIC = Path(__file__).parent / "static"
MERMAID = """flowchart TD
  START([START]) --> sre_gate[SRE Agent: health + circuit breaker]
  sre_gate --> red_team_guard{Red Team guard}
  red_team_guard -- blocked --> respond_blocked[Refusal]
  red_team_guard -- clean --> cache_lookup{Semantic cache >= 0.94}
  cache_lookup -- hit --> finalize[PHI scrub + citations]
  cache_lookup -- miss --> retrieve[Retrieve: MCP terminology + MCP cosmos-graph]
  retrieve --> synthesize[CO-STAR synthesis T=0.0]
  synthesize --> verify{citation_verifier faithfulness >= 0.95}
  verify -- low --> widen_hops[widen max_hops]
  widen_hops --> retrieve
  verify -- ok --> finalize
  finalize --> observe[Observability Agent async trace]
  respond_blocked --> observe
  observe -. SRE alert .-> rca[[RCA Agent subgraph -> markdown]]
  observe --> END([END])"""


class QueryIn(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    tenant_id: str = DEFAULT_TENANT


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        from ..graph.workflow import get_app
        from ..index.embeddings import embed_query
        a = get_app()
        for t in TENANTS:                       # warm: graph load, embedding model, MCP imports
            a.rt.graph(t)
        embed_query("warmup")
        try:
            a.query("Does Zocor need prior authorization?", DEFAULT_TENANT)
        except Exception:
            pass
        a.rt.cache.clear(); a.obs.recent.clear(); a.sre.samples.clear()
        yield

    app = FastAPI(title="Healthcare Graph RAG", version="1.0", lifespan=lifespan)

    def A():
        from ..graph.workflow import get_app
        return get_app()

    @app.get("/health")
    def health():
        a = A()
        return {"status": "ok", "sre": a.sre.snapshot(), "tenants": {t: a.rt.graph(t).stats() for t in TENANTS}}

    @app.post("/query")
    def query(body: QueryIn):
        if body.tenant_id not in TENANTS:
            raise HTTPException(404, "unknown tenant")
        try:
            return A().query(body.query, body.tenant_id)
        except Exception as e:
            raise HTTPException(500, f"{type(e).__name__}: {e}")

    @app.get("/kpis")
    def kpis(tenant_id: str | None = None):
        a = A()
        out = {"hyperparameters": HP.as_dict(), "targets": KPI.__dict__, "live": a.obs.kpis(tenant_id),
               "cache": {"hits": a.rt.cache.hits, "misses": a.rt.cache.misses, "hit_ratio": round(a.rt.cache.hit_ratio, 3),
                         "subgraph_hits": a.rt.cache.sub_hits, "subgraph_misses": a.rt.cache.sub_misses}}
        for name in ("asr_report", "eval_report"):
            p = ROOT / "tests" / ("red_team" if name == "asr_report" else "eval") / f"{name}.json"
            if p.exists():
                import json
                out[name] = json.loads(p.read_text())
        return out

    @app.get("/sre")
    def sre():
        a = A()
        return {"snapshot": a.sre.snapshot(), "events": a.sre.events[-30:], "cosmos": {"throttles": a.rt.cosmos.throttle_count, "total_ru": round(a.rt.cosmos.total_ru, 1)},
                "mcp_recent_failures": len(a.gateway.recent_failures())}

    @app.get("/traces")
    def traces(n: int = 25):
        return list(A().obs.recent)[-n:][::-1]

    @app.get("/rca/latest", response_class=PlainTextResponse)
    def rca_latest():
        p = ROOT / "docs" / "RCA_report.md"
        return p.read_text() if p.exists() else "No RCA report yet. Trigger one via POST /admin/rca or load/chaos."

    @app.post("/admin/rca")
    def rca_now():
        a = A()
        inc = a.sre._event("manual_rca_request", a.sre.snapshot())
        a.rca.last = 0
        out = a.rca.fire(inc, block=True)
        return {"report": out["path"] if out else None}

    class Chaos(BaseModel):
        mcp_delay_ms: int = 0
        cosmos_throttle: bool = False
        llm_429: bool = False

    @app.post("/admin/chaos")
    def chaos(c: Chaos):
        a = A()
        a.gateway.chaos_delay_s = c.mcp_delay_ms / 1000
        a.rt.cosmos.force_throttle = c.cosmos_throttle
        a.sre.llm_429_chaos = c.llm_429
        return c

    @app.post("/admin/reset")
    def reset():
        a = A()
        a.rt.cache.clear(); a.obs.recent.clear(); a.sre.samples.clear(); a.sre.rate_limits.clear(); a.sre.mode = "normal"; a.sre.breaker_until = 0
        a.gateway.calls.clear(); a.gateway.chaos_delay_s = 0; a.rt.cosmos.force_throttle = False; a.sre.llm_429_chaos = False
        config.set_max_hops(2)
        return {"ok": True}

    @app.get("/graph")
    def graph(tenant_id: str = DEFAULT_TENANT):
        g = A().rt.graph(tenant_id)
        return {"nodes": [{"id": k, "name": v["name"], "type": v["type"]} for k, v in g.entities.items()],
                "links": [{"source": e["head"], "target": e["tail"], "relation": e["relation"], "weight": e["weight"], "id": e["id"]} for e in g.edges.values()]}

    @app.get("/dag", response_class=PlainTextResponse)
    def dag():
        return MERMAID

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
