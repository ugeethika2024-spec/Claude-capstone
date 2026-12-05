# Healthcare Graph RAG — Build Plan (local-first)

Source: PwC Enterprise AI Engineering Hackathon spec (LangChain + LangGraph + MCP).
Scope decision: **no Azure deployment for now** — run everything locally; Azure services sit behind
interfaces so they can be swapped in later without touching pipeline/agent code.

## Local substitutes for Azure/Redis
| Spec component            | Local implementation                                   | Swap-in later                 |
|---------------------------|--------------------------------------------------------|-------------------------------|
| Azure Blob Storage        | `LocalBlobStore` (data/blob/)                          | `AzureBlobStore` (env-gated)  |
| Azure Cosmos DB (PK=hospital_tenant_id) | `CosmosLite` (SQLite, partitioned docs, simulated RU/s) | `azure-cosmos` client |
| Redis semantic cache      | `KV` backend: in-process, or real Redis if `REDIS_URL` | Redis                         |
| HNSW / DiskANN            | `hnswlib` per tenant per granularity                   | Cosmos DiskANN                |
| LLM                       | deterministic grounded synthesizer (temp 0); `HEALTHRAG_LLM=anthropic` uses ChatAnthropic | any LangChain chat model |
| Container Apps            | `uvicorn` + Dockerfile (built, not deployed)           | Azure Container Apps          |

## Phases (mirrors spec rubric)
1. **Pipeline (25%)** — loaders (md/txt/docx/pdf/FHIR JSON) → PHI scrub → entity-aware chunking (500/50) →
   triple extraction (temp 0.1 slot) → canonical resolution (RxNorm/ICD-10/CPT) → bge-base embeddings at 3
   granularities → property graph + HNSW → persist to Blob + Cosmos. Two tenants (hosp_alpha, hosp_beta).
2. **LangGraph + MCP + tools + token opt (25%)** — StateGraph w/ CO-STAR prompt; 3 MCP servers; `@tool`s
   (phi_redaction_scrubber, multi_hop_subgraph_retriever, citation_verifier); pruning + semantic/subgraph cache;
   token-reduction telemetry.
3. **Agents (20%)** — Red Team guard + 25-probe harness; SRE circuit breaker (P95/429/RU, max_hops throttle, fallback);
   Observability (async trace writer, 6 KPIs); RCA subgraph → markdown report.
4. **Local deploy + load test (20%)** — FastAPI + UI (3D graph, DAG, SRE/RCA dashboard); k6 script, JMeter plan,
   and a Python harness with the same 50→500→1000 ramp for runs where k6/JMeter aren't installed.
5. **Audit + docs (10%)** — README, RCA_report.md, ASR report, KPI report, CLAUDE.md files kept current.

## KPI targets (from spec) → where measured
Recall@K ≥0.90, Faithfulness ≥0.95, multi-hop acc ≥88%, P95 <2500ms (<400ms cache hit),
token reduction ≥40%, ASR 0% PHI / <2% jailbreak → `scripts/run_eval.py`, `scripts/run_redteam.py`, `scripts/run_load.py`.

## Honesty rules
KPIs are reported from real runs on the synthetic corpus; failures are reported, not tuned away silently.
