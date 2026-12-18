#!/usr/bin/env python3
"""Turn the finished units of a study into results.csv and the files the results page reads.
Runs while the study is still going, on whatever is done."""
import argparse, base64, csv, glob, gzip, json, os, shutil, sys, time

import numpy as np

import common as C

SLOT = 2  # the page keeps half-hour steps: two quarter hours each


def load(study):
    out = []
    for f in glob.glob(f"{study}/cases/case_*/*.json"):
        try:
            u = json.load(open(f))
        except ValueError:
            continue
        u["npz"] = f[:-5] + ".npz"
        if os.path.exists(u["npz"]):
            out.append(u)
    return sorted(out, key=lambda u: (u["scenario"], u["roads"], u["case"]))


def probe(u, phase, pid):
    """Extra minutes of a trip: in its worst quarter hour, and averaged over the window."""
    p = u[phase]["probes"][pid]
    d = np.array(p["game"]) - np.array(p["base"])
    return round(float(d.max()), 1), round(float(d.mean()), 1), round(float(p["base"][int(d.argmax())]), 1)


def flat(u):
    a, d = u["arrival"], u["departure"]
    r = {"case": u["case"], "scenario": u["scenario"], "roads": u["roads"], "seed": u["seed"], **u["params"],
         "cars": a["cars"], "busiest_hour_cars": a["busiest_hour"], "locks_up": int(a["area"]["locks_up"]), "locks_up_at": a["area"]["locks_up_at"],
         "speed_share_of_ordinary": a["area"]["speed_share"], "ordinary_mph_min": a["area"]["ordinary_mph_min"],
         "peak_hour_into_lots": a["peak_hour_in"], "missed_kickoff_share": a["late_share"],
         "fan_delay_min": a["fan_delay_min"],
         "parked_95_hours_after_kickoff": a["parked_95_h"],
         "lots_empty_90_hours_after_game": d["lots_empty_90_h"],
         "roads_failing_before_game": a["fail"]["new_roads"], "roads_failing_after_game": d["fail"]["new_roads"],
         "local_streets_failing_before_game": a["fail"]["new_local"],
         "others_extra_hours_before": a["others"]["extra_hours"], "others_extra_hours_after": d["others"]["extra_hours"],
         "others_extra_min_per_trip_before": a["others"]["extra_min_per_trip"]}
    for p in C.CFG["probes"]:
        r[f"extra_min_{p['id']}"] = probe(u, "arrival", p["id"])[0]
        r[f"extra_min_after_{p['id']}"] = probe(u, "departure", p["id"])[0]
    r["teleports_base"], r["teleports_game"] = a["teleports"]["base"], a["teleports"]["game"]
    return r


def limit(rows):
    """The busiest hour the roads can take: the split that best separates the runs that got
    through from the runs that locked up, and the runs on the wrong side of it."""
    x = np.array([r["busiest_hour_cars"] for r in rows], float)
    bad = np.array([r["locks_up"] for r in rows], bool)
    out = {"runs": len(rows), "locked": int(bad.sum()), "held_max": int(x[~bad].max()) if (~bad).any() else None,
           "locked_min": int(x[bad].min()) if bad.any() else None, "at": None, "wrong": None}
    if bad.any() and (~bad).any():
        v = np.sort(x)
        cuts = (v[1:] + v[:-1]) / 2
        wrong = np.array([((x > c) != bad).sum() for c in cuts])
        best = np.where(wrong == wrong.min())[0]
        out.update(at=int(round(float(np.median(cuts[best])) / 100) * 100), wrong=int(wrong.min()))
    return out


def rank(x):
    return np.argsort(np.argsort(x)).astype(float)


def drivers(rows):
    """How strongly each assumption moves each result: rank correlation across the cases."""
    res = {"speed_share_of_ordinary": "Area speed before the game, share of ordinary",
           "missed_kickoff_share": "Fans not parked by kickoff",
           "lots_empty_90_hours_after_game": "Time to empty the lots"}
    out = []
    for k in C.CFG["parameters"]:
        x = np.array([r[k] for r in rows], float)
        if np.ptp(x) == 0:
            continue
        row = {"id": k}
        for m in res:
            y = np.array([np.nan if r[m] is None else r[m] for r in rows], float)
            ok = np.isfinite(y)
            row[m] = round(float(np.corrcoef(rank(x[ok]), rank(y[ok]))[0, 1]), 2) if ok.sum() > 5 and np.ptp(y[ok]) > 0 else None
        out.append(row)
    return {"measures": res, "rows": out}


