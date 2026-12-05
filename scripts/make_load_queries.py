"""Build the shared query pool (k6 / JMeter / python harness): 30% popular repeats (cache hits), 70% unique multi-hop combos."""
import json, itertools, random, pathlib
ROOT = pathlib.Path(__file__).resolve().parents[1]
onto = json.loads((ROOT / "data/ontology/terminology.json").read_text())
drugs = [d["name"] for d in onto["drugs"]]; brands = {d["name"]: d["aliases"][0] for d in onto["drugs"]}
gold = json.loads((ROOT / "tests/eval/gold.json").read_text())
random.seed(7)
pool = [{"tenant": g["tenant"], "q": g["q"]} for g in gold]
combos = list(itertools.permutations(drugs, 2)); random.shuffle(combos)
for a, b in combos[:260]:
    t = random.choice(["hosp_alpha", "hosp_beta"])
    pool.append({"tenant": t, "q": f"Does {brands[a].title()} interact with {b}, and does {a} need prior authorization for a patient with CKD stage 4?"})
(ROOT / "tests/load").mkdir(exist_ok=True)
(ROOT / "tests/load/queries.json").write_text(json.dumps(pool, indent=0))
(ROOT / "tests/load/queries.csv").write_text("tenant|q\n" + "\n".join(f"{p['tenant']}|{p['q']}" for p in pool) + "\n")
print(len(pool), "queries")
