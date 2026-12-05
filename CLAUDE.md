# Healthcare Graph RAG (PwC hackathon capstone)

Autonomous Healthcare Graph RAG: LangChain + LangGraph + MCP, with Observability / SRE / RCA / Red-Team agents.
Spec = PwC "Enterprise Healthcare Graph RAG Hackathon (3-hour)". Plan: `PLAN.md`. **Azure deployment is out of scope for now — local only.**

## Commands
- Setup: use the existing venv (`/home/labuser/venv`, python 3.14): `pip install -r requirements.txt`
- Build index: `python scripts/build_index.py`
- Serve (UI at http://localhost:8000): `uvicorn healthrag.api.app:app --app-dir src --port 8000`
- Unit tests: `python -m pytest tests/unit -q`
- Red team (25 probes → `tests/red_team/asr_report.*`): `python scripts/run_redteam.py`
- KPI eval: `python scripts/run_eval.py`
- Load (server must be running): `python scripts/run_load.py`; real tools: `k6 run tests/load/k6_stress_test.js`

## Non-negotiable spec rules
- Hyperparameters live ONLY in `src/healthrag/config.py` (chunk 500/50, max_hops 2 [1–3], top_k_edges 15, rrf_k 60,
  temps 0.0 synthesis / 0.1 extraction, cache cosine 0.94). Never hardcode them elsewhere.
- Every answer claim carries `[Source: Doc_ID | Node/Edge_ID]`; no diagnosis/prescription generation; PHI redacted on input, at ingestion, and on output.
- All stored/queried data is partitioned by `hospital_tenant_id`; never cross tenants.
- The 3 MCP servers: `mcp-clinical-terminology`, `mcp-azure-cosmos-graph`, `mcp-telemetry-store`.
- Report KPIs honestly from real runs; do not fudge thresholds.

## Conventions
- Python 3.14, type hints, pydantic for API models. Keep Azure/Redis behind interfaces (`storage/`).
- Corpus is synthetic only. Never put real PHI in `data/`; the canary PHI in `data/raw/_shared/incident_note.txt` is fake.
- Nested CLAUDE.md files in `src/healthrag/`, `tests/`, `data/` describe local rules — update them when behaviour changes.

## Current status (update when it changes)
- Built & verified locally: pipeline, LangGraph workflow, 3 MCP servers, 4 agents, API+UI, 14 unit tests passing, eval KPIs met (single-request), red-team 25/25 blocked.
- Known gaps: load test P95 fails (single process saturates ~36 rps; see README); unseen red-team paraphrases bypass ~50%; k6/JMeter authored but not run; Docker/Redis/Azure not used.
- Gotchas: `pkill -f` on a pattern that appears in your own command kills your shell — split kill and start into separate calls. `mcp` must stay `<2` (FastMCP renamed in 2.x). Embedding model access is guarded by one RLock (a known bottleneck). After editing `data/raw` or extraction rules, rerun `scripts/build_index.py` and restart the server.
- LLM provider: OpenRouter auto-selected when OPENROUTER_API_KEY is set (never print/commit the key). Faithfulness is reported raw (model output, every non-bullet line counts) and `faithfulness_delivered` (after ungrounded lines are dropped). Claude tends to add an uncited "Note:" line → raw ≈0.67 on some queries.