def check_counts(units, net):
    """Cars per hour the simulated ordinary day puts on the counted roads, against the counts."""
    import background
    counts = list(csv.DictReader(open(f"{net}/counts.csv")))
    hourly = json.load(open(C.data("hourly.json")))
    out = {}
    for sid, sc in C.CFG["scenarios"].items():
        us = [u for u in units if u["scenario"] == sid][:12]
        if not us:
            continue
        h = int(sc["kickoff"]) - 2
        t0 = sc["kickoff"] + C.CFG["simulation"]["arrival_window_h"][0] + C.CFG["simulation"]["warmup_h"]
        k = int(round((h - t0) * 4))
        sim = None
        for u in us:
            z = np.load(u["npz"])
            v = z["arrival_v_base"][:, k:k + 4].sum(axis=1).astype(float)
            ids = {e: i for i, e in enumerate(z["ids"])}
            v = np.array([v[ids[c["edge"]]] for c in counts if c["edge"] in ids])
            sim = v if sim is None else sim + v
        sim /= len(us)
        cc = [c for c in counts if c["edge"] in ids]
        target = np.array([float(c["aadt_dir"]) * hourly[c["cls"]][str(sc["dow"])][h] for c in cc])
        out[sid] = {"hour": h, **background.score(sim, target)}
        fw = np.array([c["cls"] == "freeway" for c in cc])
        out[sid]["freeway_ratio"] = round(float(sim[fw].sum() / target[fw].sum()), 2)
        out[sid]["street_ratio"] = round(float(sim[~fw].sum() / target[~fw].sum()), 2)
    return out


def geometry(net, site):
    info = json.load(open(f"{net}/edges.json"))
    e0 = info["existing"]
    extra = {k: v for k, v in info["ramps"].items() if k not in e0}
    allof = {**e0, **extra}
    ids = list(allof)
    names, classes, nodes = {}, {}, {}
    ix = lambda d, k: d.setdefault(k, len(d))
    e = {"name": [], "cls": [], "lanes": [], "mph": [], "len": [], "a": [], "b": [], "shape": []}
    for i in allof.values():
        e["name"].append(ix(names, i["name"]))
        e["cls"].append(ix(classes, i["cls"]))
        e["lanes"].append(i["lanes"])
        e["mph"].append(round(i["speed"] * 2.237))
        e["len"].append(round(i["len"]))
        e["a"].append(ix(nodes, i["from"]))
        e["b"].append(ix(nodes, i["to"]))
        pts, flatp, last = i["shape"], [], (0, 0)
        for la, lo in pts:
            q = (round((la - 42) * 1e5), round((lo + 88) * 1e5))
            flatp += [q[0] - last[0], q[1] - last[1]]
            last = q
        e["shape"].append(flatp)
    json.dump({"names": list(names), "classes": list(classes), "nodes": len(nodes), "edges": e,
               "existing": len(e0), "center": C.CFG["site"]["center"],
               "gates": [{"label": g["label"], "at": g["lot"], "new": False} for g in C.CFG["site"]["gates"]] +
                        [{"label": g["label"], "at": g["lot"], "new": True} for g in C.CFG["site"]["ramp_gates"]]},
              open(f"{site}/geo.json", "w"), separators=(",", ":"))
    return ids, np.array([max(v["len"] / v["speed"], 0.1) for v in allof.values()])


