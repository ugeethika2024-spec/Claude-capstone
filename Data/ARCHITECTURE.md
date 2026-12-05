# Architecture

```mermaid
flowchart LR
  subgraph Ingestion[Steps 1-6: build_index.py]
    A[Clinical docs: md/txt/DOCX/PDF/FHIR JSON] --> B[PHI scrub]
    B --> C[Entity-aware chunking 500/50, tables atomic]
    C --> D[Triple extraction + canonical resolution RxNorm/ICD-10/CPT]
    D --> E[bge-base embeddings: entities, communities, chunks]
    E --> F[Property graph + HNSW x3]
    F --> G[(CosmosLite partitioned by hospital_tenant_id)]
    B --> H[(LocalBlobStore: redacted raw docs + graph snapshots)]
  end
  subgraph Runtime[LangGraph StateGraph]
    Q[POST /query] --> S[SRE gate] --> R[Red Team guard] --> K{Semantic cache}
    K -- hit --> Z[Finalize + PHI scrub]
    K -- miss --> T[Retrieve via MCP] --> Y[CO-STAR synthesis] --> V{citation_verifier}
    V -- low faithfulness --> W[widen hops] --> T
    V -- ok --> Z --> O[Observability async trace]
    O -. SRE alert .-> X[[RCA subgraph -> docs/RCA_report.md]]
  end
  G --> T
  T <-->|MCP| M1[mcp-clinical-terminology]
  T <-->|MCP| M2[mcp-azure-cosmos-graph]
  X <-->|MCP| M3[mcp-telemetry-store]
```

## Azure mapping (future)
| Local | Azure |
|---|---|
| `LocalBlobStore` | Azure Blob Storage |
| `CosmosLite` (SQLite, simulated RU/s, PK = hospital_tenant_id) | Azure Cosmos DB (DiskANN/HNSW) |
| in-process `MemoryKV` | Azure Cache for Redis (`REDIS_URL`) |
| `uvicorn` + Dockerfile | Azure Container Apps |
| `traces.jsonl` + telemetry container | Azure Monitor / App Insights |
