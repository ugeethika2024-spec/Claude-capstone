"""Step 2: entity-aware semantic chunking (500 tokens / 50 overlap), header-preserving, tables kept atomic."""
from __future__ import annotations
import hashlib, re
from dataclasses import dataclass, field
from ..config import HP
from .loaders import Document
from .tokenizer import count_tokens, encode, decode
from .entities import get_resolver


@dataclass
class Chunk:
    id: str
    doc_id: str
    section: str
    text: str
    tokens: int
    entity_ids: list[str] = field(default_factory=list)   # chunk -> entities
    index: int = 0


def _sections(text: str) -> list[tuple[str, list[str]]]:
    """Split into (header_path, blocks). A block is a paragraph/sentence group or an entire table."""
    secs, title, cur_h, cur = [], "", "", []
    for line in text.splitlines():
        if line.startswith("# "):
            title = line[2:].strip(); cur_h = title
            if cur: secs.append((cur_h, cur)); cur = []
        elif line.startswith("## "):
            if cur: secs.append((cur_h, cur))
            cur_h, cur = f"{title} > {line[3:].strip()}", []
        elif line.strip():
            cur.append(line)
    if cur:
        secs.append((cur_h, cur))
    return secs


def _blocks(lines: list[str]) -> list[str]:
    blocks, table = [], []
    for ln in lines:
        if ln.lstrip().startswith("|"):
            table.append(ln)
        else:
            if table: blocks.append("\n".join(table)); table = []
            blocks.append(ln)
    if table:
        blocks.append("\n".join(table))
    return blocks


def chunk_document(doc: Document, size: int | None = None, overlap: int | None = None) -> list[Chunk]:
    size, overlap = size or HP.chunk_size, HP.chunk_overlap if overlap is None else overlap
    res, out, n = get_resolver(), [], 0
    for header, lines in _sections(doc.text):
        head_tok = count_tokens(header + "\n")
        budget = max(50, size - head_tok)
        windows, cur, cur_t = [], [], 0
        for b in _blocks(lines):
            bt = count_tokens(b)
            if bt > budget:                      # oversized block: token-window split with overlap
                if cur: windows.append(cur); cur, cur_t = [], 0
                ids = encode(b)
                step = max(1, budget - overlap)
                for i in range(0, len(ids), step):
                    windows.append([decode(ids[i:i + budget])])
                    if i + budget >= len(ids): break
                continue
            if cur_t + bt > budget and cur:
                windows.append(cur)
                # overlap: carry trailing blocks up to `overlap` tokens (never split a table)
                carry, ct = [], 0
                for p in reversed(cur):
                    pt = count_tokens(p)
                    if ct + pt > overlap: break
                    carry.insert(0, p); ct += pt
                cur, cur_t = carry, ct
            cur.append(b); cur_t += bt
        if cur:
            windows.append(cur)
        for w in windows:
            body = "\n".join(w)
            text = f"[{header}]\n{body}" if header else body
            cid = f"{doc.doc_id}#c{n:03d}"
            out.append(Chunk(cid, doc.doc_id, header, text, count_tokens(text),
                             [e.id for e in res.entities_in(body)], n))
            n += 1
    return out
