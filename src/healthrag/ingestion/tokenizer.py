"""Sub-word tokenization for strict context budgeting (tiktoken cl100k_base)."""
from __future__ import annotations
from functools import lru_cache
import tiktoken


@lru_cache(maxsize=1)
def _enc():
    return tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str) -> int:
    return len(_enc().encode(text, disallowed_special=()))


def encode(text: str) -> list[int]:
    return _enc().encode(text, disallowed_special=())


def decode(ids: list[int]) -> str:
    return _enc().decode(ids)
