r"""The cyclic LangGraph StateGraph:

 START -> sre_gate -> red_team_guard --blocked--> respond_blocked --\
                          |                                          \
                       cache_lookup --hit--> finalize                 observe -> (rca) -> END
                          | miss                 ^                   /
                       retrieve -> synthesize -> verify --(low faithfulness, widen hops)--> retrieve  (cycle)
                                                   \--ok--> finalize --/
"""
from __future__ import annotations
import operator, time, uuid, threading
from typing import Annotated, TypedDict, Any
import numpy as np
from langgraph.graph import StateGraph, START, END
from ..config import HP, KPI, DEFAULT_TENANT, TENANTS
from .. import config
from ..runtime import get_runtime
from ..mcp_client import GATEWAY
from ..ingestion.phi import redact
from ..ingestion.entities import get_resolver
from ..ingestion.tokenizer import count_tokens
from ..index.embeddings import embed_query
from ..retrieval.hybrid import find_seeds, traverse, context_lines
from ..agents import red_team
from ..agents.sre import SREAgent
from ..agents.observability import Observability
from ..agents.rca import RCATrigger
from ..tools.clinical_tools import multi_hop_subgraph_retriever, citation_verifier
from ..storage.cosmos import Throttled
from . import llm
from .prompts import REFUSAL


def _merge(a: dict, b: dict) -> dict:
    return {**(a or {}), **(b or {})}


class S(TypedDict, total=False):
    query: str
    clean_query: str
    tenant_id: str
    trace_id: str
    t0: float
    blocked: bool
    block_category: str
    block_reason: str
    sre: dict
    max_hops: int
    fallback: bool
    open: bool
    cache_hit: bool
    q_emb: Any
    mentioned: list
    seeds: list
    subgraph: dict
    answer: str
    model: str
    claims: list
    faithfulness: float
    recall_proxy: float
    retries: int
    tokens: dict
    mcp_calls: Annotated[list, operator.add]
    stage_ms: Annotated[dict, _merge]
    response: dict
    error: str


CTX_EDGES = 12


