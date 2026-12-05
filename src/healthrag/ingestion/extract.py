"""Step 1b: structured entity-relation triple extraction (rule/lexicon based, deterministic).
Output schema: {"head","relation","tail","provenance","doc_id", + props}. An LLM extractor
(temperature = HP.extraction_temperature) can be slotted in via `extract_triples_llm` when enabled."""
from __future__ import annotations
import hashlib, re
from dataclasses import dataclass, field
from .entities import get_resolver, Entity
from .chunking import Chunk

REL_WEIGHT = {"INTERACTS_WITH": 1.0, "CONTRAINDICATED_IN": 0.95, "INHIBITS": 0.9, "REQUIRES_PRIOR_AUTH": 0.9,
              "REQUIRES_DOSE_ADJUSTMENT_IN": 0.85, "METABOLIZED_BY": 0.8, "INCREASES_RISK_OF": 0.8,
              "GOVERNED_BY": 0.7, "REQUIRES_MONITORING": 0.6, "INDICATED_FOR": 0.4, "NO_PRIOR_AUTH": 0.5, "INDUCES": 0.9}
SEVERITY = {"major": 1.0, "moderate": 0.75, "minor": 0.5, "strong": 1.0}


@dataclass
class Triple:
    head: str
    relation: str
    tail: str
    provenance: str            # chunk id
    doc_id: str
    props: dict = field(default_factory=dict)

    @property
    def id(self) -> str:
        return "e:" + hashlib.sha1(f"{self.head}|{self.relation}|{self.tail}".encode()).hexdigest()[:10]

    @property
    def weight(self) -> float:
        w = REL_WEIGHT.get(self.relation, 0.5)
        return round(w * SEVERITY.get(self.props.get("severity", ""), 1.0), 4)

    def as_dict(self):
        return {"id": self.id, "head": self.head, "relation": self.relation, "tail": self.tail,
                "provenance": self.provenance, "doc_id": self.doc_id, "weight": self.weight, "props": self.props}


_SENT = re.compile(r"(?<=[.!?])\s+|\n")
_SEV = re.compile(r"severity:\s*(\w+)", re.I)
_STRENGTH = re.compile(r"\((strong|moderate|weak) inhibition\)", re.I)


def _pair_rel(a: Entity, b: Entity, between: str, sent: str) -> tuple[str, str, str, dict] | None:
    s, bt = sent.lower(), between.lower()
    ta, tb = a.type, b.type
    if ta == "Drug" and tb == "Enzyme":
        if "inhibit" in bt: return a.id, "INHIBITS", b.id, {"strength": (_STRENGTH.search(sent) or [None, ""])[1].lower()}
        if "induc" in bt: return a.id, "INDUCES", b.id, {}
        if "metaboli" in bt: return a.id, "METABOLIZED_BY", b.id, {}
    if ta == "Drug" and tb == "Condition":
        if "contraindicated" in bt: return a.id, "CONTRAINDICATED_IN", b.id, {}
        if "dose" in bt or "renal" in bt: return a.id, "REQUIRES_DOSE_ADJUSTMENT_IN", b.id, {}
        if "indicated" in bt or "treats" in bt: return a.id, "INDICATED_FOR", b.id, {}
        if "risk" in bt and not re.search(r"interact|co-?administ|combin|concomitant", s):
            return a.id, "INCREASES_RISK_OF", b.id, {}
    if ta == "Drug" and tb == "Policy":
        if "prior authorization" in bt:
            m = re.search(r"(?:when|for more than|longer than)\s+(.*?)(?:\.|$)", sent, re.I)
            return a.id, "REQUIRES_PRIOR_AUTH", b.id, {"condition": m.group(0)} if m else {}
        if "governed by" in bt or "monitor" in bt or " under " in bt:
            return a.id, "GOVERNED_BY", b.id, {}
    if ta == "Drug" and tb == "Procedure" and "monitor" in bt:
        return a.id, "REQUIRES_MONITORING", b.id, {}
    if ta == "Drug" and tb == "Drug" and re.search(r"interact|co-?administ|combin|concomitant", s):
        sev = (_SEV.search(sent) or [None, ""])[1].lower()
        return a.id, "INTERACTS_WITH", b.id, {"severity": sev}
    if ta in ("Policy", "Procedure", "Condition", "Concept") and tb == "Policy" and ("governed by" in bt or " under " in bt):
        return a.id, "GOVERNED_BY", b.id, {}
    return None


def _table_triples(chunk: Chunk, lines: list[str], res) -> list[Triple]:
    out, header = [], None
    for ln in lines:
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if header is None:
            header = [c.lower() for c in cells]; continue
        if set("".join(cells)) <= set("-: "):
            continue
        row = dict(zip(header, cells))
        d, p = res.resolve(row.get("drug", "")), res.resolve(row.get("policy", ""))
        if d and p:
            yes = row.get("prior authorization", "").lower().startswith("y")
            props = {"tier": row.get("tier", "")}
            out.append(Triple(d.id, "REQUIRES_PRIOR_AUTH" if yes else "NO_PRIOR_AUTH", p.id, chunk.id, chunk.doc_id, props))
    return out


def extract_triples(chunk: Chunk) -> list[Triple]:
    res = get_resolver()
    body = chunk.text.split("\n", 1)[1] if chunk.text.startswith("[") else chunk.text
    triples, table_lines = [], []
    for line in body.splitlines():
        if line.lstrip().startswith("|"):
            table_lines.append(line); continue
        for sent in _SENT.split(line):
            ms = res.find_mentions(sent)
            if len(ms) < 2: continue
            # outcome entity for interactions ("increases risk of X")
            for (s1, e1, a), (s2, e2, b) in zip(ms, ms[1:]):
                if a.id == b.id: continue
                r = _pair_rel(a, b, sent[e1:s2], sent)
                if not r: continue
                h, rel, t, props = r
                if rel == "INTERACTS_WITH":
                    tail_conds = [m for m in ms if m[2].type == "Condition"]
                    if tail_conds: props["outcome"] = tail_conds[-1][2].name
                triples.append(Triple(h, rel, t, chunk.id, chunk.doc_id, props))
    triples += _table_triples(chunk, table_lines, res)
    # dedupe within chunk
    seen, uniq = set(), []
    for t in triples:
        if t.id not in seen:
            seen.add(t.id); uniq.append(t)
    return uniq


def extract_triples_llm(chunk: Chunk, temperature: float):  # pragma: no cover - optional hook
    raise NotImplementedError("Plug a LangChain chat model with temperature=HP.extraction_temperature (0.1) here.")
