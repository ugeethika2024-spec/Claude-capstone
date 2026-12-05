"""Step 4: dense embeddings (BAAI/bge-base-en-v1.5). Offline-first (cached HF weights)."""
from __future__ import annotations
import os, threading
from functools import lru_cache
import numpy as np
from ..config import HP

QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
_model, _lock = None, threading.RLock()


def _get():
    global _model
    if _model is None:
        with _lock:
            if _model is None:
                os.environ.setdefault("HF_HUB_OFFLINE", "1")
                from sentence_transformers import SentenceTransformer
                try:
                    _model = SentenceTransformer(HP.embedding_model, device="cpu")
                except Exception:
                    os.environ.pop("HF_HUB_OFFLINE", None)
                    _model = SentenceTransformer(HP.embedding_model, device="cpu")
    return _model


def embed_docs(texts: list[str]) -> np.ndarray:
    with _lock:
        return np.asarray(_get().encode(texts, batch_size=32, normalize_embeddings=True, show_progress_bar=False), dtype=np.float32)


@lru_cache(maxsize=4096)
def _embed_query_cached(q: str) -> bytes:
    with _lock:
        v = _get().encode([QUERY_PREFIX + q], normalize_embeddings=True, show_progress_bar=False)[0]
    return np.asarray(v, dtype=np.float32).tobytes()


def embed_query(q: str) -> np.ndarray:
    return np.frombuffer(_embed_query_cached(q), dtype=np.float32)
