"""Step 5: hybrid property graph (Entity -> Typed Edge -> Entity) + HNSW indexes at 3 granularities."""
from __future__ import annotations
import math
from collections import defaultdict
import hnswlib
import numpy as np
from ..storage.cosmos import CosmosLite


class HNSW:
    def __init__(self, ids: list[str], vecs: np.ndarray):
        self.ids = ids
        self.idx = None
        if len(ids):
            self.idx = hnswlib.Index(space="cosine", dim=vecs.shape[1])
            self.idx.init_index(max_elements=len(ids), ef_construction=200, M=16)
            self.idx.add_items(vecs, np.arange(len(ids)))
            self.idx.set_ef(max(50, 2 * min(len(ids), 20)))

    def search(self, q: np.ndarray, k: int) -> list[tuple[str, float]]:
        if not self.idx:
            return []
        k = min(k, len(self.ids))
        labels, dists = self.idx.knn_query(q, k=k)
        return [(self.ids[int(l)], float(1 - d)) for l, d in zip(labels[0], dists[0])]


class TenantGraph:
    def __init__(self, tenant: str, entities: list[dict], edges: list[dict], chunks: list[dict], communities: list[dict]):
        self.tenant = tenant
        self.entities = {e["id"]: e for e in entities}
        self.edges = {e["id"]: e for e in edges}
        self.chunks = {c["id"]: c for c in chunks}
        self.communities = {c["id"]: c for c in communities}
        self.adj: dict[str, list[str]] = defaultdict(list)       # node -> edge ids (undirected traversal)
        for e in edges:
            self.adj[e["head"]].append(e["id"])
            if e["tail"] != e["head"]:
                self.adj[e["tail"]].append(e["id"])
        n = max(1, len(self.entities) - 1)
        self.centrality = {k: len(v) / n for k, v in self.adj.items()}
        self.h_entity = HNSW([e["id"] for e in entities], np.array([e["embedding"] for e in entities], dtype=np.float32)) if entities else HNSW([], np.zeros((0, 1)))
        self.h_chunk = HNSW([c["id"] for c in chunks], np.array([c["embedding"] for c in chunks], dtype=np.float32)) if chunks else HNSW([], np.zeros((0, 1)))
        self.h_comm = HNSW([c["id"] for c in communities], np.array([c["embedding"] for c in communities], dtype=np.float32)) if communities else HNSW([], np.zeros((0, 1)))

    def stats(self) -> dict:
        return {"tenant": self.tenant, "entities": len(self.entities), "edges": len(self.edges),
                "chunks": len(self.chunks), "communities": len(self.communities)}

    def other(self, edge: dict, node: str) -> str:
        return edge["tail"] if edge["head"] == node else edge["head"]


def load_tenant_graph(tenant: str, cosmos: CosmosLite) -> TenantGraph:
    return TenantGraph(tenant, cosmos.query("entities", tenant), cosmos.query("edges", tenant),
                       cosmos.query("chunks", tenant), cosmos.query("communities", tenant))