def maps(units, ids, free, site):
    """Per scenario, road network and window: how often each road fails, and its typical speed."""
    pos = {e: i for i, e in enumerate(ids)}
    os.makedirs(f"{site}/maps", exist_ok=True)
    out = {}
    groups = {}
    for u in units:
        groups.setdefault((u["scenario"], u["roads"]), []).append(u)
    for (s, r), us in groups.items():
        for phase in ("arrival", "departure"):
            fail = {"base": np.zeros(len(ids)), "game": np.zeros(len(ids)), "new": np.zeros(len(ids))}
            slow = {"base": [], "game": []}
            for u in us:
                z = np.load(u["npz"])
                at = np.array([pos[e] for e in z["ids"]])
                fb, fg = z[f"{phase}_fail_base"], z[f"{phase}_fail_game"]
                for k, v in (("base", fb), ("game", fg), ("new", fg & ~fb)):
                    fail[k][at] += v
                for k in slow:
                    t = z[f"{phase}_t_{k}"]
                    n = t.shape[1] // SLOT
                    q = np.ones((len(ids), n), np.float32)
                    q[at] = t[:, :n * SLOT].reshape(len(t), n, SLOT).mean(axis=2) / free[at][:, None]
                    slow[k].append(q)
            n = slow["base"][0].shape[1]
            # bytes: share of runs failing in percent; travel time over free flow on a log scale
            code = lambda q: np.clip(np.round(32 * np.log2(np.maximum(np.median(q, axis=0), 1))), 0, 255).astype(np.uint8)
            blob = b"".join(np.round(100 * fail[k] / len(us)).astype(np.uint8).tobytes() for k in ("base", "game", "new"))
            blob += b"".join(code(np.stack(slow[k])).T.tobytes() for k in ("base", "game"))
            f = f"maps/{s}.{r}.{phase}.bin"
            open(f"{site}/{f}.tmp", "wb").write(blob)
            os.replace(f"{site}/{f}.tmp", f"{site}/{f}")
            sc, sim = C.CFG["scenarios"][s], C.CFG["simulation"]
            t0 = sc["kickoff"] + (sim["game_h"] if phase == "departure" else 0) + sim[f"{phase}_window_h"][0] + sim["warmup_h"]
            out[f"{s}.{r}.{phase}"] = {"file": f, "slots": n, "start": round(t0, 3), "step": SLOT / 4, "runs": len(us)}
    return out


