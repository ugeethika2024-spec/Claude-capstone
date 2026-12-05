"""Semantic + subgraph cache. Backend is in-process by default, Redis when REDIS_URL is set.
Semantic lookups are cosine >= threshold over the tenant's cached query embeddings."""
from __future__ import annotations
import json, threading, time
from collections import OrderedDict
import numpy as np
from ..config import HP, REDIS_URL


class MemoryKV:
    def __init__(self, max_items=5000):
        self.d: OrderedDict[str, tuple[float, str]] = OrderedDict()
        self.max, self.lock = max_items, threading.Lock()

    def get(self, k):
        with self.lock:
            v = self.d.get(k)
            if not v or v[0] < time.time():
                self.d.pop(k, None)
                return None
            self.d.move_to_end(k)
            return v[1]

    def set(self, k, v, ttl=3600):
        with self.lock:
            self.d[k] = (time.time() + ttl, v)
            while len(self.d) > self.max:
                self.d.popitem(last=False)

    def clear(self):
        with self.lock:
            self.d.clear()


class RedisKV:
    def __init__(self, url):
        import redis
        self.r = redis.Redis.from_url(url, decode_responses=True)

    def get(self, k):
        return self.r.get(k)

    def set(self, k, v, ttl=3600):
        self.r.set(k, v, ex=ttl)

    def clear(self):
        self.r.flushdb()


class SemanticCache:
    def __init__(self, kv=None):
        self.kv = kv or (RedisKV(REDIS_URL) if REDIS_URL else MemoryKV())
        self._vecs: dict[str, list[tuple[str, np.ndarray]]] = {}   # tenant -> [(key, emb)]
        self._lock = threading.Lock()
        self.hits = self.misses = self.sub_hits = self.sub_misses = 0

    # -- semantic answer cache
    def lookup(self, tenant: str, emb: np.ndarray) -> tuple[dict | None, float]:
        with self._lock:
            entries = list(self._vecs.get(tenant, []))
        best, best_s = None, 0.0
        if entries:
            mat = np.stack([e for _, e in entries])
            sims = mat @ emb
            i = int(np.argmax(sims))
            best_s = float(sims[i])
            if best_s >= HP.cache_threshold:
                raw = self.kv.get(f"sem:{tenant}:{entries[i][0]}")
                if raw:
                    best = json.loads(raw)
        if best:
            self.hits += 1
        else:
            self.misses += 1
        return best, best_s

    def store(self, tenant: str, qkey: str, emb: np.ndarray, payload: dict, ttl=3600):
        self.kv.set(f"sem:{tenant}:{qkey}", json.dumps(payload), ttl)
        with self._lock:
            lst = self._vecs.setdefault(tenant, [])
            if all(k != qkey for k, _ in lst):
                lst.append((qkey, emb))
                if len(lst) > 2000:
                    lst.pop(0)

    # -- subgraph cache (exact key)
    def get_subgraph(self, tenant, seeds: tuple[str, ...], hops: int):
        raw = self.kv.get(f"sub:{tenant}:{hops}:{'|'.join(sorted(seeds))}")
        if raw:
            self.sub_hits += 1
            return json.loads(raw)
        self.sub_misses += 1
        return None

    def put_subgraph(self, tenant, seeds, hops, sub: dict, ttl=3600):
        self.kv.set(f"sub:{tenant}:{hops}:{'|'.join(sorted(seeds))}", json.dumps(sub), ttl)

    @property
    def hit_ratio(self) -> float:
        t = self.hits + self.misses
        return self.hits / t if t else 0.0

    def clear(self):
        self.kv.clear()
        with self._lock:
            self._vecs.clear()
        self.hits = self.misses = self.sub_hits = self.sub_misses = 0
