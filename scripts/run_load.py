"""Python stand-in for the k6 stress test (identical stages / query mix / thresholds) used when k6 is not installed.
Results are labelled `python-asyncio-harness` — they are NOT k6 or JMeter output.
Usage: python scripts/run_load.py [--base http://localhost:8000] [--scale 1.0]"""
import argparse, asyncio, json, pathlib, random, time, html
import httpx
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
STAGES = [(30, 50), (45, 500), (60, 1000), (30, 1000), (30, 0)]      # (seconds, target VUs) == k6_stress_test.js


async def main(base, scale):
    pool = json.loads((ROOT / "tests/load/queries.json").read_text())
    stages = [(max(3, int(d * scale)), t) for d, t in STAGES]
    res, timeline, events_seen = [], [], set()
    async with httpx.AsyncClient(base_url=base, timeout=30, limits=httpx.Limits(max_connections=1200, max_keepalive_connections=1200)) as cl:
        await cl.post("/admin/reset")
        stop = asyncio.Event()

        async def vu(i):
            while not stop.is_set() and i < state["target"]:
                q = random.choice(pool[:16]) if random.random() < 0.3 else random.choice(pool)
                t0 = time.perf_counter()
                try:
                    r = await cl.post("/query", json={"query": q["q"], "tenant_id": q["tenant"]})
                    ms = (time.perf_counter() - t0) * 1000
                    j = r.json() if r.status_code == 200 else {}
                    res.append((time.time(), ms, r.status_code, bool(j.get("cache_hit")), j.get("sre_mode", ""), j.get("max_hops")))
                except Exception:
                    res.append((time.time(), (time.perf_counter() - t0) * 1000, 0, False, "", None))
                await asyncio.sleep(0.2 + random.random() * 0.6)

        state = {"target": 0}
        vus: dict[int, asyncio.Task] = {}

        async def poll():
            while not stop.is_set():
                try:
                    s = (await cl.get("/sre")).json()
                    sn = s["snapshot"]
                    timeline.append({"t": time.time(), "mode": sn["mode"], "p95": sn["p95_ms"], "max_hops": sn["max_hops"], "inflight": sn["inflight"], "vus": state["target"]})
                    for e in s["events"]:
                        events_seen.add((e["kind"], round(e["ts"], 1)))
                except Exception:
                    pass
                await asyncio.sleep(2)

        poller = asyncio.create_task(poll())
        t_start, prev = time.time(), 0
        for dur, tgt in stages:
            t0 = time.time()
            while time.time() - t0 < dur:
                frac = (time.time() - t0) / dur
                state["target"] = int(prev + (tgt - prev) * frac)
                for i in range(state["target"]):
                    if i not in vus or vus[i].done():
                        vus[i] = asyncio.create_task(vu(i))
                await asyncio.sleep(0.5)
            prev = tgt
        state["target"] = 0
        await asyncio.sleep(1)
        stop.set(); poller.cancel()
        await asyncio.gather(*vus.values(), return_exceptions=True)
        kp = (await cl.get("/kpis")).json()
        sre = (await cl.get("/sre")).json()
    a = np.array([r[1] for r in res]); ok = [r for r in res if r[2] == 200]
    hit = np.array([r[1] for r in ok if r[3]]); miss = np.array([r[1] for r in ok if not r[3]])
    err = sum(1 for r in res if r[2] != 200) / max(1, len(res))
    modes = {}
    for r in ok: modes[r[4]] = modes.get(r[4], 0) + 1
    p = lambda x, q: round(float(np.percentile(x, q)), 1) if len(x) else None
    rep = {"tool": "python-asyncio-harness (k6-equivalent stages; NOT k6/JMeter)", "base": base, "stages": stages, "duration_s": round(time.time() - t_start, 1),
           "requests": len(res), "rps_avg": round(len(res) / (time.time() - t_start), 1), "error_rate": round(err, 4),
           "p50_ms": p(a, 50), "p95_ms": p(a, 95), "p99_ms": p(a, 99), "max_ms": round(float(a.max()), 1),
           "p95_cache_hit_ms": p(hit, 95), "p95_cache_miss_ms": p(miss, 95), "cache_hit_share": round(len(hit) / max(1, len(ok)), 3),
           "responses_by_sre_mode": modes, "sre_events": sorted({e[0] for e in events_seen}), "sre_final": sre["snapshot"], "cosmos": sre["cosmos"],
           "server_kpis_live": kp["live"], "cache": kp["cache"],
           "thresholds": {"p95_lt_2500": p(a, 95) is not None and p(a, 95) < 2500, "error_lt_1pct": err < 0.01,
                          "cache_hit_p95_lt_400": (p(hit, 95) or 0) < 400,
                          "sre_activated": any(m != "normal" for m in modes) or any("mode_" in e[0] for e in events_seen)},
           "timeline": timeline[::2]}
    out = ROOT / "tests/load/results"; out.mkdir(exist_ok=True)
    (out / "python_load_report.json").write_text(json.dumps(rep, indent=1))
    rows = "".join(f"<tr><td>{html.escape(k)}</td><td>{html.escape(json.dumps(v))}</td></tr>" for k, v in rep.items() if k != "timeline")
    tl = "".join(f"<tr><td>{int(t['t']-t_start)}s</td><td>{t['vus']}</td><td>{t['mode']}</td><td>{t['p95']}</td><td>{t['max_hops']}</td><td>{t['inflight']}</td></tr>" for t in rep["timeline"])
    (out / "python_load_report.html").write_text(f"<html><body style='font:14px sans-serif'><h2>Load test (python harness)</h2><table border=1 cellpadding=4>{rows}</table><h3>SRE timeline</h3><table border=1 cellpadding=4><tr><th>t</th><th>VUs</th><th>mode</th><th>P95</th><th>max_hops</th><th>inflight</th></tr>{tl}</table></body></html>")
    print(json.dumps({k: v for k, v in rep.items() if k != "timeline"}, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--base", default="http://localhost:8000"); ap.add_argument("--scale", type=float, default=1.0)
    a = ap.parse_args(); asyncio.run(main(a.base, a.scale))
