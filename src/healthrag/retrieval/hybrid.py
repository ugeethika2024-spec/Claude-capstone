"""Hybrid retrieval: dense entry-point lookup (HNSW) + RRF with graph centrality / explicit mentions,
then 1-3 hop traversal with per-seed top-K edge pruning and duplicate-triple removal."""
from __future__ import annotations
import time
from collections import deque
import numpy as np
from ..config import HP
from ..ingestion.entities import get_resolver
from ..ingestion.tokenizer import count_tokens
from ..index.graph_index import TenantGraph

HOP_DECAY = 0.85
MIN_EDGE_SCORE = 0.60       # relevance floor after hop decay (bridges / query-entity edges are always kept)


def rrf(rankings: list[list[str]], k: int) -> dict[str, float]:
    s: dict[str, float] = {}
    for r in rankings:
        for rank, item in enumerate(r, 1):
            s[item] = s.get(item, 0.0) + 1.0 / (k + rank)
    return s


def find_seeds(g: TenantGraph, query: str, q_emb: np.ndarray, n_seeds: int | None = None, rrf_k: int | None = None) -> list[str]:
    n_seeds, rrf_k = n_seeds or HP.n_seeds, rrf_k or HP.rrf_k
    mentions = [e.id for e in get_resolver().entities_in(query) if e.id in g.entities]
    dense = [i for i, _ in g.h_entity.search(q_emb, 20)]
    cands = list(dict.fromkeys(dense + mentions))
    central = sorted(cands, key=lambda i: -g.centrality.get(i, 0))
    scores = rrf([dense, central, mentions, mentions], rrf_k)    # mentions weighted x2 (exact lexical match)
    ranked = sorted(scores, key=lambda i: -scores[i])
    seeds = list(dict.fromkeys(mentions[:6] + ranked))[: max(n_seeds, len(mentions[:6]))]
    return seeds


def _edge_view(e: dict) -> dict:
    return {k: e[k] for k in ("id", "head", "relation", "tail", "weight", "props", "doc_ids", "provenance")}


def traverse(g: TenantGraph, seeds: list[str], max_hops: int | None = None, top_k: int | None = None,
             prefer: set[str] | None = None) -> dict:
    max_hops = max(1, min(3, max_hops or HP.max_hops))
    top_k = top_k or HP.top_k_edges
    prefer = prefer or set(seeds)
    visited_edges: dict[str, int] = {}          # unpruned expansion -> hop discovered
    per_seed: dict[str, dict[str, float]] = {}
    for s in seeds:
        dist, q, seen_nodes = {s: 0}, deque([s]), {s}
        scored: dict[str, float] = {}
        while q:
            n = q.popleft()
            if dist[n] >= max_hops:
                continue
            for eid in g.adj.get(n, []):
                e = g.edges[eid]
                hop = dist[n] + 1
                sc = e["weight"] * (HOP_DECAY ** (hop - 1))
                o = g.other(e, n)
                if o in prefer and o != s:
                    sc += 1.0                    # bridge to another query entity: always valuable
                if sc < MIN_EDGE_SCORE and e['head'] not in prefer and e['tail'] not in prefer:
                    sc = -1.0                          # weak, far from the query entities -> prune
                if eid not in scored or sc > scored[eid]:
                    scored[eid] = sc
                visited_edges.setdefault(eid, hop)
                if o not in dist:
                    dist[o] = hop; q.append(o)
        per_seed[s] = scored
    keep: dict[str, float] = {}
    for s, scored in per_seed.items():
        for eid, sc in sorted(scored.items(), key=lambda kv: -kv[1])[:top_k]:     # top-K per seed
            if sc < 0:
                continue
            keep[eid] = max(keep.get(eid, 0), sc)
    edges = [_edge_view(g.edges[i]) for i in sorted(keep, key=lambda i: -keep[i])]
    nodes = {n: {"name": g.entities[n]["name"], "type": g.entities[n]["type"]}
             for e in edges for n in (e["head"], e["tail"]) if n in g.entities}
    for s in seeds:
        if s in g.entities:
            nodes[s] = {"name": g.entities[s]["name"], "type": g.entities[s]["type"]}
    # naive baseline context = full text of every chunk backing every un-pruned visited edge
    base_chunks = {c for eid in visited_edges for c in g.edges[eid]["provenance"]}
    baseline = sum(g.chunks[c]["tokens"] for c in base_chunks if c in g.chunks)
    return {"seeds": seeds, "max_hops": max_hops, "edges": edges, "nodes": nodes,
            "visited_edges": len(visited_edges), "kept_edges": len(edges), "baseline_tokens": baseline,
            "paths": find_paths(edges, seeds)}


def find_paths(edges: list[dict], seeds: list[str], max_len: int = 4) -> list[list[str]]:
    """Edge-id chains connecting each pair of seeds inside the pruned subgraph."""
    adj: dict[str, list[tuple[str, str]]] = {}
    for e in edges:
        adj.setdefault(e["head"], []).append((e["tail"], e["id"]))
        adj.setdefault(e["tail"], []).append((e["head"], e["id"]))
    out = []
    for i, a in enumerate(seeds):
        for b in seeds[i + 1:]:
            prev, q = {a: None}, deque([a])
            while q and b not in prev:
                n = q.popleft()
                for o, eid in adj.get(n, []):
                    if o not in prev:
                        prev[o] = (n, eid); q.append(o)
            if b in prev:
                chain, cur = [], b
                while prev[cur]:
                    cur, eid = prev[cur][0], prev[cur][1]
                    chain.append(eid)
                if 0 < len(chain) <= max_len:
                    out.append(list(reversed(chain)))
    return out


def context_lines(sub: dict) -> list[str]:
    """Compact, citation-ready serialization of the pruned subgraph (what the LLM actually sees)."""
    lines = []
    for e in sub["edges"]:
        h, t = sub["nodes"][e["head"]]["name"], sub["nodes"][e["tail"]]["name"]
        p = ", ".join(f"{k}={v}" for k, v in e["props"].items() if v)
        lines.append(f"[Source: {e['doc_ids'][0]} | {e['id']}] {h} -{e['relation']}-> {t}" + (f" ({p})" if p else ""))
    return lines


def retrieve(g: TenantGraph, query: str, q_emb: np.ndarray, max_hops: int | None = None) -> dict:
    t0 = time.perf_counter()
    seeds = find_seeds(g, query, q_emb)
    t1 = time.perf_counter()
    sub = traverse(g, seeds, max_hops, prefer=set(get_resolver().entities_in(query) and [e.id for e in get_resolver().entities_in(query)]) or set(seeds))
    t2 = time.perf_counter()
    sub["top_chunks"] = [c for c, _ in g.h_chunk.search(q_emb, 3)]
    sub["community"] = (g.h_comm.search(q_emb, 1) or [(None, 0)])[0][0]
    sub["timing_ms"] = {"seed_lookup": round((t1 - t0) * 1000, 2), "traversal": round((t2 - t1) * 1000, 2)}
    sub["optimized_tokens"] = count_tokens("\n".join(context_lines(sub)))
    return sub
