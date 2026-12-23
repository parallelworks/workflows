#!/usr/bin/env python3
"""One study of the traffic-study tool, run case by case.

    ratings.py setup --source STUDY_FOLDER --work DIR [--variant V] [--scenarios SET] [--cases SET] [--intervals no]
    ratings.py case  --work DIR --id N [--procs P]
    ratings.py merge --work DIR
    ratings.py whole --work DIR

The tool's own `run` solves a whole study in one process. Here a case is one scenario with one
demand case, and each case can run as its own job:

  setup   copies the study (study.yaml and inputs/) into DIR/study, so the tool's own folder is only
          read, puts a sensitivity file in place if one is asked for, checks the study as the tool's
          `run` would, and lists the cases in DIR/plan.json.
  case    solves one case's hours and intervals with the tool's `solve`, each on a core of its own
          where it has them, and keeps every result in DIR/solves. A case started again goes on from
          what it has.
  merge   calls the tool's own `run` with `solve` answering from DIR/solves: its tables, its checks
          and its report are written by its code, unchanged, in DIR/study/runs/<time>/.
  whole   the tool's own `run` in one piece, on the same copy: what `merge` is compared with.

Nothing of the tool is changed or copied. Two of its functions are replaced at run time: `solve`, by
a version that reads and writes DIR/solves, and, only when a run covers part of a study, `load`, by
one that leaves out the other scenarios and demand cases, or the 15-minute intervals. An hour's
result does not depend on the hours solved before it, which is what lets them run apart; compare.py
checks a run made this way against a run in one piece.
"""
import argparse
import gzip
import hashlib
import json
import os
import pickle
import re
import shutil
import time
import zlib
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = re.compile(r"^[A-Za-z0-9_.-]+$")
SAME = 1e-6                                     # vehicles: queues this close are the same queues


class Stop(SystemExit):
    def __init__(self, message):
        super().__init__(f"::error::{message}")


def note(text):
    print(text, flush=True)


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, data):
    tmp = Path(f"{path}.tmp")
    tmp.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, path)


# ------------------------------------------------------------------------------------------ the study copy
def put_variant(folder, spec):
    """A sensitivity file in place of the study's own, in the run's copy only: study.yaml is pointed
    at the other file, or one of its blocks is replaced by the file's."""
    path = folder / "study.yaml"
    text = path.read_text(encoding="utf-8")
    if "input" in spec:
        if not (folder / spec["file"]).is_file():
            raise Stop(f"the study has no {spec['file']}: this sensitivity file does not come with it")
        pattern = re.compile(rf"^(inputs:.*\b{re.escape(spec['input'])}:\s*)([^,}}\n]+)", re.M)
        if len(pattern.findall(text)) != 1:
            raise Stop(f"study.yaml does not name {spec['input']} on its inputs line, so {spec['file']} cannot take its place")
        text = pattern.sub(lambda m: m.group(1) + spec["file"], text)
    elif "block" in spec:
        source = folder / spec["file"]
        if not source.is_file():
            raise Stop(f"the study has no {spec['file']}: this sensitivity file does not come with it")
        new = source.read_text(encoding="utf-8")
        start = re.search(rf"^{re.escape(spec['block'])}:\s*$", new, re.M)
        old = re.search(rf"^{re.escape(spec['block'])}:\s*$.*?(?=^[A-Za-z_]+:)", text, re.M | re.S)
        if not start or not old:
            raise Stop(f"no {spec['block']}: block to replace in study.yaml, or none in {spec['file']}")
        text = text[:old.start()] + new[start.start():].rstrip("\n") + "\n" + text[old.end():]
    path.write_text(text, encoding="utf-8")


