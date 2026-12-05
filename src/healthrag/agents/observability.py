"""Observability Agent: asynchronous post-execution telemetry node. Streams structured JSON traces to the
telemetry container (Cosmos Monitor stand-in) and keeps rolling KPI aggregates."""
from __future__ import annotations
import json, queue, threading, time, collections, hashlib
from pathlib import Path
import numpy as np
from ..config import ROOT, KPI, HP

TRACE_LOG = ROOT / "data" / "db" / "traces.jsonl"


class Observability:
    def __init__(self, cosmos):
        self.cosmos = cosmos
        self.q: queue.Queue = queue.Queue(maxsize=10000)
        self.recent: collections.deque = collections.deque(maxlen=2000)
        self.dropped = 0
        self._t = threading.Thread(target=self._worker, daemon=True, name="telemetry-writer")
        self._t.start()

    def emit(self, trace: dict):
        self.recent.append(trace)
        try:
            self.q.put_nowait(trace)
        except queue.Full:
            self.dropped += 1

    def _worker(self):
        batch: list[tuple[str, dict]] = []
        while True:
            try:
                tr = self.q.get(timeout=0.5)
                batch.append(tr)
                if len(batch) < 50:
                    continue
            except queue.Empty:
                pass
            if batch:
                try:
                    by_t: dict[str, list] = collections.defaultdict(list)
                    for tr in batch:
                        by_t[tr["tenant"]].append(tr)
                    for t, trs in by_t.items():
                        self.cosmos.upsert_many("telemetry", t, trs)
                    TRACE_LOG.parent.mkdir(parents=True, exist_ok=True)
                    with TRACE_LOG.open("a") as f:
                        for tr in batch:
                            f.write(json.dumps(tr) + "\n")
                except Exception:
                    self.dropped += len(batch)
                batch = []

    def flush(self, timeout=5.0):
        end = time.time() + timeout
        while (not self.q.empty()) and time.time() < end:
            time.sleep(0.05)
        time.sleep(0.8)

    @staticmethod
    def make_trace(state: dict) -> dict:
        sm = state.get("stage_ms", {})
        tok = state.get("tokens", {})
        total = (time.perf_counter() - state["t0"]) * 1000
        return {"id": state["trace_id"], "ts": time.time(), "tenant": state["tenant_id"],
                "query_sha": hashlib.sha256(state["query"].encode()).hexdigest()[:12],       # never store raw query text (PHI)
                "blocked": state.get("blocked", False), "block_category": state.get("block_category", ""),
                "cache_hit": state.get("cache_hit", False), "max_hops": state.get("max_hops"),
                "sre_mode": state.get("sre", {}).get("mode", "normal"), "model": state.get("model", ""),
                "latency_ms": {**sm, "total": round(total, 2)}, "tokens": tok,
                "faithfulness": state.get("faithfulness"), "recall_proxy": state.get("recall_proxy"),
                "seeds": state.get("seeds", []), "mcp_calls": state.get("mcp_calls", []), "error": state.get("error", "")}

    def kpis(self, tenant: str | None = None) -> dict:
        tr = [t for t in list(self.recent) if (tenant is None or t["tenant"] == tenant) and not t["blocked"]]
        if not tr:
            return {"n": 0}
        lat = [t["latency_ms"]["total"] for t in tr]
        hit = [t["latency_ms"]["total"] for t in tr if t["cache_hit"]]
        miss = [t["latency_ms"]["total"] for t in tr if not t["cache_hit"]]
        fa = [t["faithfulness"] for t in tr if t.get("faithfulness") is not None and not t["cache_hit"]]
        rc = [t["recall_proxy"] for t in tr if t.get("recall_proxy") is not None]
        tb = sum(t["tokens"].get("baseline", 0) for t in tr)
        to = sum(t["tokens"].get("optimized_effective", 0) for t in tr)
        pr = [t["tokens"]["reduction_pct"] for t in tr if not t["cache_hit"] and t["tokens"].get("baseline")]
        pct = lambda a, p: round(float(np.percentile(a, p)), 1) if a else None
        return {"n": len(tr), "p50_ms": pct(lat, 50), "p95_ms": pct(lat, 95), "p95_cache_hit_ms": pct(hit, 95), "p95_cache_miss_ms": pct(miss, 95),
                "cache_hit_ratio": round(len(hit) / len(tr), 3),
                "faithfulness_rolling": round(float(np.mean(fa)), 4) if fa else None,
                "context_recall_proxy": round(float(np.mean(rc)), 4) if rc else None,
                "token_reduction_pruning_avg": round(float(np.mean(pr)), 4) if pr else None,
                "token_reduction_overall": round(1 - to / tb, 4) if tb else None,
                "tokens_baseline": tb, "tokens_effective": to,
                "blocked_total": sum(1 for t in list(self.recent) if t["blocked"]), "dropped_traces": self.dropped}
