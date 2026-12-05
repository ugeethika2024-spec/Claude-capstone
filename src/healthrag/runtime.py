"""Process-wide runtime: storage, cache, per-tenant graphs, SRE/telemetry singletons."""
from __future__ import annotations
import threading
from .config import TENANTS
from .storage.blob import LocalBlobStore
from .storage.cosmos import CosmosLite
from .storage.cache import SemanticCache
from .index.graph_index import load_tenant_graph, TenantGraph


class Runtime:
    def __init__(self):
        self.cosmos = CosmosLite()
        self.blob = LocalBlobStore()
        self.cache = SemanticCache()
        self._graphs: dict[str, TenantGraph] = {}
        self._lock = threading.Lock()

    def graph(self, tenant: str) -> TenantGraph:
        if tenant not in TENANTS:
            raise KeyError(f"unknown tenant {tenant}")
        g = self._graphs.get(tenant)
        if g is None:
            with self._lock:
                g = self._graphs.get(tenant)
                if g is None:
                    g = self._graphs[tenant] = load_tenant_graph(tenant, self.cosmos)
                    if not g.entities:
                        raise RuntimeError(f"no index for {tenant}; run scripts/build_index.py")
        return g

    def reload(self):
        with self._lock:
            self._graphs.clear()


_RT: Runtime | None = None
_rt_lock = threading.Lock()


def get_runtime() -> Runtime:
    global _RT
    with _rt_lock:
        if _RT is None:
            _RT = Runtime()
        return _RT
