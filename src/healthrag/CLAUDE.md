# src/healthrag — module map
- `config.py` — hyperparameters + KPI thresholds (single source of truth; env-overridable, mutable at runtime by SRE agent).
- `storage/` — `blob.py` (LocalBlobStore), `cosmos.py` (CosmosLite, partitioned, RU accounting), `cache.py` (semantic + subgraph cache).
- `ingestion/` — loaders → `phi.py` scrub → `chunking.py` → `extract.py` (triples) → `entities.py` (canonical resolver) → `tokenizer.py`.
- `index/` — `embeddings.py` (bge-base-en-v1.5), `graph_index.py` (property graph + HNSW + communities), `build.py` (Steps 1–6).
- `retrieval/hybrid.py` — dense entry points + RRF + 1–3 hop traversal + top-K pruning.
- `tools/` — LangChain `@tool`s. `mcp_servers/` — 3 FastMCP servers; `mcp_client.py` gateway (inproc default, stdio optional).
- `agents/` — `red_team.py`, `sre.py`, `observability.py`, `rca.py`.
- `graph/` — `workflow.py` (the StateGraph), `prompts.py` (CO-STAR), `llm.py` (offline grounded synthesizer / ChatAnthropic).
- `api/app.py` — FastAPI + static UI.

Rules: nodes in `graph/workflow.py` stay thin and delegate to modules above. Guard runs BEFORE cache and retrieval.

Known hot spots: `agents/red_team.py::semantic_scores` embeds uncached unique queries under the global embedding lock (load-test bottleneck).
Evidence selection for answers lives in `graph/llm.py::select_evidence` (also sets the LLM context via `ctx_ids`); tune there, then rerun `scripts/run_eval.py`.
