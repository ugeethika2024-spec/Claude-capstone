"""SRE Agent: continuous health-check + circuit-breaker. Throttles max_hops, routes to fallback model, trips breaker."""
from __future__ import annotations
import threading, time, collections, uuid
import numpy as np
from .. import config
from ..config import KPI, HP

DEFAULT_HOPS = 2
WINDOW_S = 30
MIN_SAMPLES = 20
MAX_INFLIGHT = 64            # concurrency ceiling per process (load shedding)


class SREAgent:
    def __init__(self, cosmos=None, gateway=None):
        self.cosmos, self.gateway = cosmos, gateway
        self.samples: collections.deque = collections.deque(maxlen=2000)   # (ts, latency_ms, ok, cache_hit)
        self.rate_limits: collections.deque = collections.deque(maxlen=500)  # ts of 429s (LLM or Cosmos)
        self.mode = "normal"                      # normal | degraded | open
        self.breaker_until = 0.0
        self.inflight = 0
        self.events: list[dict] = []
        self.on_alert = None                      # callback(incident) -> triggers RCA
        self.llm_429_chaos = False                # chaos hook
        self._lock = threading.Lock()

    # --- request lifecycle
    def enter(self) -> bool:
        with self._lock:                  # never hard-fail: overload is handled by degraded/open serving modes
            self.inflight += 1
            return True

    def exit(self):
        with self._lock:
            self.inflight = max(0, self.inflight - 1)

    def record(self, latency_ms: float, ok: bool, cache_hit: bool):
        self.samples.append((time.time(), latency_ms, ok, cache_hit))

    def record_429(self, source: str):
        self.rate_limits.append(time.time())
        self._event("rate_limit_429", {"source": source})

    # --- evaluation (called at the top of every request)
    def window(self):
        cutoff = time.time() - WINDOW_S
        return [s for s in list(self.samples) if s[0] >= cutoff]

    def p95(self) -> float:
        w = self.window()
        return float(np.percentile([s[1] for s in w], 95)) if len(w) >= MIN_SAMPLES else 0.0

    def snapshot(self) -> dict:
        w = self.window()
        errs = sum(1 for s in w if not s[2])
        rl = sum(1 for t in self.rate_limits if t >= time.time() - WINDOW_S)
        return {"mode": self.mode, "p95_ms": round(self.p95(), 1), "samples": len(w),
                "error_rate": round(errs / len(w), 4) if w else 0.0, "rate_limits_30s": rl,
                "ru_utilization": round(self.cosmos.ru_utilization, 3) if self.cosmos else 0.0,
                "inflight": self.inflight, "max_hops": HP.max_hops, "breaker_open": time.time() < self.breaker_until,
                "mcp_failures_60s": len(self.gateway.recent_failures()) if self.gateway else 0}

    def evaluate(self) -> dict:
        s = self.snapshot()
        now = time.time()
        p95, err = s["p95_ms"], s["error_rate"]
        overloaded = (p95 > KPI.p95_latency_ms * 1.5 or err > 0.05 or s["inflight"] >= MAX_INFLIGHT * 0.9)
        stressed = (p95 > KPI.p95_latency_ms * 0.8 or s["rate_limits_30s"] >= 3 or s["ru_utilization"] > 0.8 or s["mcp_failures_60s"] >= 3)
        prev = self.mode
        if overloaded:
            self.mode, self.breaker_until = "open", now + 10
        elif self.mode == "open" and now < self.breaker_until:
            pass                                          # stay open for cooldown
        elif stressed:
            self.mode = "degraded"
        elif self.mode != "normal" and p95 < KPI.p95_latency_ms * 0.5 and s["rate_limits_30s"] == 0 and s["mcp_failures_60s"] == 0:
            self.mode = "normal"
        # actions
        if self.mode in ("degraded", "open"):
            config.set_max_hops(1)
        elif prev != "normal" and self.mode == "normal":
            config.set_max_hops(DEFAULT_HOPS)
        if self.mode != prev:
            inc = self._event(f"mode_{prev}_to_{self.mode}", s)
            if self.mode in ("degraded", "open") and self.on_alert:
                self.on_alert(inc)
        s["mode"] = self.mode
        return {"mode": self.mode, "max_hops": HP.max_hops, "fallback_model": self.mode != "normal",
                "breaker_open": self.mode == "open", "snapshot": s}

    def _event(self, kind: str, data: dict) -> dict:
        inc = {"id": f"inc-{uuid.uuid4().hex[:8]}", "ts": time.time(), "kind": kind, "data": data}
        self.events.append(inc)
        self.events = self.events[-200:]
        if self.cosmos:
            try:
                self.cosmos.upsert("incidents", "hosp_alpha", inc)
            except Exception:
                pass
        return inc
