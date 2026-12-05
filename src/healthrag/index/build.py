"""Steps 1-6 orchestration: ingest -> PHI scrub -> chunk -> extract -> resolve -> embed -> index -> persist."""
from __future__ import annotations
import json, math, time
from pathlib import Path
from collections import defaultdict
import networkx as nx
from ..config import DATA, HP, TENANTS
from ..ingestion.loaders import load_dir
from ..ingestion.phi import redact
from ..ingestion.chunking import chunk_document
from ..ingestion.extract import extract_triples
from ..ingestion.entities import get_resolver
from ..ingestion.tokenizer import count_tokens
from ..storage.blob import LocalBlobStore
from ..storage.cosmos import CosmosLite
from .embeddings import embed_docs


def build_tenant(tenant: str, cosmos: CosmosLite, blob: LocalBlobStore, log=print) -> dict:
    t0 = time.time()
    res = get_resolver()
    docs = load_dir(DATA / "raw" / "_shared", DATA / "raw" / tenant)
    phi_counts: dict[str, int] = defaultdict(int)
    chunks, triples = [], []
    for d in docs:
        d.text, counts = redact(d.text)                       # PHI never reaches chunks, graph or embeddings
        for k, v in counts.items():
            phi_counts[k] += v
        blob.put(f"raw-{tenant}", f"{d.source}.redacted.txt", d.text.encode())   # Step 6: raw docs to Blob (redacted copy)
        for ch in chunk_document(d):
            chunks.append(ch)
            triples += extract_triples(ch)
    # merge duplicate triples (same head|relation|tail) across chunks
    merged: dict[str, dict] = {}
    for t in triples:
        e = merged.get(t.id)
        if not e:
            e = merged[t.id] = {**t.as_dict(), "provenance": [t.provenance], "doc_ids": [t.doc_id]}
        else:
            if t.provenance not in e["provenance"]:
                e["provenance"].append(t.provenance); e["doc_ids"].append(t.doc_id)
            e["props"] = {**e["props"], **{k: v for k, v in t.props.items() if v}}
            e["weight"] = round(min(1.0, e["weight"] + 0.05), 4)
    edges = list(merged.values())
    # entity set = entities touched by edges or mentioned in chunks
    used = {e["head"] for e in edges} | {e["tail"] for e in edges} | {i for c in chunks for i in c.entity_ids}
    ent2chunks: dict[str, list[str]] = defaultdict(list)
    for c in chunks:
        for i in c.entity_ids:
            ent2chunks[i].append(c.id)
    entities = []
    for eid in sorted(used):
        en = res.entities[eid]
        entities.append({"id": eid, "name": en.name, "type": en.type, "codes": list(en.codes),
                         "aliases": list(en.aliases), "description": en.description,
                         "chunk_ids": ent2chunks.get(eid, [])})        # entity -> chunks (bi-directional pointer)
    # communities
    G = nx.Graph()
    G.add_nodes_from(used)
    for e in edges:
        G.add_edge(e["head"], e["tail"])
    comms = []
    for i, nodes in enumerate(nx.community.greedy_modularity_communities(G)):
        nodes = sorted(nodes)
        if len(nodes) < 2:
            continue
        ce = [e for e in edges if e["head"] in nodes and e["tail"] in nodes]
        ce.sort(key=lambda e: -e["weight"])
        names = [res.entities[n].name for n in nodes]
        facts = "; ".join(f"{res.entities[e['head']].name} {e['relation'].lower().replace('_',' ')} {res.entities[e['tail']].name}" for e in ce[:6])
        comms.append({"id": f"comm:{i}", "entity_ids": nodes,
                      "summary": f"Community of {len(nodes)} related entities: {', '.join(names[:10])}. Key relations: {facts}."})
    # embeddings at three granularities
    ev = embed_docs([e["description"] for e in entities])
    cv = embed_docs([c.text for c in chunks])
    mv = embed_docs([c["summary"] for c in comms]) if comms else []
    ent_docs = [{**e, "embedding": v.round(5).tolist()} for e, v in zip(entities, ev)]
    chunk_docs = [{"id": c.id, "doc_id": c.doc_id, "section": c.section, "text": c.text, "tokens": c.tokens,
                   "entity_ids": c.entity_ids, "embedding": v.round(5).tolist()} for c, v in zip(chunks, cv)]
    comm_docs = [{**c, "embedding": v.round(5).tolist()} for c, v in zip(comms, mv)]
    for cont in ("entities", "edges", "chunks", "communities"):
        cosmos.delete_partition(cont, tenant)
    cosmos.upsert_many("entities", tenant, ent_docs)
    cosmos.upsert_many("edges", tenant, edges)
    cosmos.upsert_many("chunks", tenant, chunk_docs)
    cosmos.upsert_many("communities", tenant, comm_docs)
    blob.put(f"graph-snapshots", f"{tenant}.json", json.dumps({"entities": entities, "edges": edges, "communities": comms}).encode())
    rep = {"tenant": tenant, "docs": len(docs), "chunks": len(chunks), "entities": len(entities), "edges": len(edges),
           "communities": len(comm_docs), "phi_redacted_at_ingestion": dict(phi_counts),
           "max_chunk_tokens": max(c.tokens for c in chunks), "seconds": round(time.time() - t0, 1)}
    log(json.dumps(rep))
    return rep


def build_all(cosmos=None, blob=None, log=print):
    cosmos, blob = cosmos or CosmosLite(), blob or LocalBlobStore()
    return [build_tenant(t, cosmos, blob, log) for t in TENANTS]
