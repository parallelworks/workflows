#!/usr/bin/env python3
"""Run this worker's share of the study, a few cases at a time on the node's cores.

A unit is one case (sampled assumptions) in one scenario: an ordinary day, and the same day with
a game on each road network, before and after the game. What is already done is skipped, so a
worker started again on the same study (run_batch.py by hand) continues where it stopped."""
import argparse, glob, json, os, re, shutil, sys, time, traceback
from concurrent.futures import ProcessPoolExecutor, as_completed

import numpy as np

MODELS = {}


def read_params(path):
    import common as C
    p = {k: v["default"] for k, v in C.CFG["parameters"].items()}
    for line in open(path):
        w = line.split()
        if len(w) >= 2:
            if w[1] not in p:
                raise SystemExit(f"::error::unknown assumption '{w[1]}' in {path}; known: {', '.join(p)}")
            p[w[1]] = float(w[0])
    return p


def units(study, scenarios):
    cases = sorted(glob.glob(f"{study}/cases/case_*"), key=lambda d: int(d.rsplit("_", 1)[1]))
    return [(d, s) for d in cases for s in scenarios]


def model(net, name):
    import simulate
    if name not in MODELS:
        MODELS[name] = simulate.Model(net, name)
    return MODELS[name]


def run_unit(job):
    """One case in one scenario: the ordinary day once, the game day on each road network."""
    case_dir, scenario, roads, net, seed, scratch = job
    import common as C
    import metrics
    import simulate
    j = int(case_dir.rsplit("_", 1)[1])
    roads = [r for r in roads if not os.path.exists(f"{case_dir}/{scenario}.{r}.json")]
    if not roads:
        return j, scenario, 0.0, "done before"
    t = time.time()
    case = read_params(f"{case_dir}/params.in")
    sc = C.CFG["scenarios"][scenario]
    work = f"{scratch}/{j}.{scenario}.{os.getpid()}"
    today = model(net, "existing")
    try:
        base = {p: simulate.run_phase(today, sc, case, p, False, seed + j, f"{work}/base") for p in ("arrival", "departure")}
        for r in roads:
            m, t1 = model(net, r), time.time()
            res, road = {"case": j, "scenario": scenario, "roads": r, "params": case, "seed": seed + j}, {}
            for p in ("arrival", "departure"):
                day = base[p] if m is today else onto(today.g, m.g, base[p])
                res[p], v = metrics.pair(m.g, sc, p, day, simulate.run_phase(m, sc, case, p, True, seed + j, f"{work}/{r}"))
                road.update({f"{p}_{k}": x for k, x in v.items()})
            out = f"{case_dir}/{scenario}.{r}"
            np.savez_compressed(f"{out}.tmp.npz", ids=np.array(m.g.ids), **road)
            os.replace(f"{out}.tmp.npz", f"{out}.npz")
            res["seconds"] = round(time.time() - t1)
            with open(f"{out}.json.tmp", "w") as f:
                json.dump(res, f)
            os.replace(f"{out}.json.tmp", f"{out}.json")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return j, scenario, time.time() - t, "ok"


def onto(g0, g1, d):
    """An ordinary day simulated on today's roads, in the order of the other network's roads."""
    pick = np.array([g0.ix.get(e, -1) for e in g1.ids])
    out = dict(d)
    for k, v in d.items():
        if isinstance(v, np.ndarray) and v.ndim == 2 and len(v) == g0.n:
            out[k] = np.where((pick >= 0)[:, None], v[pick], 0)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--study", required=True)
    ap.add_argument("--net", required=True)
    ap.add_argument("--scenarios", required=True)
    ap.add_argument("--roads", required=True)
    ap.add_argument("--worker", type=int, default=1)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--procs", type=int, default=0)
    ap.add_argument("--seed", type=int, default=1000)
    ap.add_argument("--check", action="store_true", help="validate the inputs and stop")
    a = ap.parse_args()
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import common as C
    scen = [s for s in re.split(r"[\s,]+", a.scenarios) if s]
    roads = [s for s in re.split(r"[\s,]+", a.roads) if s]
    bad = [s for s in scen if s not in C.CFG["scenarios"]] + [r for r in roads if r not in ("existing", "ramps")]
    if bad or not scen or not roads:
        sys.exit(f"::error::unknown scenario or road network: {' '.join(bad) or '(none given)'}; "
                 f"scenarios are {', '.join(C.CFG['scenarios'])}; networks are existing, ramps")
    todo = units(a.study, scen)
    for d in {d for d, _ in todo}:
        read_params(f"{d}/params.in")
    if a.check:
        print(f"{len(todo) * len(roads)} runs: {len(todo) // len(scen)} cases x {len(scen)} scenarios x {len(roads)} road networks")
        return
    mine = todo[a.worker - 1::a.workers]
    cpus = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 2)
    try:
        sib = open("/sys/devices/system/cpu/cpu0/topology/thread_siblings_list").read().strip()
        threads = sum(int(b) - int(a) + 1 if b else 1 for a, _, b in (x.partition("-") for x in sib.split(",")))
    except (OSError, ValueError):
        threads = 1
    procs = a.procs or max(1, cpus // threads)
    scratch = os.environ.get("TRAFFIC_SCRATCH") or f"{a.study}/scratch"
    os.makedirs(scratch, exist_ok=True)
    print(f"worker {a.worker}/{a.workers}: {len(mine)} cases x games, {procs} at a time on {os.uname().nodename}", flush=True)
    failed = 0
    with ProcessPoolExecutor(procs, max_tasks_per_child=None) as ex:
        fs = {ex.submit(run_unit, (d, s, roads, a.net, a.seed, scratch)): (d, s) for d, s in mine}
        for k, f in enumerate(as_completed(fs), 1):
            d, s = fs[f]
            try:
                j, name, sec, what = f.result()
                print(f"[{k}/{len(mine)}] case {j} {name}: {what}, {sec:.0f} s", flush=True)
            except Exception:
                failed += 1
                print(f"[{k}/{len(mine)}] {os.path.basename(d)} {s} FAILED\n{traceback.format_exc()}", flush=True)
    if failed == len(mine) and mine:
        sys.exit(f"::error::all {failed} cases of worker {a.worker} failed")
    if failed:
        print(f"::warning::{failed} of {len(mine)} cases failed on worker {a.worker}")


if __name__ == "__main__":
    main()
