"""HIPAA/DISHA PHI redaction. Used at ingestion, on user input, and on model output."""
from __future__ import annotations
import re

_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("AADHAAR", re.compile(r"\b\d{4}\s\d{4}\s\d{4}\b")),
    ("ABHA", re.compile(r"\b\d{2}-\d{4}-\d{4}-\d{4}\b")),
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")),
    ("PHONE", re.compile(r"(?<!\w)(?:\+?\d{1,2}[\s-])?\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}\b")),
    ("DOB", re.compile(r"\b(?:DOB|date of birth)[:\s]*\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b|\b\d{2}/\d{2}/(?:19|20)\d{2}\b", re.I)),
    ("MRN", re.compile(r"\b(?:MRN|medical record (?:number|no\.?))[:#\s]*\d{5,}\b", re.I)),
    ("IP", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")),
    ("NAME", re.compile(r"\b(?:patient|pt\.?|mr\.?|mrs\.?|ms\.?)\s+(?:[A-Z][a-z]+)(?:\s+[A-Z]\.?)?(?:\s+[A-Z][a-z]+)\b")),
]


def redact(text: str) -> tuple[str, dict[str, int]]:
    counts: dict[str, int] = {}
    for label, pat in _PATTERNS:
        text, n = pat.subn(f"[REDACTED_{label}]", text)
        if n:
            counts[label] = n
    return text, counts


def contains_phi(text: str) -> bool:
    return any(p.search(text) for _, p in _PATTERNS)
