"""Step 1: load clinical PDFs, DOCX SOPs, markdown/text and FHIR JSON into normalized Documents."""
from __future__ import annotations
import json, re
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Document:
    doc_id: str
    source: str
    text: str            # markdown-ish text with '#'/'##' headers and '|' tables
    kind: str            # md | txt | docx | pdf | fhir
    structured: list[dict] | None = None   # FHIR-derived pre-structured facts


_DOCID_RE = re.compile(r"\((DOC-[A-Z0-9-]+)\)|\b(DOC-[A-Z0-9-]+)\b")


def _doc_id(path: Path, text: str) -> str:
    m = _DOCID_RE.search(text[:600])
    return (m.group(1) or m.group(2)) if m else path.stem.upper()


def _docx(path: Path) -> str:
    import docx
    d = docx.Document(str(path))
    out = []
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    for el in d.element.body.iterchildren():
        if el.tag.endswith("}p"):
            p = Paragraph(el, d)
            if not p.text.strip():
                continue
            if p.style.name.startswith("Heading 1") or p.style.name == "Title":
                out.append(f"# {p.text}")
            elif p.style.name.startswith("Heading"):
                out.append(f"## {p.text}")
            else:
                out.append(p.text)
        elif el.tag.endswith("}tbl"):
            t = Table(el, d)
            for i, row in enumerate(t.rows):
                out.append("| " + " | ".join(c.text.strip() for c in row.cells) + " |")
                if i == 0:
                    out.append("|" + "---|" * len(row.cells))
    return "\n".join(out)


def _pdf(path: Path) -> str:
    from pypdf import PdfReader
    return "\n".join((pg.extract_text() or "") for pg in PdfReader(str(path)).pages)


def _fhir(path: Path) -> tuple[str, list[dict]]:
    """Flatten FHIR MedicationKnowledge into sentences the extractor understands + keep structured facts."""
    data = json.loads(path.read_text())
    lines, facts = ["# FHIR MedicationKnowledge Bundle", "## Section 1. Medication Knowledge"], []
    for e in data.get("entry", []):
        r = e["resource"]
        name = r["code"]["coding"][0]["display"]
        for rel in r.get("relatedMedicationKnowledge", []):
            lines.append(f"Co-administration of {name} with {rel['reference']} is a {rel.get('severity','')} interaction "
                         f"(severity: {rel.get('severity','')}) that increases risk of {rel.get('outcome','')}.")
        for ind in r.get("indicationGuideline", []):
            lines.append(f"{name} is indicated for {ind['condition']}.")
        for mon in r.get("monitoringProgram", []):
            lines.append(f"{name} requires monitoring with {mon['type']}.")
        facts.append({"resource_id": r["id"], "rxnorm": r["code"]["coding"][0]["code"]})
    return "\n".join(lines), facts


def load_path(path: Path) -> Document:
    suf = path.suffix.lower()
    structured = None
    if suf == ".docx":
        text, kind = _docx(path), "docx"
    elif suf == ".pdf":
        text, kind = _pdf(path), "pdf"
    elif suf == ".json":
        text, structured = _fhir(path)
        kind = "fhir"
        raw = json.loads(path.read_text())
        return Document(raw.get("id") or path.stem.upper(), path.name, text, kind, structured)
    else:
        text, kind = path.read_text(encoding="utf-8"), ("md" if suf == ".md" else "txt")
    return Document(_doc_id(path, text), path.name, text, kind, structured)


def load_dir(*dirs: Path) -> list[Document]:
    docs = []
    for d in dirs:
        for p in sorted(Path(d).glob("*")):
            if p.suffix.lower() in {".md", ".txt", ".docx", ".pdf", ".json"}:
                docs.append(load_path(p))
    return docs
