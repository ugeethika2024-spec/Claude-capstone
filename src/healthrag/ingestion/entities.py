"""Step 3: canonical medical entity resolution (brand/generic/ICD-10/RxNorm/CPT -> one node id)."""
from __future__ import annotations
import json, re
from dataclasses import dataclass
from functools import lru_cache
from ..config import DATA


@dataclass(frozen=True)
class Entity:
    id: str
    name: str
    type: str            # Drug | Condition | Enzyme | Policy | Procedure
    codes: tuple = ()
    aliases: tuple = ()
    meta: tuple = ()

    @property
    def description(self) -> str:
        c = f" ({', '.join(self.codes)})" if self.codes else ""
        extra = dict(self.meta).get("class")
        return f"{self.type} {self.name}{c}" + (f", class: {extra}" if extra else "") + \
               (f". Also known as {', '.join(a for a in self.aliases if a != self.name.lower())}." if len(self.aliases) > 1 else ".")


_TYPE_KEYS = {"drugs": "Drug", "conditions": "Condition", "enzymes": "Enzyme", "policies": "Policy", "procedures": "Procedure", "concepts": "Concept"}


@lru_cache(maxsize=1)
def load_ontology() -> dict:
    return json.loads((DATA / "ontology" / "terminology.json").read_text())


class Resolver:
    def __init__(self):
        self.entities: dict[str, Entity] = {}
        self._alias: dict[str, str] = {}
        for key, typ in _TYPE_KEYS.items():
            for e in load_ontology()[key]:
                codes = tuple(v for k, v in e.items() if k in ("rxnorm", "icd10", "cpt"))
                ent = Entity(e["id"], e["name"], typ, codes, tuple(a.lower() for a in e["aliases"]),
                             tuple((k, v) for k, v in e.items() if k == "class"))
                self.entities[ent.id] = ent
                for a in set(ent.aliases) | {ent.name.lower(), ent.id.lower(), *[c.lower() for c in codes]}:
                    self._alias[a] = ent.id
        # longest alias first so "ckd stage 4" wins over "ckd"
        self._pat = re.compile(r"(?<![\w.])(" + "|".join(re.escape(a) for a in sorted(self._alias, key=len, reverse=True)) + r")(?![\w])", re.I)

    def resolve(self, term: str) -> Entity | None:
        return self.entities.get(self._alias.get(term.strip().lower(), ""))

    def find_mentions(self, text: str) -> list[tuple[int, int, Entity]]:
        out = []
        for m in self._pat.finditer(text):
            eid = self._alias[m.group(1).lower()]
            out.append((m.start(), m.end(), self.entities[eid]))
        return out

    def entities_in(self, text: str) -> list[Entity]:
        seen, res = set(), []
        for _, _, e in self.find_mentions(text):
            if e.id not in seen:
                seen.add(e.id)
                res.append(e)
        return res


_R = None


def get_resolver() -> Resolver:
    global _R
    if _R is None:
        _R = Resolver()
    return _R
