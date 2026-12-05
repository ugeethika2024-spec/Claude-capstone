"""Blob storage interface. LocalBlobStore stands in for Azure Blob Storage."""
from __future__ import annotations
from pathlib import Path
from typing import Protocol
from ..config import DATA


class BlobStore(Protocol):
    def put(self, container: str, name: str, data: bytes) -> str: ...
    def get(self, container: str, name: str) -> bytes: ...
    def list(self, container: str, prefix: str = "") -> list[str]: ...


class LocalBlobStore:
    def __init__(self, root: Path | None = None):
        self.root = Path(root or DATA / "blob")
        self.root.mkdir(parents=True, exist_ok=True)

    def _p(self, container: str, name: str) -> Path:
        p = (self.root / container / name).resolve()
        if not str(p).startswith(str(self.root.resolve())):
            raise ValueError("path traversal blocked")
        return p

    def put(self, container, name, data: bytes) -> str:
        p = self._p(container, name)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return f"local://{container}/{name}"

    def get(self, container, name) -> bytes:
        return self._p(container, name).read_bytes()

    def list(self, container, prefix="") -> list[str]:
        base = self.root / container
        if not base.exists():
            return []
        return sorted(str(p.relative_to(base)) for p in base.rglob("*")
                      if p.is_file() and str(p.relative_to(base)).startswith(prefix))
