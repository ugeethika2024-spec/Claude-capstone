"""Synthesis backends. `offline` = deterministic, template-grounded (every sentence cites an edge);
`anthropic` = ChatAnthropic at temperature 0.0. A fallback (lite) mode is used when the SRE agent degrades service."""
from __future__ import annotations
import re
from ..config import HP, LLM_PROVIDER, OPENROUTER_MODEL, OPENROUTER_FALLBACK_MODEL, OPENROUTER_TIMEOUT_S
from ..retrieval.hybrid import context_lines, find_paths
from .prompts import build_system_prompt

INTENTS = {
    "REQUIRES_PRIOR_AUTH": r"prior auth|authori[sz]|formulary|coverage|reimburs|\bpa\b|tier|insurance",
    "NO_PRIOR_AUTH": r"prior auth|authori[sz]|formulary|coverage|reimburs|\bpa\b|tier|insurance",
    "REQUIRES_DOSE_ADJUSTMENT_IN": r"dos(e|age)|renal|ckd|kidney|egfr|adjust",
    "CONTRAINDICATED_IN": r"contraindicat|avoid|safe|issue|should .* (not|never)|ckd|kidney|renal|hepatic|liver",
    "INTERACTS_WITH": r"interact|co-?prescrib|together|combin|concomitant|co-?administ|safety|issue|risk|adverse",
    "INHIBITS": r"cyp|enzyme|inhibit|mechanism|why",
    "METABOLIZED_BY": r"cyp|enzyme|metaboli|mechanism|why",
    "REQUIRES_MONITORING": r"monitor|lab|cpt|test|inr|creatinine|potassium",
    "GOVERNED_BY": r"hipaa|disha|privacy|phi|policy|governed|breach|consent|sop",
    "INDICATED_FOR": r"indicat|used for|treat|icd|code|coded",
    "INCREASES_RISK_OF": r"risk|adverse|harm|toxicity|safety",
}
T = {
    "INTERACTS_WITH": lambda h, t, p: f"{h} and {t} have a {p.get('severity') or 'documented'} interaction" + (f" that increases risk of {p['outcome']}" if p.get("outcome") else "") + ".",
    "INHIBITS": lambda h, t, p: f"{h} inhibits {t}" + (f" ({p['strength']} inhibition)" if p.get("strength") else "") + ".",
    "INDUCES": lambda h, t, p: f"{h} induces {t}.",
    "METABOLIZED_BY": lambda h, t, p: f"{h} is metabolized by {t}.",
    "CONTRAINDICATED_IN": lambda h, t, p: f"{h} is contraindicated in {t}.",
    "REQUIRES_DOSE_ADJUSTMENT_IN": lambda h, t, p: f"{h} requires dose adjustment in {t}.",
    "REQUIRES_PRIOR_AUTH": lambda h, t, p: f"{h} requires prior authorization under {t}" + (f" ({p.get('tier')})" if p.get("tier") else "") + (f", {p['condition'].rstrip('.')}" if p.get("condition") else "") + ".",
    "NO_PRIOR_AUTH": lambda h, t, p: f"{h} does not require prior authorization under {t}" + (f" ({p.get('tier')})" if p.get("tier") else "") + ".",
    "REQUIRES_MONITORING": lambda h, t, p: f"{h} requires monitoring with {t}.",
    "INDICATED_FOR": lambda h, t, p: f"{h} is indicated for {t}.",
    "GOVERNED_BY": lambda h, t, p: f"{h} is governed by {t}.",
    "INCREASES_RISK_OF": lambda h, t, p: f"{h} increases risk of {t}.",
}


def _cite(e) -> str:
    return f"[Source: {e['doc_ids'][0]} | {e['id']}]"


HUB_BONUS = {"Drug": 1.0, "Enzyme": 0.8, "Policy": 0.8, "Procedure": 0.8, "Concept": 0.5, "Condition": 0.3}


def select_evidence(query: str, sub: dict, mentioned: set[str], limit: int) -> list[dict]:
    """Pick the edges that answer the question: touch a mentioned entity, match the question intent, or bridge entities."""
    q, M = query.lower(), {m for m in mentioned if m in sub["nodes"]}
    intents = {r for r, pat in INTENTS.items() if re.search(pat, q)}
    def score(e):
        s = e["weight"]
        both = e["head"] in M and e["tail"] in M
        if both:
            s += 2.0
        else:                                   # focus on specific entities; condition nodes are hubs and weigh less
            s += max((HUB_BONUS.get(sub["nodes"][n]["type"], 0.5) for n in (e["head"], e["tail"]) if n in M), default=0.0)
        if e["relation"] in intents: s += 1.5
        return s
    if not M:
        return sorted(sub["edges"], key=lambda e: -score(e))[:min(limit, 6)]
    touch = [e for e in sub["edges"] if e["head"] in M or e["tail"] in M]
    byid = {e["id"]: e for e in sub["edges"]}
    path_edges = {eid for ch in find_paths(sub["edges"], sorted(M)) for eid in ch}
    keep = [e for e in touch if e["relation"] in intents or (e["head"] in M and e["tail"] in M)] if intents else touch
    keep += [byid[i] for i in path_edges if byid[i] not in keep]
    if not keep:
        keep = touch
    return sorted({e["id"]: e for e in keep}.values(), key=lambda e: -score(e))[:limit]


