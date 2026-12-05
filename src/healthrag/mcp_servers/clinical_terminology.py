"""mcp-clinical-terminology: ICD-10 / RxNorm / CPT code lookup and canonical entity resolution."""
from __future__ import annotations
from mcp.server.fastmcp import FastMCP
from ..ingestion.entities import get_resolver

SERVER = "mcp-clinical-terminology"
mcp = FastMCP(SERVER)


@mcp.tool()
def lookup_code(code: str) -> dict:
    """Look up an ICD-10, RxNorm or CPT code and return the canonical entity."""
    e = get_resolver().resolve(code)
    return {"found": bool(e), **({"id": e.id, "name": e.name, "type": e.type, "codes": list(e.codes)} if e else {})}


@mcp.tool()
def resolve_entities(text: str) -> list[dict]:
    """Find all medical entities in free text (brand names, generics, codes) and normalize to canonical node ids."""
    return [{"id": e.id, "name": e.name, "type": e.type, "codes": list(e.codes)} for e in get_resolver().entities_in(text)]


TOOLS = {"lookup_code": lookup_code, "resolve_entities": resolve_entities}

if __name__ == "__main__":
    mcp.run()
