#!/usr/bin/env python3
"""Run cases of the study, every simulation on a core of its own.

A case is one draw of the assumptions. For each game it simulates the ordinary day, and the same
day with the game on each road network, before and after the game: 2 + 2 x networks simulations
per game. They do not depend on each other, so they run side by side, longest first, and a case
takes about as long as its slowest simulation. A run (one game on one road network) is written as
soon as its four simulations are done; runs already written are skipped, so a case started again
continues where it stopped."""
import argparse, glob, json, os, pickle, re, shutil, sys, time, traceback
from concurrent.futures import ProcessPoolExecutor, as_completed

import numpy as np

MODELS = {}
PHASES = ("arrival", "departure")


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


def number(case_dir):
    return int(case_dir.rsplit("_", 1)[1])


def all_cases(study):
    return sorted(glob.glob(f"{study}/cases/case_*"), key=number)


def model(net, name):
    import simulate
    if name not in MODELS:
        MODELS[name] = simulate.Model(net, name)
    return MODELS[name]


def simulate_one(job):
    """One simulation (roads None: the ordinary day); its measures go to a file in scratch."""
    case_dir, scenario, roads, phase, net, seed, scratch = job
    import common as C
    import simulate
    j, t = number(case_dir), time.time()
    tag = f"{j}.{scenario}.{roads or 'ordinary'}.{phase}"
    work = f"{scratch}/{tag}"
    try:
        d = simulate.run_phase(model(net, roads or "existing"), C.CFG["scenarios"][scenario],
                               read_params(f"{case_dir}/params.in"), phase, roads is not None, seed + j, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    out = f"{scratch}/{tag}.pkl"
    with open(f"{out}.tmp", "wb") as f:
        pickle.dump(d, f, protocol=5)
    os.replace(f"{out}.tmp", out)
    return out, time.time() - t


def write_run(case_dir, scenario, roads, net, seed, sims, seconds, slot=0):
    """Pairs the game day with the ordinary day and writes <scenario>.<roads>.json and .npz."""
    import common as C
    import graph
    import metrics
    graphs = MODELS.setdefault("graphs", {})
    for r in {"existing", roads}:
        if r not in graphs:
            graphs[r] = graph.load(net, r)
    today, g = graphs["existing"], graphs[roads]
    sc = C.CFG["scenarios"][scenario]
    j = number(case_dir)
    res = {"case": j, "scenario": scenario, "roads": roads, "params": read_params(f"{case_dir}/params.in"),
           "seed": seed + j}
    road = {}
    for p in PHASES:
        base = pickle.load(open(sims[(case_dir, scenario, None, p)], "rb"))
        day = base if roads == "existing" else onto(today, g, base)
        game = pickle.load(open(sims[(case_dir, scenario, roads, p)], "rb"))
        res[p], v = metrics.pair(g, sc, p, day, game)
        road.update({f"{p}_{k}": x for k, x in v.items()})
    out = f"{case_dir}/{scenario}.{roads}"
    np.savez_compressed(f"{out}.tmp.npz", ids=np.array(g.ids), **road)
    os.replace(f"{out}.tmp.npz", f"{out}.npz")
    res["seconds"] = round(seconds)
    with open(f"{out}.json.tmp", "w") as f:
        json.dump(res, f)
    os.replace(f"{out}.json.tmp", f"{out}.json")
    try:
        explorer(case_dir, res, f"{out}.npz", net, slot)
    except Exception:
        # the pictures are extra: a run stands without them
        print(f"case {j} {scenario} on {roads} roads: no pictures\n{traceback.format_exc()}", flush=True)


def explorer(case_dir, res, npz, net, slot):
    """The run as a case of a Design Explorer study, under <study>/site/explorer: its assumptions
    (params.in), its results (results.out) and its pictures (images/). A game day is one case
    there: case numbers are 1000 x (game and road network) + the study's case number."""
    import collect
    import common as C
    import render
    atlas = MODELS.setdefault("atlas", {})
    if res["roads"] not in atlas:
        atlas[res["roads"]] = render.Atlas(json.load(open(f"{net}/edges.json"))[res["roads"]])
    d = f"{os.path.dirname(os.path.dirname(case_dir))}/site/explorer/case_{slot * 1000 + res['case']}"
    render.game_day(atlas[res["roads"]], res, np.load(npz), f"{d}/images")
    row = collect.flat(res)
    sc = C.CFG["scenarios"][res["scenario"]]
    lines = [f"{v:.6g} {k}" for k, v in res["params"].items()]
    lines += [f"{sc['kickoff']:.6g} kickoff_hour", f"{int(sc['dow'] == 1)} sunday", f"{int(res['roads'] == 'ramps')} new_ramps"]
    with open(f"{d}/params.in", "w") as f:
        f.write("\n".join(lines) + "\n")
    if not collect.ordinary_day_ok(row):
        open(f"{d}/exit_code", "w").write("1\n")
        return
    with open(f"{d}/results.out.tmp", "w") as f:
        f.write("".join(f"{row[k]:.6g} {name}\n" for k, name in collect.EXPLORER if row.get(k) is not None))
    os.replace(f"{d}/results.out.tmp", f"{d}/results.out")


def onto(g0, g1, d):
    """An ordinary day simulated on today's roads, in the order of the other network's roads."""
    pick = np.array([g0.ix.get(e, -1) for e in g1.ids])
    out = dict(d)
    for k, v in d.items():
        if isinstance(v, np.ndarray) and v.ndim == 2 and len(v) == g0.n:
            out[k] = np.where((pick >= 0)[:, None], v[pick], 0)
    return out


def physical_cores():
    if os.environ.get("SLURM_CPUS_PER_TASK"):
        return int(os.environ["SLURM_CPUS_PER_TASK"])
    if os.environ.get("NCPUS"):
        return int(os.environ["NCPUS"])
    cpus = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 2)
    try:
        sib = open("/sys/devices/system/cpu/cpu0/topology/thread_siblings_list").read().strip()
        threads = sum(int(b) - int(a) + 1 if b else 1 for a, _, b in (x.partition("-") for x in sib.split(",")))
    except (OSError, ValueError):
        threads = 1
    return max(1, cpus // threads)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--study", required=True)
    ap.add_argument("--net", required=True)
    ap.add_argument("--scenarios", required=True)
    ap.add_argument("--roads", required=True)
    ap.add_argument("--case", type=int, default=0, help="run this case only; 0 runs every case")
    ap.add_argument("--procs", type=int, default=0, help="simulations at a time; 0: one per core")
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
    cases = all_cases(a.study)
    for d in cases:
        read_params(f"{d}/params.in")
    per_case = len(scen) * len(PHASES) * (1 + len(roads))
    if a.check:
        print(f"{len(cases) * len(scen) * len(roads)} runs: {len(cases)} cases x {len(scen)} games x {len(roads)} road networks, "
              f"{per_case} simulations per case")
        return
    if a.case:
        cases = [d for d in cases if number(d) == a.case]
        if not cases:
            sys.exit(f"::error::no case {a.case} in {a.study}/cases")
    runs = [(d, s, r) for d in cases for s in scen for r in roads if not os.path.exists(f"{d}/{s}.{r}.json")]
    need = {(d, s, x, p) for d, s, r in runs for x in (None, r) for p in PHASES}
    # the arrivals take five times as long as the departures, the game days longer than the ordinary ones
    todo = sorted(need, key=lambda k: (k[3] != "arrival", k[2] is None, number(k[0])))
    procs = max(1, min(a.procs or physical_cores(), len(todo) or 1))
    scratch = os.environ.get("TRAFFIC_SCRATCH") or f"{a.study}/scratch/{os.getpid()}"
    os.makedirs(scratch, exist_ok=True)
    print(f"{len(cases)} case(s): {len(runs)} runs to make from {len(todo)} simulations, {procs} at a time "
          f"on {os.uname().nodename}"
          + (f" ({len(os.sched_getaffinity(0))} CPUs allowed)" if hasattr(os, "sched_getaffinity") else ""), flush=True)
    done, took, failed, written = {}, {}, set(), 0
    with ProcessPoolExecutor(procs) as ex:
        fs = {ex.submit(simulate_one, (*k, a.net, a.seed, scratch)): k for k in todo}
        for n, f in enumerate(as_completed(fs), 1):
            k = fs[f]
            name = f"case {number(k[0])} {k[1]} {k[2] or 'ordinary day'} {k[3]}"
            try:
                done[k], took[k] = f.result()
                print(f"[{n}/{len(todo)}] {name}: {took[k]:.0f} s", flush=True)
            except Exception:
                failed.add(k)
                print(f"[{n}/{len(todo)}] {name} FAILED\n{traceback.format_exc()}", flush=True)
                continue
            for d, s, r in runs:
                parts = [(d, s, x, p) for x in (None, r) for p in PHASES]
                if k in parts and all(x in done for x in parts):
                    try:
                        write_run(d, s, r, a.net, a.seed, done, sum(took[(d, s, r, p)] for p in PHASES),
                                  scen.index(s) * len(roads) + roads.index(r))
                        written += 1
                        print(f"case {number(d)} {s} on {r} roads: written", flush=True)
                    except Exception:
                        failed.add((d, s, r, "pair"))
                        print(f"case {number(d)} {s} on {r} roads: pairing FAILED\n{traceback.format_exc()}", flush=True)
    shutil.rmtree(scratch, ignore_errors=True)
    if failed:
        sys.exit(f"::error::{len(runs) - written} of {len(runs)} runs were not written: {len(failed)} step(s) failed, above")


if __name__ == "__main__":
    main()