def standalone(site):
    """The whole page in one file that opens without a server."""
    b64 = lambda f: base64.b64encode(open(f"{site}/{f}", "rb").read()).decode()
    text = lambda f: open(f"{site}/{f}").read()
    page = text("index.html")
    fonts = text("fonts.css")
    for f in ("Geist-Variable.woff2", "GeistMono-Variable.woff2"):
        fonts = fonts.replace(f"./{f}", "data:font/woff2;base64," + b64(f))
    for f, css in (("fonts.css", fonts), ("theme.css", text("theme.css")), ("styles.css", text("styles.css"))):
        page = page.replace(f'<link rel="stylesheet" href="{f}">', f"<style>{css}</style>")
    names = ["study.json", "geo.json", "results.csv", "capacity.csv"] + [f"maps/{f}" for f in sorted(os.listdir(f"{site}/maps")) if f.endswith(".bin")]
    data = {f: base64.b64encode(gzip.compress(open(f"{site}/{f}", "rb").read(), 9)).decode() for f in names if os.path.exists(f"{site}/{f}")}
    js = f"<script>window.EMBED={json.dumps(data)}</script><script>{text('app.js')}</script>"
    with open(f"{site}/stadium-traffic.html", "w") as f:
        f.write(page.replace('<script src="app.js"></script>', js))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--study", required=True)
    ap.add_argument("--net", required=True)
    ap.add_argument("--site", required=True)
    ap.add_argument("--expected", type=int, default=0)
    ap.add_argument("--run", default="")
    ap.add_argument("--code", default="", help="where the code this run used can be read: a link to its commit")
    a = ap.parse_args()
    units = load(a.study)
    if not units:
        sys.exit("::error::no unit of the study finished: read the workers' logs")
    os.makedirs(a.site, exist_ok=True)
    for f in glob.glob(f"{C.APP}/web/*"):
        shutil.copy(f, a.site)
    rows = [flat(u) for u in units]
    # a run whose ordinary day jams on its own says nothing about the game
    good = lambda r: r["teleports_base"] < 3000 and r["ordinary_mph_min"] > 20
    for r in rows:
        r["ordinary_day_ok"] = int(good(r))
    with open(f"{a.site}/results.csv", "w", newline="") as f:
        w = csv.DictWriter(f, rows[0].keys())
        w.writeheader()
        w.writerows(rows)
    for f in ("capacity.csv",):
        if os.path.exists(f"{a.study}/{f}"):
            shutil.copy(f"{a.study}/{f}", a.site)
    dropped = sum(not good(r) for r in rows)
    units = [u for u, r in zip(units, rows) if good(r)]
    rows = [r for r in rows if good(r)]
    if dropped:
        print(f"::warning::{dropped} runs left out of the page: their ordinary day jammed without a game")
    if not units:
        sys.exit("::error::every run's ordinary day jammed without a game: the everyday model is off, see results.csv")
    ids, free = geometry(a.net, a.site)
    read = lambda p: json.load(open(p)) if os.path.exists(p) else None
    series = {}
    for u in units:
        k = f"{u['scenario']}.{u['roads']}"
        series.setdefault(k, {"in_per_quarter": [], "start": C.CFG["scenarios"][u["scenario"]]["kickoff"] + C.CFG["simulation"]["arrival_window_h"][0]})
        series[k]["in_per_quarter"].append(u["arrival"]["in_per_quarter"])
    for s in series.values():
        q = np.array(s["in_per_quarter"])
        s["in_per_quarter"] = [np.percentile(q, p, axis=0).round().astype(int).tolist() for p in (10, 50, 90)]
    lohi = {k: [min(r[k] for r in rows), max(r[k] for r in rows)] for k in C.CFG["parameters"]}
    study = {"run": a.run, "made": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "code": a.code, "units": len(units),
             "expected": a.expected, "dropped": dropped, "scenarios": {k: v for k, v in C.CFG["scenarios"].items() if any(u["scenario"] == k for u in units)},
             "roads": sorted({u["roads"] for u in units}), "parameters": {k: {**v, "range": lohi[k]} for k, v in C.CFG["parameters"].items()},
             "probes": [{"id": p["id"], "label": p["label"], "from": p["from"], "to": p["to"]} for p in C.CFG["probes"]],
             "simulation": C.CFG["simulation"], "gate_lanes": sum(g["lanes"] for g in C.CFG["site"]["gates"]),
             "ramp_lanes": sum(g["lanes"] for g in C.CFG["site"]["ramp_gates"]),
             "rows": rows, "series": series, "maps": maps(units, ids, free, a.site),
             "limits": {f"{s}.{r}": limit([x for x in rows if x["scenario"] == s and x["roads"] == r])
                        for s, r in {(x["scenario"], x["roads"]) for x in rows}},
             "drivers": {s: drivers([r for r in rows if r["scenario"] == s and r["roads"] == "existing"])
                         for s in {r["scenario"] for r in rows}},
             "calibration": read(f"{a.net}/calibration.json"), "benchmark": read(f"{a.study}/benchmark.json"),
             "capacity": read(f"{a.study}/capacity.json"), "counts_check": check_counts(units, a.net)}
    json.dump(study, open(f"{a.site}/study.json.tmp", "w"), separators=(",", ":"), default=float)
    os.replace(f"{a.site}/study.json.tmp", f"{a.site}/study.json")
    standalone(a.site)
    for s in study["scenarios"]:
        r = [x for x in rows if x["scenario"] == s and x["roads"] == "existing"]
        if not r:
            continue
        med = lambda k: np.median([np.inf if x[k] is None else x[k] for x in r])
        lim = study["limits"][f"{s}.existing"]
        print(f"::notice::{C.CFG['scenarios'][s]['label']}, today's roads: traffic across the area locks up in "
              f"{lim['locked']} of {lim['runs']} runs"
              + (f"; the roads take about {lim['at']:,} cars in the busiest hour" if lim["at"] else "")
              + f". Middle run: {med('cars'):,.0f} cars, {med('busiest_hour_cars'):,.0f} of them wanting to arrive in one hour")


if __name__ == "__main__":
    main()