def fingerprint(folder):
    """Every file of the run's copy of the study with its SHA-256, and one short mark for them all:
    solved hours are kept under that mark, so a change to any file of the copy starts afresh."""
    files = {}
    for path in sorted(Path(folder).rglob("*")):
        if path.is_file():
            files[path.relative_to(folder).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return files, hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()[:12]


def pick(sets, choice, have, what):
    if choice not in sets:
        raise Stop(f"unknown choice of {what}s '{choice}'; there are {', '.join(sets)}")
    wanted = sets[choice]
    if wanted is None:
        return list(have)
    if missing := [x for x in wanted if x not in have]:
        raise Stop(f"the study has no {what} {', '.join(missing)}; it has {', '.join(have)}")
    return [x for x in have if x in wanted]


def narrowed(study, plan):
    """The study with only the scenarios and demand cases of the plan: every site keeps the same
    demand cases, as the study file's own check asks, and a scenario whose comparison is left out is
    compared with nothing. Without the intervals, every scenario has the tool's own `intervals` off.
    The whole study comes back as it is."""
    if plan["whole"]:
        return study
    keep = {k: v for k, v in study.scenarios.items() if k in plan["scenarios"]}
    keep = {k: v if v.compare_to is None or v.compare_to in keep else v.model_copy(update={"compare_to": None}) for k, v in keep.items()}
    if not plan["intervals"]:
        keep = {k: v.model_copy(update={"intervals": False}) if v.intervals else v for k, v in keep.items()}
    sites = {k: s.model_copy(update={"demand": s.demand.model_copy(update={"cases": {c: x for c, x in s.demand.cases.items() if c in plan["cases"]}})})
             for k, s in study.sites.items()}
    return study.model_copy(update={"scenarios": keep, "sites": sites, "cases": {k: v for k, v in study.cases.items() if k in plan["cases"]}})


def the_tool(plan=None):
    """The tool's pipeline module, with its `load` narrowed to the plan so that its own `prepare`
    and `run` see the same study this run covers."""
    from trafficstudy import pipeline
    if plan is not None and not getattr(pipeline, "_ratings_narrowed", False):
        real = pipeline.load
        pipeline.load = lambda folder: narrowed(real(folder), plan)
        pipeline._ratings_narrowed = True
    return pipeline


def open_study(work, plan=None):
    """(the tool's pipeline module, study, network, ordinary traffic) of the copy."""
    pipeline = the_tool(plan)
    return pipeline, *pipeline.prepare(Path(work) / "study")


# ------------------------------------------------------------------------------------------ solved hours
def solve_path(root, scenario, case, hour, window):
    folder = Path(root) / scenario / case
    return folder / f"{hour}.pkl.gz" if window is None else folder / "intervals" / f"{window[0].replace(':', '')}.pkl.gz"


def apart(a, b):
    """The largest difference, in vehicles, between two sets of queues carried into an interval."""
    flat = [{(n, way, kind): q for n, ways in (x or {}).items() for way, kinds in ways.items() for kind, q in kinds.items()} for x in (a, b)]
    return max((abs(flat[0].get(k, 0.0) - flat[1].get(k, 0.0)) for k in flat[0].keys() | flat[1].keys()), default=0.0)


class Solves:
    """The tool's `solve` with every result kept on disk. An interval keeps only its ratings and the
    queues it started from; an hour keeps everything but `places`, live objects that cannot be
    stored and that the tables do not read.

    An interval is found again by its clock time. The queues carried into it are then compared, not
    matched digit for digit: their last digit can differ from one process to the next."""

    def __init__(self, root, real, compute, log=None):
        self.root, self.real, self.compute, self.log = Path(root), real, compute, log

    def kept(self, path, what):
        if not path.is_file():
            return None
        try:
            with gzip.open(path, "rb") as f:
                return pickle.load(f)
        except (OSError, EOFError, pickle.UnpicklingError, zlib.error) as e:
            if self.compute:                    # a file cut short by a kill: solved again
                note(f"{what}: its stored result cannot be read ({type(e).__name__}); solving it again")
                return None
            raise Stop(f"{what}: its stored result cannot be read ({type(e).__name__}: {e})") from None

    def __call__(self, study, net, bg, router, scenario, case, hour, window=None, queued=None):
        what = f"{scenario}, {case}, {hour}" + (f", interval {window[0]}" if window else "")
        path = solve_path(self.root, scenario, case, hour, window)
        kept = self.kept(path, what)
        off = 0.0 if kept is None or window is None else apart(kept["queued"], queued) if "queued" in kept else float("inf")
        if kept is not None and off <= SAME:
            return kept["result"]
        if not self.compute:
            if kept is None:
                raise Stop(f"{what} was never solved: its case did not finish")
            raise Stop(f"{what} was solved from other queues than the ones carried into it now, up to {off:.3g} vehicles apart")
        began = time.time()
        r = self.real(study, net, bg, router, scenario, case, hour, window=window, queued=queued)
        keep = {"ratings": r["ratings"]} if window else {k: v for k, v in r.items() if k != "places"}
        seconds = time.time() - began
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        with gzip.open(tmp, "wb", compresslevel=1) as f:
            pickle.dump({"result": keep, "queued": queued or {}, "seconds": seconds, "passes": r["passes"], "settled": r["settled"], "change_vph": r["change_vph"]},
                        f, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, path)
        if self.log:
            self.log(f"{what}: solved in {seconds:.0f} s (passes={r['passes']}, settled={r['settled']}, change_vph={round(r['change_vph'])})")
        return keep


def with_solves(pipeline, root, compute, log=None):
    if not isinstance(pipeline.solve, Solves):
        pipeline.solve = Solves(root, pipeline.solve, compute, log)
    return pipeline.solve


# ------------------------------------------------------------------------------------------ commands
def setup(a):
    config = read_json(HERE / "config.json")
    if a.variant not in config["variants"]:
        raise Stop(f"unknown sensitivity file '{a.variant}'; there are {', '.join(config['variants'])}")
    source, work = Path(a.source), Path(a.work)
    if not (source / "study.yaml").is_file() or not (source / "inputs").is_dir():
        raise Stop(f"no study in {source}: it needs a study.yaml and an inputs folder")
    folder = work / "study"
    for old in (folder, work / "cases", work / "explorer"):
        if old.exists():
            shutil.rmtree(old)
    for old in ("merged.json", "whole.json"):
        (work / old).unlink(missing_ok=True)
    folder.mkdir(parents=True)
    shutil.copy2(source / "study.yaml", folder / "study.yaml")
    shutil.copytree(source / "inputs", folder / "inputs")
    put_variant(folder, config["variants"][a.variant])
    from trafficstudy import __version__, events, pipeline
    from trafficstudy.network import InputError
    from trafficstudy.study import EventPlan
    try:
        study, net, _ = pipeline.prepare(folder)
    except (InputError, ValueError, FileNotFoundError) as e:
        raise Stop(f"the tool does not accept the study: {e}") from None
    spec = config["variants"][a.variant]
    if "input" in spec and getattr(study.inputs, spec["input"]) != spec["file"]:
        raise Stop(f"{spec['file']} did not take the place of the study's {spec['input']}")
    scenarios = pick(config["scenario_sets"], a.scenarios, study.scenarios, "scenario")
    cases = pick(config["case_sets"], a.cases, study.cases, "demand case")
    if odd := [x for x in (*study.scenarios, *study.cases, *study.hours) if not NAME.match(x)]:
        raise Stop(f"names the files cannot carry: {', '.join(odd)}")
    files, mark = fingerprint(folder)
    intervals = a.intervals != "no"
    everything = scenarios == list(study.scenarios) and cases == list(study.cases) and (intervals or not any(v.intervals for v in study.scenarios.values()))
    tool = os.environ.get("ratings_tool") or f"v{__version__}"     # install.sh's hash of the tool's own files
    units = []
    for n, (s, c) in enumerate(product(scenarios, cases), 1):
        sc = study.scenarios[s]
        trips = sum(r["trips_in"] for sid in sc.sites if isinstance(study.sites[sid].demand, EventPlan)
                    for r in events.reconcile(pipeline.site_in(study, s, sid), c))
        units.append({"id": n, "scenario": s, "case": c, "hours": list(sc.hours), "intervals": bool(sc.intervals) and intervals, "sites": list(sc.sites),
                      "year": sc.year, "vehicle_trips_in": round(trips, 1)})
    plan = {"source": str(source), "study": study.study.name, "variant": a.variant, "variant_label": spec["label"],
            "scenarios": scenarios, "cases": cases, "intervals": intervals, "whole": everything,
            "scenario_labels": {k: v.label for k, v in study.scenarios.items()}, "case_labels": {k: v.label for k, v in study.cases.items()},
            "tool_version": __version__, "tool_files": tool, "inputs": files, "solves": f"solves/{tool}-{mark}", "links": len(net.links),
            "intersections": len(study.intersections), "units": units}
    write_json(work / "plan.json", plan)
    for u in units:                             # Design Explorer lists a case from its params.in, as waiting
        d = work / "explorer" / f"case_{u['id']}"
        d.mkdir(parents=True)
        (d / "params.in").write_text(f"{list(study.scenarios).index(u['scenario']) + 1} scenario\n{list(study.cases).index(u['case']) + 1} demand_case\n"
                                     f"{u['year']} year\n{u['vehicle_trips_in']} vehicle_trips_to_the_site\n", encoding="utf-8")
    solves = sum(len(u["hours"]) for u in units)
    note(f"{len(units)} cases: {len(scenarios)} scenarios x {len(cases)} demand cases of {study.study.name}, {solves} hours to solve, "
         f"{sum(u['intervals'] for u in units)} cases also in 15-minute intervals; {len(net.links)} street links, {len(study.intersections)} intersections; "
         f"sensitivity file: {spec['label']}" + ("" if intervals else "; the 15-minute intervals are left out"))


_STATE = {}


def _begin(work, plan):
    """In each worker: the study read once, and the tool's `solve` keeping its results."""
    pipeline, study, net, bg = open_study(work, plan)
    from trafficstudy.assignment import Router
    with_solves(pipeline, Path(work) / plan["solves"], True, note)
    _STATE.update(pipeline=pipeline, study=study, net=net, bg=bg, routers={}, Router=Router)


def _router(scenario):
    s = _STATE
    network = s["study"].scenarios[scenario].network
    if network not in s["routers"]:
        s["routers"][network] = s["Router"](s["net"], s["study"].model, network)
    return s["routers"][network]


def _task(task):
    kind, scenario, case, hour = task
    s = _STATE
    began = time.time()
    if kind == "hour":
        s["pipeline"].solve(s["study"], s["net"], s["bg"], _router(scenario), scenario, case, hour)
    else:
        from trafficstudy import interval_model
        rows, _ = interval_model.run(s["study"], s["net"], s["bg"], _router(scenario), scenario, case)
        note(f"{scenario}, {case}: the 15-minute intervals are solved, {len(rows)} rows")
    return kind, hour, time.time() - began


def case(a):
    import multiprocessing as mp
    from concurrent.futures import ProcessPoolExecutor, as_completed
    from concurrent.futures.process import BrokenProcessPool
    work = Path(a.work)
    plan = read_json(work / "plan.json")
    unit = next((u for u in plan["units"] if u["id"] == a.id), None)
    if unit is None:
        raise Stop(f"the study has no case {a.id}; it has {len(plan['units'])}")
    began = time.time()
    tasks = ([("intervals", unit["scenario"], unit["case"], None)] if unit["intervals"] else []) + [("hour", unit["scenario"], unit["case"], h) for h in unit["hours"]]
    procs = max(1, min(a.procs or 1, len(tasks)))
    note(f"case {unit['id']}: {unit['scenario']} / {unit['case']}, {len(unit['hours'])} hours" + (" and the 15-minute intervals" if unit["intervals"] else "") + f", on {procs} cores")
    spent = {}
    # the intervals, a chain no core can share, are handed out first and the hours fill the other cores
    pool = ProcessPoolExecutor(procs, mp_context=mp.get_context("spawn"), initializer=_begin, initargs=(str(work), plan))
    try:
        for done in as_completed([pool.submit(_task, t) for t in tasks]):
            _, hour, seconds = done.result()
            spent[hour or "intervals"] = round(seconds, 1)
    except BaseException as e:
        # the first failure ends the case now: the other solvers would run on for hours
        workers = list((getattr(pool, "_processes", None) or {}).values())
        pool.shutdown(wait=False, cancel_futures=True)
        for w in workers:
            w.terminate()
        if isinstance(e, BrokenProcessPool):
            raise Stop(f"case {unit['id']}: a solver process ended before its work did (it could not start, was killed, or ran out of memory); the hours already solved are kept") from None
        if isinstance(e, Exception) and not isinstance(e, SystemExit):
            raise Stop(f"case {unit['id']}: {type(e).__name__}: {e}") from None
        raise
    pool.shutdown()
    from summary import of_case
    pipeline, study, net, bg = open_study(work, plan)
    with_solves(pipeline, work / plan["solves"], False)
    result = of_case(pipeline, study, net, bg, unit, work / "explorer" / f"case_{unit['id']}")
    result.update(id=unit["id"], scenario=unit["scenario"], case=unit["case"], seconds=round(time.time() - began, 1), cores=procs, solve_seconds=spent,
                  host=os.uname().nodename)
    (work / "cases").mkdir(exist_ok=True)
    write_json(work / "cases" / f"case_{unit['id']}.json", result)
    note(f"case {unit['id']} done in {result['seconds']:.0f} s")


def _run(work, plan, compute):
    pipeline = the_tool(plan)
    if not compute:
        with_solves(pipeline, Path(work) / plan["solves"], False)
    from trafficstudy.network import InputError
    try:
        return pipeline.run(Path(work) / "study", progress=note)
    except InputError as e:
        raise Stop(str(e)) from None


def merge(a):
    work = Path(a.work)
    plan = read_json(work / "plan.json")
    began = time.time()
    out = _run(work, plan, compute=False)
    write_json(work / "merged.json", {"run": str(out), "seconds": round(time.time() - began, 1)})
    note(f"Results: {out}")


def whole(a):
    work = Path(a.work)
    plan = read_json(work / "plan.json")
    began = time.time()
    out = _run(work, plan, compute=True)
    write_json(work / "whole.json", {"run": str(out), "seconds": round(time.time() - began, 1)})
    note(f"Results: {out} in {time.time() - began:.0f} s")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("setup")
    s.add_argument("--source", required=True)
    s.add_argument("--variant", default="none")
    s.add_argument("--scenarios", default="all")
    s.add_argument("--cases", default="all")
    s.add_argument("--intervals", default="yes", choices=("yes", "no"))
    c = sub.add_parser("case")
    c.add_argument("--id", type=int, required=True)
    c.add_argument("--procs", type=int, default=1)
    for x in (s, c, sub.add_parser("merge"), sub.add_parser("whole")):
        x.add_argument("--work", required=True)
    a = p.parse_args()
    {"setup": setup, "case": case, "merge": merge, "whole": whole}[a.command](a)


if __name__ == "__main__":
    main()
