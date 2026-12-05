# data
Synthetic only. `raw/_shared/` ingested for every tenant; `raw/<tenant>/` is tenant-specific (formularies differ on purpose to prove isolation).
`ontology/terminology.json` = canonical entity lexicon (RxNorm, ICD-10, CPT, CYP enzymes, policies) used by the resolver and the terminology MCP server.
`blob/` and `db/` are generated local stand-ins for Azure Blob / Cosmos — gitignored, rebuild with `scripts/build_index.py`.
