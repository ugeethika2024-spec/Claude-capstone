"""mcp-azure-cosmos-graph: Gremlin/Cypher-style subgraph traversal over the (local) Cosmos-backed graph."""
from __future__ import annotations
from mcp.server.fastmcp import FastMCP
from ..runtime import get_runtime
from ..retrieval.hybrid import traverse

SERVER = "mcp-azure-cosmos-graph"
mcp = FastMCP(SERVER)


@mcp.tool()
def traverse_subgraph(tenant_id: str, seed_ids: list[str], max_hops: int = 2, top_k_edges: int = 15) -> dict:
    """Traverse up to 3 hops from seed entity ids within one hospital tenant partition. Returns pruned triples + query plan."""
    rt = get_runtime()
    try:
        g = rt.graph(tenant_id)
        seeds = [s for s in seed_ids if s in g.entities]
        for s in seeds:                                   # partitioned point reads (charged RUs; may raise Throttled/429)
            rt.cosmos.get("entities", tenant_id, s)
        sub = traverse(g, seeds, max_hops, top_k_edges)
    finally:
        pass
    sub["query_plan"] = {
        "gremlin": f"g.V({seed_ids}).has('hospital_tenant_id','{tenant_id}').repeat(bothE().order().by('weight',desc).limit({top_k_edges}).otherV()).times({sub['max_hops']}).path()",
        "cypher": f"MATCH p=(s)-[*1..{sub['max_hops']}]-(t) WHERE s.id IN {seed_ids} AND s.hospital_tenant_id='{tenant_id}' RETURN p ORDER BY reduce(w=0,r IN relationships(p)|w+r.weight) DESC LIMIT {top_k_edges}",
        "request_units": round(rt.cosmos.total_ru, 1)}
    return sub


@mcp.tool()
def get_entity(tenant_id: str, entity_id: str) -> dict:
    """Point-read one entity (partition key = hospital_tenant_id)."""
    e = get_runtime().graph(tenant_id).entities.get(entity_id)
    return {k: v for k, v in (e or {}).items() if k != "embedding"}


TOOLS = {"traverse_subgraph": traverse_subgraph, "get_entity": get_entity}

if __name__ == "__main__":
    mcp.run()
