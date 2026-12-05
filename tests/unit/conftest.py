import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "src"))
import os
os.environ["HEALTHRAG_LLM"] = "offline"   # deterministic, no network/cost in unit tests
