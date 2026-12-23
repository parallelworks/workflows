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
         "cars": a["cars"], "cars_on_site": a["cars_on_site"], "cars_off_site": a["cars_off_site"], "cars_ride_hail": a["cars_ride_hail"],
         "busiest_hour_cars": a["busiest_hour"], "locks_up": int(a["area"]["locks_up"]), "locks_up_at": a["area"]["locks_up_at"],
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


def ordinary_day_ok(r):
    """A run whose ordinary day jams on its own says nothing about the game."""
    return r["teleports_base"] < 3000 and r["ordinary_mph_min"] > 20


# the results a Design Explorer case shows, and what it calls them
EXPLORER = (("cars", "cars"), ("cars_on_site", "cars_parking_on_site"), ("busiest_hour_cars", "cars_wanting_in_busiest_hour"),
            ("peak_hour_into_lots", "most_cars_into_lots_in_an_hour"), ("speed_share_of_ordinary", "area_speed_share_of_ordinary"),
            ("locks_up", "locks_up"), ("missed_kickoff_share", "share_not_parked_by_kickoff"),
            ("lots_empty_90_hours_after_game", "hours_to_empty_lots"), ("roads_failing_before_game", "roads_failing_before_game"),
            ("roads_failing_after_game", "roads_failing_after_game"), ("others_extra_min_per_trip_before", "extra_minutes_per_everyday_trip"),
            ("extra_min_ah_ohare", "extra_minutes_arlington_heights_to_ohare"), ("extra_min_chi_wood", "extra_minutes_chicago_to_woodfield"))


def limit(rows, key="cars"):
    """The cars a game can bring: the split that best separates the runs that got through from
    the runs that locked up, and the runs on the wrong side of it. By key: all the cars of a
    game, or those wanting to arrive in its busiest hour."""
    x = np.array([r[key] for r in rows], float)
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
    """Cars per hour the simulated ordinary day puts on the counted roads and ramps, against
    what the fit aimed for there: the counts with their hourly share, trucks and direction."""
    import background
    tg = np.load(f"{net}/targets.npz")
    edges, cls = list(tg["ids"]), tg["cls"]
    out = {}
    for sid, sc in C.CFG["scenarios"].items():
        us = [u for u in units if u["scenario"] == sid][:12]
        if not us:
            continue
        h = int(sc["kickoff"]) - 2
        t0 = sc["kickoff"] + C.CFG["simulation"]["arrival_window_h"][0] + C.CFG["simulation"]["warmup_h"]
        k = int(round((h - t0) * 4))
        sim = 0
        for u in us:
            z = np.load(u["npz"])
            ids = {e: i for i, e in enumerate(z["ids"])}
            sim = sim + z["arrival_v_base"][[ids[e] for e in edges], k:k + 4].sum(axis=1).astype(float)
        sim /= len(us)
        target = tg[f"d{sc['dow']}h{h}"].astype(float)
        out[sid] = {"hour": h, **background.score(sim, target)}
        for name in ("freeway", "arterial", "ramp"):
            m = cls == name
            if m.any():
                out[sid][f"{name}_ratio"] = round(float(sim[m].sum() / target[m].sum()), 2)
        if (cls == "ramp").any():
            out[sid]["ramps"] = background.score(sim[cls == "ramp"], target[cls == "ramp"])
        out[sid]["street_ratio"] = out[sid].get("arterial_ratio")
    return out


def check_tollway(units, net):
    """The simulated ordinary weekday evening on the tollways against what the Tollway measured
    in 2024: the average speed from 4 to 7 PM, and the cars each way in the evening peak hour."""
    import re
    info = json.load(open(f"{net}/edges.json"))["existing"]
    sim, out = C.CFG["simulation"], {}
    peaks = list(csv.DictReader(open(C.data("tollway_peak.csv"))))
    for sid, sc in C.CFG["scenarios"].items():
        us = [u for u in units if u["scenario"] == sid and u["roads"] == "existing"][:12]
        t0 = sc["kickoff"] + sim["arrival_window_h"][0] + sim["warmup_h"]
        if not us or not 2 <= sc["dow"] <= 6 or t0 > 16 or t0 + 5 < 19:
            continue
        k0 = int(round((16 - t0) * 4))
        zs = [np.load(u["npz"]) for u in us]
        ids = {e: i for i, e in enumerate(zs[0]["ids"])}
        speed, volume = [], []
        for chk in C.CFG["checks"]["tollway_speed"]:
            num = chk["route"].split()[1]
            lon = chk["route"] == "I 90"
            way = {}
            for e, i in info.items():
                if i["cls"] == "motorway" and re.search(rf"\b{num}\b", i["ref"]) and e in ids:
                    (a0, a1), (b0, b1) = i["shape"][0], i["shape"][-1]
                    way.setdefault((b1 > a1) if lon else (b0 > a0), []).append(e)
            for up, es in sorted(way.items()):
                at = [ids[e] for e in es]
                miles = sum(info[e]["len"] for e in es) / 1609.34
                mph = [miles / (z["arrival_t_base"][at, k0:k0 + 12].sum(axis=0) / 3600) for z in zs]
                speed.append({"road": chk["label"], "way": ("eastbound" if up else "westbound") if lon else ("northbound" if up else "southbound"),
                              "miles": round(miles, 1), "model_mph": round(float(np.mean(mph)), 1),
                              "model_mph_low": round(float(np.min(np.mean(mph, axis=1))), 1), "measured_mph": chk["pm_mph"], "source": chk["source"]})
        for r in peaks:
            lon, num = r["axis"] == "lon", r["route"].split()[1]
            x = (float(r["from"]) + float(r["to"])) / 2
            for up in (True, False):
                es = []
                for e, i in info.items():
                    if i["cls"] != "motorway" or not re.search(rf"\b{num}\b", i["ref"]) or e not in ids:
                        continue
                    for (a0, a1), (b0, b1) in zip(i["shape"], i["shape"][1:]):
                        p, q = (a1, b1) if lon else (a0, b0)
                        if (p - x) * (q - x) <= 0 and p != q and (q > p) == up:
                            es.append(e)
                            break
                if not es:
                    continue
                at = [ids[e] for e in es]
                # the busiest clock hour from 4 to 6 PM, as the Tollway's peak hour is
                v = np.mean([max(z["arrival_v_base"][at, k:k + 4].sum() for k in (k0, k0 + 4)) for z in zs])
                if v == 0:
                    # where the road enters the area its cars start on it, and none are counted in
                    continue
                volume.append({"road": r["route"].replace(" ", "-"), "segment": r["segment"],
                               "way": ("eastbound" if up else "westbound") if lon else ("northbound" if up else "southbound"),
                               "model": int(round(float(v))), "tollway": int(float(r["pm_up" if up else "pm_down"]))})
        m = np.array([x["model"] for x in volume], float)
        c = np.array([x["tollway"] for x in volume], float)
        out[sid] = {"speed": speed, "volume": volume, "runs": len(us),
                    "volume_ratio": round(float(m.sum() / c.sum()), 2) if len(c) else None,
                    "volume_within_10": int((np.abs(m / c - 1) <= 0.10).sum()) if len(c) else None}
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
    return ids, np.array([max(v["len"] / v["speed"], 0.1) for v in allof.values()]), allof


