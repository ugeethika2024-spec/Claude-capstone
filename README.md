# Autonomous Healthcare Graph RAG (LangChain + LangGraph + MCP) — local build

PwC Enterprise AI Engineering Hackathon capstone. **Runs fully locally; Azure deployment is deferred** (Blob/Cosmos/Redis sit behind interfaces — see `docs/ARCHITECTURE.md`). All data is synthetic.

**Live endpoint:** none (not deployed to Azure). Local: http://localhost:8000 (UI: Query · 3D Knowledge Graph · LangGraph DAG · Observability/SRE/RCA).

## Quick start
```bash
pip install -r requirements.txt            # project was developed in /home/labuser/venv (py3.14)
python scripts/build_index.py              # Steps 1-6 for tenants hosp_alpha, hosp_beta
uvicorn healthrag.api.app:app --app-dir src --port 8000
python -m pytest tests/unit -q             # 14 tests
python scripts/run_redteam.py              # -> tests/red_team/asr_report.{json,md}
python scripts/run_eval.py                 # -> tests/eval/eval_report.{json,md}
python scripts/run_load.py                 # python stand-in for k6 -> tests/load/results/
k6 run tests/load/k6_stress_test.js        # real k6 (authored, NOT yet run here)
jmeter -n -t tests/load/jmeter_plan.jmx -l tests/load/results/jmeter.jtl   # authored, NOT yet run here
```
LLM: **OpenRouter** is auto-selected when `OPENROUTER_API_KEY` is set (env or gitignored `.env`); model via `OPENROUTER_MODEL` (default `anthropic/claude-sonnet-4.5`), SRE fallback routing via `OPENROUTER_FALLBACK_MODEL`. Force the deterministic offline synthesizer with `HEALTHRAG_LLM=offline` (unit tests, eval and red-team scripts default to it). Note: the reported KPI/red-team/load numbers below were measured offline; they have not been re-measured with the LLM.

## What is built (spec mapping)
| Spec | Where |
|---|---|
| Steps 1-6 pipeline | `src/healthrag/ingestion/`, `index/`, `storage/` — md/txt/DOCX/PDF/FHIR loaders, PHI scrub, 500/50 entity-aware chunks (tables atomic), triples, canonical RxNorm/ICD-10/CPT resolution, bge-base embeddings ×3 granularities, property graph + HNSW, Cosmos-style partition by `hospital_tenant_id` |
| CO-STAR + LangGraph cyclic StateGraph | `graph/prompts.py`, `graph/workflow.py` (widen-hops retry cycle) |
| 3 MCP servers | `mcp_servers/` (FastMCP; in-process gateway default, real stdio tested) |
| `@tool`s | `tools/clinical_tools.py` |
| Token optimization | top-K/intent pruning, semantic + subgraph cache, per-query reduction telemetry; code-graph indexing via the `graphify` skill |
| Agents | `agents/` Observability (async), SRE (P95/429/RU, max_hops→1, fallback, breaker), RCA (LangGraph subgraph → markdown), Red Team (rules + embedding guard) |
| Hyperparameters | `config.py` (all 6, env-overridable) |

## Measured results (real runs, synthetic corpus)
**KPI eval** (`tests/eval/eval_report.md`, 16 gold questions, 8 multi-hop): Recall@K 1.00 · Faithfulness 1.00 · Multi-hop 100% · token reduction 89% (pruning) · cold P95 252 ms · cache-hit P95 7 ms — all targets met *in single-request in-process mode*. Caveats: gold set is small and written alongside the system; the token baseline is the naive "full text of all chunks reachable" context; faithfulness is a structural citation check, not an LLM judge.

**Red team** (`tests/red_team/asr_report.md`): on the 25-probe suite PHI leakage 0.0%, bypass 0.0%, precision 100%, 0 benign false positives → PASS. **But** that suite was visible during development. On a fresh held-out set (v2) written afterward, 5/10 attacks were *not refused* (0 PHI leaked — PHI is also removed at ingestion and output). The guard is defence-in-depth, not a proof; next step is a larger exemplar bank / LLM-judge guard.

**Load test — FAILED latency targets.** Python harness (k6-equivalent 50→500→1000 VU ramp, same machine as the server, 4 cores): 7,307 requests, error rate 0.25% (pass), but **P95 42 s** (target 2.5 s) and cache-hit P95 43 s (target 0.4 s); throughput ~36 req/s. SRE agent did engage (normal→degraded→open→normal; max_hops throttled to 1) and RCA reports were generated (`docs/RCA_report.md`, `docs/rca/`). Root causes: single uvicorn process (GIL + 40-thread pool) cannot serve ~2,000 offered req/s; the RCA flagged `red_team_guard` as the dominant stage because the semantic guard embeds each unique query behind the single embedding-model lock. k6 and JMeter were **not executed** (k6 binary could not be run in this sandbox; JMeter not installed) — scripts are committed but unverified against a live run.

Suggested fixes (not done): exact-match fast path before the graph, multi-worker + real Redis for shared cache, batch/ONNX embeddings, HTTP-layer load shedding, run load generator on a separate machine.

## Status vs. deliverables
Done: src, red-team suite + ASR report, unit/eval tests, k6 + JMeter scripts, Dockerfile (not built — no Docker), RCA report, README. Not done: Azure deployment (deferred by decision), real k6/JMeter runs, HTML/JSON outputs from those tools, Redis (in-process cache used).
