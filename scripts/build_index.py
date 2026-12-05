import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
from healthrag.index.build import build_all
if __name__ == "__main__":
    build_all()