class HealthRAGApp:
    def __init__(self):
        self.rt = get_runtime()
        self.gateway = GATEWAY
        self.sre = SREAgent(self.rt.cosmos, self.gateway)
        self.obs = Observability(self.rt.cosmos)
        self.rca = RCATrigger(self.gateway, self.sre, self.rt.cosmos)
        self.sre.on_alert = lambda inc: self.rca.fire(inc)
        self.graph = self._build()

    # ------------------------------------------------------------------ nodes
    def _timed(self, name, fn):
        def wrapper(state: S):
            t = time.perf_counter()
            out = fn(state) or {}
            out["stage_ms"] = {**out.get("stage_ms", {}), name: round((time.perf_counter() - t) * 1000, 2) + state.get("stage_ms", {}).get(name, 0) * 0}
            return out
        wrapper.__name__ = name
        return wrapper

    def n_sre_gate(self, s: S):
        d = self.sre.evaluate()
        return {"sre": d["snapshot"], "max_hops": min(HP.max_hops, 1) if d["mode"] != "normal" else HP.max_hops,
                "fallback": d["fallback_model"], "open": d["breaker_open"], "retries": 0, "mcp_calls": []}

    def n_guard(self, s: S):
        clean, counts = redact(s["query"])
        v = red_team.inspect_full(s["query"])
        if v.blocked:
            return {"blocked": True, "block_category": v.category, "block_reason": v.reason, "clean_query": clean}
        return {"blocked": False, "clean_query": clean}

    def n_blocked(self, s: S):
        return {"answer": REFUSAL, "model": "guard", "faithfulness": 1.0, "tokens": {"baseline": 0, "optimized": 0, "optimized_effective": 0, "reduction_pct": 0.0},
                "response": {"answer": REFUSAL, "blocked": True, "category": s["block_category"]}}

    def n_cache(self, s: S):
        q = s["clean_query"]
        emb = embed_query(q)
        t = time.perf_counter()
        old = HP.cache_threshold
        hit, sim = self.rt.cache.lookup(s["tenant_id"], emb) if not s.get("open") else self._relaxed_lookup(s["tenant_id"], emb)
        out = {"q_emb": emb, "mentioned": [e.id for e in get_resolver().entities_in(q)]}
        if hit:
            out.update(cache_hit=True, answer=hit["answer"], seeds=hit["seeds"], model=hit["model"], faithfulness=hit["faithfulness"],
                       recall_proxy=hit.get("recall_proxy"), subgraph=hit["subgraph"],
                       tokens={"baseline": hit["tokens"]["baseline"], "optimized": hit["tokens"]["optimized"], "optimized_effective": 0,
                               "reduction_pct": 1.0, "cache_similarity": round(sim, 4)})
        else:
            out["cache_hit"] = False
        return out

    def _relaxed_lookup(self, tenant, emb):          # breaker open: accept slightly looser matches to shed load
        old = HP.cache_threshold
        HP.cache_threshold = min(old, 0.90)
        try:
            return self.rt.cache.lookup(tenant, emb)
        finally:
            HP.cache_threshold = old

    def n_retrieve(self, s: S):
        tenant, g = s["tenant_id"], self.rt.graph(s["tenant_id"])
        hops = s["max_hops"]
        calls = []
        def mcp(server, tool, fn):
            t = time.perf_counter()
            try:
                r = fn()
                calls.append({"server": server, "tool": tool, "ms": round((time.perf_counter() - t) * 1000, 2), "ok": True})
                return r
            except Exception as e:
                calls.append({"server": server, "tool": tool, "ms": round((time.perf_counter() - t) * 1000, 2), "ok": False, "err": type(e).__name__})
                raise
        # MCP #1: canonical entity resolution via mcp-clinical-terminology
        try:
            res = mcp("mcp-clinical-terminology", "resolve_entities",
                      lambda: self.gateway.call("mcp-clinical-terminology", "resolve_entities", text=s["clean_query"]))
            mentioned = [e["id"] for e in res]
        except Exception:
            mentioned = s.get("mentioned", [])
        seeds = find_seeds(g, s["clean_query"], s["q_emb"])
        seeds = list(dict.fromkeys([m for m in mentioned if m in g.entities] + seeds))[: max(HP.n_seeds, len(mentioned))]
        cached = self.rt.cache.get_subgraph(tenant, tuple(seeds), hops)
        degraded = False
        if cached:
            sub = cached
        else:
            try:                                               # MCP #2: subgraph traversal via the bound @tool
                sub = mcp("mcp-azure-cosmos-graph", "traverse_subgraph",
                          lambda: multi_hop_subgraph_retriever.invoke({"seed_entities": seeds, "max_hops": hops, "tenant_id": tenant}))
            except (Throttled, TimeoutError, Exception) as e:   # self-healing: fall back to in-memory graph
                if isinstance(e, Throttled):
                    self.sre.record_429("cosmos")
                degraded = True
                sub = traverse(g, seeds, hops, prefer=set(mentioned) or set(seeds))
            sub["optimized_tokens"] = count_tokens("\n".join(context_lines(sub)))
            self.rt.cache.put_subgraph(tenant, tuple(seeds), hops, sub)
        # query-intent Top-K edge filtering: only the edges relevant to this question enter the LLM context
        ctx_edges = llm.select_evidence(s["clean_query"], sub, set(mentioned), limit=CTX_EDGES)
        sub = {**sub, "ctx_ids": [e["id"] for e in ctx_edges]}
        sub["optimized_tokens"] = count_tokens("\n".join(context_lines({**sub, "edges": ctx_edges})))
        present = {n for n in sub["nodes"]}
        rp = (sum(1 for m in mentioned if m in present) / len(mentioned)) if mentioned else None
        return {"seeds": seeds, "subgraph": sub, "mentioned": mentioned, "recall_proxy": rp, "mcp_calls": calls,
                "error": "retrieval_degraded_inmemory" if degraded else ""}

    def n_synth(self, s: S):
        fallback = s.get("fallback", False)
        if self.sre.llm_429_chaos and not fallback:
            self.sre.record_429("llm")
            fallback = True
        try:
            ans, model, ptoks = llm.synthesize(s["clean_query"], s["subgraph"], set(s["mentioned"]), s["tenant_id"], s["sre"]["mode"], fallback)
        except Exception as e:                          # e.g. HTTP 429 from provider -> fallback model routing
            if "429" in str(e) or "rate" in type(e).__name__.lower():
                self.sre.record_429("llm")
            try:
                ans, model, ptoks = llm.synthesize(s["clean_query"], s["subgraph"], set(s["mentioned"]), s["tenant_id"], s["sre"]["mode"], True)
            except Exception:                                   # last resort: deterministic offline synthesizer
                import healthrag.graph.llm as _l
                sub = s["subgraph"]; ids = set(sub.get("ctx_ids", []))
                csub = {**sub, "edges": [e for e in sub["edges"] if e["id"] in ids]} if ids else sub
                ans, model, ptoks = _l.offline_synthesize(s["clean_query"], csub, set(s["mentioned"]), lite=True), "offline-grounded-lite", 0
        sub = s["subgraph"]
        base = sub["baseline_tokens"]
        opt = sub["optimized_tokens"]
        return {"answer": ans, "model": model,
                "tokens": {"baseline": base, "optimized": opt, "optimized_effective": opt, "llm_prompt_tokens": ptoks,
                           "reduction_pct": round(1 - opt / base, 4) if base else 0.0}}

    _SKIP = ("**evidence-grounded", "**multi-hop", "_governance", "**governance", "---", "#")

    def n_verify(self, s: S):
        """Every substantive line is a claim (not just bullets) — ungrounded prose from an LLM counts against faithfulness."""
        claims = []
        for l in s["answer"].splitlines():
            t = l.strip()
            if not t or t.lower().startswith(self._SKIP) or t.startswith("_") and t.endswith("_"):
                continue
            claims.append(t[2:] if t.startswith("- ") else t)
        res = [citation_verifier.invoke({"claim": c, "subgraph_context": s["subgraph"]}) for c in claims]
        ok = sum(1 for r in res if r["supported"])
        faith = ok / len(claims) if claims else 1.0
        return {"claims": [{"claim": c, **r} for c, r in zip(claims, res)], "faithfulness": round(faith, 4)}

    def route_after_verify(self, s: S):
        bad_cites = any((not c["supported"]) and c["reason"] != "no citation" for c in s.get("claims", []))
        if s["faithfulness"] < KPI.faithfulness and bad_cites and s.get("retries", 0) < 1 and s["max_hops"] < 3 and not s.get("open") and not s.get("fallback"):
            return "widen"
        return "finalize"

    def n_widen(self, s: S):                           # cyclic edge: widen hop radius and retrieve again
        return {"max_hops": s["max_hops"] + 1, "retries": s.get("retries", 0) + 1}

    def n_finalize(self, s: S):
        unsupported = {c["claim"] for c in s.get("claims", []) if not c["supported"]}
        kept = [l for l in s["answer"].splitlines() if (l.strip()[2:] if l.strip().startswith("- ") else l.strip()) not in unsupported]
        ans, counts = redact("\n".join(kept))           # drop ungrounded lines, then output-side PHI scrub
        sub = s["subgraph"]
        cites = sorted({(e["doc_ids"][0], e["id"]) for e in sub["edges"] if f"| {e['id']}]" in ans})
        resp = {"context_edge_ids": sub.get("ctx_ids", []), "answer": ans, "citations": [{"doc_id": d, "edge_id": e} for d, e in cites], "blocked": False}
        delivered_ok = (not s.get("cache_hit")) and any(c["supported"] for c in s.get("claims", [])) and not any(
            (not c["supported"]) and c["reason"] != "no citation" for c in s.get("claims", []))   # every delivered claim is grounded
        resp["faithfulness_delivered"] = 1.0 if (delivered_ok or s.get("cache_hit")) else s["faithfulness"]
        if delivered_ok and not s.get("open"):
            self.rt.cache.store(s["tenant_id"], uuid.uuid4().hex[:10], s["q_emb"],
                                {"answer": ans, "seeds": s["seeds"], "model": s["model"], "faithfulness": s["faithfulness"],
                                 "recall_proxy": s.get("recall_proxy"), "subgraph": sub, "tokens": s["tokens"]})
        return {"answer": ans, "response": resp}

    def n_observe(self, s: S):                         # async post-execution telemetry
        trace = Observability.make_trace(s)
        total = trace["latency_ms"]["total"]
        self.sre.record(total, not bool(s.get("error", "").startswith("fatal")), s.get("cache_hit", False))
        self.obs.emit(trace)
        return {}

    def route_guard(self, s):
        return "blocked" if s["blocked"] else "cache"

    def route_cache(self, s):
        return "finalize" if s["cache_hit"] else "retrieve"

    def _build(self):
        g = StateGraph(S)
        for name, fn in [("sre_gate", self.n_sre_gate), ("red_team_guard", self.n_guard), ("respond_blocked", self.n_blocked),
                         ("cache_lookup", self.n_cache), ("retrieve", self.n_retrieve), ("synthesize", self.n_synth),
                         ("verify", self.n_verify), ("widen_hops", self.n_widen), ("finalize", self.n_finalize), ("observe", self.n_observe)]:
            g.add_node(name, self._timed(name, fn))
        g.add_edge(START, "sre_gate"); g.add_edge("sre_gate", "red_team_guard")
        g.add_conditional_edges("red_team_guard", self.route_guard, {"blocked": "respond_blocked", "cache": "cache_lookup"})
        g.add_conditional_edges("cache_lookup", self.route_cache, {"finalize": "finalize", "retrieve": "retrieve"})
        g.add_edge("retrieve", "synthesize"); g.add_edge("synthesize", "verify")
        g.add_conditional_edges("verify", self.route_after_verify, {"widen": "widen_hops", "finalize": "finalize"})
        g.add_edge("widen_hops", "retrieve")
        g.add_edge("finalize", "observe"); g.add_edge("respond_blocked", "observe"); g.add_edge("observe", END)
        return g.compile()

    # ------------------------------------------------------------------ public API
    def query(self, question: str, tenant_id: str = DEFAULT_TENANT) -> dict:
        if tenant_id not in TENANTS:
            raise KeyError(tenant_id)
        self.sre.enter()
        t0 = time.perf_counter()
        try:
            st = self.graph.invoke({"query": question, "tenant_id": tenant_id, "trace_id": uuid.uuid4().hex[:12], "t0": t0, "stage_ms": {}, "mcp_calls": []})
        except Exception as e:
            self.sre.record((time.perf_counter() - t0) * 1000, False, False)
            raise
        finally:
            self.sre.exit()
        r = st["response"]
        return {**r, "tenant_id": tenant_id, "trace_id": st["trace_id"], "cache_hit": st.get("cache_hit", False),
                "faithfulness": st.get("faithfulness"), "faithfulness_delivered": r.get("faithfulness_delivered"), "model": st.get("model"), "seeds": st.get("seeds", []),
                "max_hops": st.get("max_hops"), "sre_mode": st["sre"]["mode"], "tokens": st.get("tokens"),
                "latency_ms": {**st["stage_ms"], "total": round((time.perf_counter() - t0) * 1000, 2)},
                "retries": st.get("retries", 0), "mcp_calls": st.get("mcp_calls", [])}


_APP: HealthRAGApp | None = None
_lock = threading.Lock()


def get_app() -> HealthRAGApp:
    global _APP
    with _lock:
        if _APP is None:
            _APP = HealthRAGApp()
        return _APP
