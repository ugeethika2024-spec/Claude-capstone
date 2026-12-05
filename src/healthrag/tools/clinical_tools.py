"""Typed LangChain @tool functions bound to the LangGraph reasoning node."""
from __future__ import annotations
import json, re
from langchain_core.tools import tool
from ..config import HP, DEFAULT_TENANT
from ..ingestion.phi import redact
from ..mcp_client import GATEWAY

_CITE = re.compile(r"\[Source:\s*([^|\]]+?)\s*\|\s*([^\]]+?)\s*\]")


@tool
def phi_redaction_scrubber(text: str) -> str:
    """Redact HIPAA/DISHA identifiers (names, MRN, SSN, phone, email, DOB, Aadhaar/ABHA) from text."""
    return redact(text)[0]


@tool
def multi_hop_subgraph_retriever(seed_entities: list[str], max_hops: int = 2, tenant_id: str = DEFAULT_TENANT) -> dict:
    """Retrieve a pruned 1-3 hop clinical subgraph for canonical seed entity ids (via mcp-azure-cosmos-graph)."""
    return GATEWAY.call("mcp-azure-cosmos-graph", "traverse_subgraph", tenant_id=tenant_id, seed_ids=seed_entities,
                        max_hops=max_hops, top_k_edges=HP.top_k_edges)


@tool
def citation_verifier(claim: str, subgraph_context: dict | str) -> dict:
    """Verify a claim: it must carry [Source: Doc_ID | Edge_ID] citations that exist in the subgraph and whose
    entities are named in the claim. Returns {supported, citations, reason}."""
    ctx = json.loads(subgraph_context) if isinstance(subgraph_context, str) else subgraph_context
    edges = {e["id"]: e for e in ctx.get("edges", [])}
    nodes = ctx.get("nodes", {})
    cites = _CITE.findall(claim)
    if not cites:
        return {"supported": False, "citations": [], "reason": "no citation"}
    low = claim.lower()
    for doc, eid in cites:
        e = edges.get(eid.strip())
        if not e:
            return {"supported": False, "citations": cites, "reason": f"unknown edge {eid}"}
        if doc.strip() not in e["doc_ids"]:
            return {"supported": False, "citations": cites, "reason": f"doc {doc} does not back {eid}"}
        names = [nodes.get(e["head"], {}).get("name", ""), nodes.get(e["tail"], {}).get("name", "")]
        if not any(n and n.lower() in low for n in names):
            return {"supported": False, "citations": cites, "reason": f"claim does not mention entities of {eid}"}
    return {"supported": True, "citations": cites, "reason": "ok"}


TOOLS = [phi_redaction_scrubber, multi_hop_subgraph_retriever, citation_verifier]