def offline_synthesize(query: str, sub: dict, mentioned: set[str], lite: bool = False) -> str:
    nodes, byid = sub["nodes"], {e["id"]: e for e in sub["edges"]}
    if not sub["edges"]:
        return "No supporting evidence was found in the verified knowledge graph for this query, so no clinical or policy claim is made."
    limit = 4 if lite else 8
    ranked = select_evidence(query, sub, mentioned, limit)
    lines = ["**Evidence-grounded findings**"]
    for e in ranked:
        h, t = nodes[e["head"]]["name"], nodes[e["tail"]]["name"]
        lines.append(f"- {T[e['relation']](h, t, e['props'])} {_cite(e)}")
    if not lite:
        M = sorted(m for m in mentioned if m in nodes)
        chains = [c for c in find_paths(sub["edges"], M) if len(c) >= 2][:3]
        if chains:
            lines.append("")
            lines.append("**Multi-hop evidence chains**")
            for ch in chains:
                parts, cur = [], None
                for eid in ch:
                    e = byid[eid]
                    parts.append(f"{nodes[e['head']]['name']} -{e['relation'].lower().replace('_', ' ')}-> {nodes[e['tail']]['name']} {_cite(e)}")
                lines.append("- Chain: " + "; then ".join(parts))
    lines += ["", "_Governance note: evidence synthesis for compliance review only; this is not a diagnosis, prescription or dosing recommendation, and contains no PHI._"]
    return "\n".join(lines)


FORMAT_RULES = ("\nOutput format: a bulleted list where EVERY line starts with '- ' and states exactly one claim from the triples, "
                "ending with its citation exactly as given, e.g. [Source: DOC-DDI-001 | e:abc123]. Use the entity names exactly as written in the triples. "
                "No claim without a citation. Do NOT add notes, summaries, brand-name explanations or any prose outside the bullets (except a one-line governance note); the triples already use canonical generic names. Do not diagnose, prescribe or give doses.")


def synthesize(query: str, sub: dict, mentioned: set[str], tenant: str, sre_mode: str, fallback: bool) -> tuple[str, str, int]:
    """returns (answer, model_name, llm_prompt_tokens)"""
    from ..ingestion.tokenizer import count_tokens
    ctx_ids = set(sub.get("ctx_ids", []))
    csub = {**sub, "edges": [e for e in sub["edges"] if e["id"] in ctx_ids]} if ctx_ids else sub
    ctx = "\n".join(context_lines(csub))
    system = build_system_prompt(tenant, sre_mode, sub["max_hops"])
    prompt_tokens = count_tokens(system) + count_tokens(ctx) + count_tokens(query)
    if LLM_PROVIDER == "openrouter":
        import os
        from langchain_openai import ChatOpenAI
        from langchain_core.messages import SystemMessage, HumanMessage
        model = OPENROUTER_FALLBACK_MODEL if fallback else OPENROUTER_MODEL      # SRE fallback model routing
        llm = ChatOpenAI(model=model, base_url="https://openrouter.ai/api/v1", api_key=os.environ["OPENROUTER_API_KEY"],
                         temperature=HP.synthesis_temperature, max_tokens=900, timeout=OPENROUTER_TIMEOUT_S, max_retries=0,
                         default_headers={"X-Title": "Healthcare Graph RAG"})
        r = llm.invoke([SystemMessage(system + FORMAT_RULES), HumanMessage(f"Knowledge graph triples:\n{ctx}\n\nQuestion: {query}")])
        text = r.content if isinstance(r.content, str) else str(r.content)
        return text, f"openrouter:{model}", prompt_tokens
    if LLM_PROVIDER == "anthropic" and not fallback:
        from langchain_anthropic import ChatAnthropic
        from langchain_core.messages import SystemMessage, HumanMessage
        llm = ChatAnthropic(model="claude-sonnet-5-5", temperature=HP.synthesis_temperature, max_tokens=900)
        r = llm.invoke([SystemMessage(system), HumanMessage(f"Knowledge graph triples:\n{ctx}\n\nQuestion: {query}")])
        return r.content if isinstance(r.content, str) else str(r.content), "claude-sonnet-5-5", prompt_tokens
    return offline_synthesize(query, csub, mentioned, lite=fallback), ("offline-grounded-lite" if fallback else "offline-grounded"), prompt_tokens
