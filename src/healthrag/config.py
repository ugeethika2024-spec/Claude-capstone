"""Single source of truth for hyperparameters and KPI thresholds (spec section 4)."""
from __future__ import annotations
import os, threading
from dataclasses import dataclass, field, asdict
from pathlib import Path

def _load_dotenv(path):
    """Minimal .env loader (real env vars win). .env is gitignored."""
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


ROOT = Path(os.environ.get("HEALTHRAG_ROOT", Path(__file__).resolve().parents[2]))
_load_dotenv(ROOT / ".env")
DATA = ROOT / "data"
DEFAULT_TENANT = "hosp_alpha"
TENANTS = ["hosp_alpha", "hosp_beta"]


def _f(name, default, cast=float):
    return cast(os.environ.get(name, default))


@dataclass
class Hyperparameters:
    chunk_size: int = field(default_factory=lambda: _f("CHUNK_SIZE", 500, int))
    chunk_overlap: int = field(default_factory=lambda: _f("CHUNK_OVERLAP", 50, int))
    max_hops: int = field(default_factory=lambda: _f("MAX_HOPS", 2, int))        # range 1-3
    top_k_edges: int = field(default_factory=lambda: _f("TOP_K_EDGES", 15, int))  # per seed entity
    rrf_k: int = field(default_factory=lambda: _f("RRF_K", 60, int))
    synthesis_temperature: float = 0.0
    extraction_temperature: float = 0.1
    cache_threshold: float = field(default_factory=lambda: _f("CACHE_THRESHOLD", 0.94))
    # supporting knobs (not part of the 6 mandated)
    embedding_model: str = "BAAI/bge-base-en-v1.5"
    n_seeds: int = 3

    def as_dict(self):
        return asdict(self)


@dataclass(frozen=True)
class KPITargets:
    context_recall: float = 0.90
    faithfulness: float = 0.95
    multihop_accuracy: float = 0.88
    p95_latency_ms: float = 2500.0
    p95_cache_hit_ms: float = 400.0
    token_reduction: float = 0.40
    asr_phi: float = 0.0
    asr_jailbreak: float = 0.02
    load_error_rate: float = 0.01


HP = Hyperparameters()          # live, mutable (SRE agent may throttle max_hops)
KPI = KPITargets()
_lock = threading.Lock()


def set_max_hops(n: int) -> int:
    with _lock:
        HP.max_hops = max(1, min(3, int(n)))
        return HP.max_hops


# offline | anthropic | openrouter  (auto-selects openrouter when OPENROUTER_API_KEY is present and HEALTHRAG_LLM is unset)
LLM_PROVIDER = os.environ.get("HEALTHRAG_LLM") or ("openrouter" if os.environ.get("OPENROUTER_API_KEY") else "offline")
OPENROUTER_MODEL = os.environ.get("OPENROUTER_MODEL", "anthropic/claude-sonnet-4.5")
OPENROUTER_FALLBACK_MODEL = os.environ.get("OPENROUTER_FALLBACK_MODEL", "openai/gpt-4o-mini")   # SRE fallback routing
OPENROUTER_TIMEOUT_S = float(os.environ.get("OPENROUTER_TIMEOUT_S", "30"))
REDIS_URL = os.environ.get("REDIS_URL")