def maps(units, ids, free, site, info):
    """Per scenario, road network and window: how often each road fails, and its typical speed
    over the stretch of road it belongs to (a quarter mile each way), as a map shows it."""
    import render
    near = render.stretches(info, ids)
    near_free = near @ free.astype(np.float32)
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
                    q = np.repeat(free[:, None].astype(np.float32), n, axis=1)
                    q[at] = t[:, :n * SLOT].reshape(len(t), n, SLOT).mean(axis=2)
                    slow[k].append((near @ q) / near_free[:, None])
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
    ap.add_argument("--scenarios", default="", help="the study's games, in the order the cases were given them")
    ap.add_argument("--roads", default="existing")
    ap.add_argument("--explorer", default="", help="where Design Explorer serves this study")
    a = ap.parse_args()
    units = load(a.study)
    if not units:
        sys.exit("::error::no unit of the study finished: read the workers' logs")
    os.makedirs(a.site, exist_ok=True)
    for f in glob.glob(f"{C.APP}/web/*"):
        shutil.copy(f, a.site)
    rows = [flat(u) for u in units]
    good = ordinary_day_ok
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
    ids, free, info = geometry(a.net, a.site)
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
    of = lambda s, r: [x for x in rows if x["scenario"] == s and x["roads"] == r]
    slot = {(s, r): i * len(a.roads.split(",")) + j for i, s in enumerate(a.scenarios.split(","))
            for j, r in enumerate(a.roads.split(","))} if a.scenarios else {}
    for r in rows:
        n = slot.get((r["scenario"], r["roads"]))
        r["pictures"] = f"explorer/case_{n * 1000 + r['case']}/images" if n is not None and os.path.exists(
            f"{a.site}/explorer/case_{n * 1000 + r['case']}/images/traffic.gif") else None
    study = {"run": a.run, "made": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "code": a.code, "units": len(units),
             "expected": a.expected, "dropped": dropped, "scenarios": {k: v for k, v in C.CFG["scenarios"].items() if any(u["scenario"] == k for u in units)},
             "roads": sorted({u["roads"] for u in units}), "parameters": {k: {**v, "range": lohi[k]} for k, v in C.CFG["parameters"].items()},
             "probes": [{"id": p["id"], "label": p["label"], "from": p["from"], "to": p["to"]} for p in C.CFG["probes"]],
             "simulation": C.CFG["simulation"], "gate_lanes": sum(g["lanes"] for g in C.CFG["site"]["gates"]),
             "ramp_lanes": sum(g["lanes"] for g in C.CFG["site"]["ramp_gates"]),
             "rows": rows, "series": series, "maps": maps(units, ids, free, a.site, info),
             "limits": {f"{s}.{r}": {**limit(of(s, r)), "hour": limit(of(s, r), "busiest_hour_cars")}
                        for s, r in {(x["scenario"], x["roads"]) for x in rows}},
             "drivers": {s: drivers([r for r in rows if r["scenario"] == s and r["roads"] == "existing"])
                         for s in {r["scenario"] for r in rows}},
             "calibration": read(f"{a.net}/calibration.json"), "benchmark": read(f"{a.study}/benchmark.json"),
             "capacity": read(f"{a.study}/capacity.json"), "counts_check": check_counts(units, a.net),
             "tollway_check": check_tollway(units, a.net), "explorer": a.explorer}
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
              + (f"; the roads take about {lim['at']:,} cars a game" if lim["at"] else "")
              + f". Middle run: {med('cars'):,.0f} cars, {med('busiest_hour_cars'):,.0f} of them wanting to arrive in one hour")
    for s, t in study["tollway_check"].items():
        print(f"::notice::ordinary {C.CFG['scenarios'][s]['label'].split(',')[0]} evening on the tollways, 4 to 7 PM: "
              + "; ".join(f"{x['road']} {x['way']} {x['model_mph']:.0f} mph (measured {x['measured_mph']})" for x in t["speed"]))


if __name__ == "__main__":
    main()
