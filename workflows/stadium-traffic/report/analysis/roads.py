#!/usr/bin/env python3
"""Road-level summary of one run, made on the cluster next to the run's files.

A run keeps, per case, game and road network, an .npz with every road's travel time in every
quarter hour of the ordinary day and of the game day. Those are too large to copy (3.5 MB each),
so this reduces them to what the report uses:

  roads.npz    in how many cases each road is affected, per game, road network and group:
               <game>.<roads>.<window>.all|held|locked   the road fails only with the game (the
                   run's own "fails": level of service F for two quarter hours in a row), over
                   all cases, those that held and those that locked up
               <game>.<roads>.arrival.before       jammed only with the game in the quarter
                   hour before the area locks up, over the cases that lock up
               Jammed: travel time above three times free flow, the run's street criterion
               (below 30% of free speed) applied to every road
               speed.<game>.<roads>.<window>.base|game   the typical day, from the files of the
                   run's page (site/maps): per road and half hour, how slow it is at the middle of
                   the run's game days, without and with the game: 0 over 70% of an empty road's
                   speed, 1 50 to 70%, 2 30 to 50%, 3 under 30%
  roads.json   the number of cases in each group; per speed series its first half hour (start_h); per case, the quarter hour in which the area
               locks up and, for each named trip, the extra minutes in its worst quarter hour
               and what the trip takes then on the ordinary day. Runs the study left out
               (their ordinary day jams without a game) are left out here too

    python roads.py <run's study directory> <model directory> <output directory>
"""
import glob, json, os, sys

import numpy as np

JAM = 3.0


def main():
    study, model, out = sys.argv[1:4]
    os.makedirs(out, exist_ok=True)
    geo = json.load(open(f"{study}/site/geo.json"))
    info = json.load(open(f"{model}/edges.json"))
    allof = {**info["existing"], **{k: v for k, v in info["ramps"].items() if k not in info["existing"]}}
    ids = list(allof)
    pos = {e: i for i, e in enumerate(ids)}
    free = np.array([max(v["len"] / v["speed"], 0.1) for v in allof.values()])
    site = np.array([v["cls"].startswith("site") for v in allof.values()])
    made = json.load(open(f"{study}/site/study.json"))
    sim = made["simulation"]
    # the runs the study kept: one whose ordinary day jams on its own is left out there too
    kept = {(r["case"], r["scenario"], r["roads"]) for r in made["rows"]}
    counts, groups, cases = {}, {}, []
    for f in sorted(glob.glob(f"{study}/cases/case_*/*.json")):
        u = json.load(open(f))
        if (u["case"], u["scenario"], u["roads"]) not in kept:
            continue
        z = np.load(f[:-5] + ".npz")
        at = np.array([pos[e] for e in z["ids"]])
        locked = bool(u["arrival"]["area"]["locks_up"])
        row = {"case": u["case"], "scenario": u["scenario"], "roads": u["roads"], "locks_up": locked}
        for phase in ("arrival", "departure"):
            new = np.zeros(len(ids), bool)
            new[at] = z[f"{phase}_fail_game"] & ~z[f"{phase}_fail_base"]
            for group in ("all", "locked" if locked else "held"):
                k = f"{u['scenario']}.{u['roads']}.{phase}.{group}"
                counts[k] = counts.get(k, 0) + new
                groups[k] = groups.get(k, 0) + 1
            jam = {}
            for day in ("base", "game"):
                t = z[f"{phase}_t_{day}"]
                j = np.zeros((len(ids), t.shape[1]), bool)
                j[at] = t > JAM * free[at][:, None]
                jam[day] = j & ~site[:, None]
            only = jam["game"] & ~jam["base"]
            if phase == "arrival" and locked:
                # the series starts when the warm-up ends; the area locks up in quarter hour k
                start = made["scenarios"][u["scenario"]]["kickoff"] + sim["arrival_window_h"][0] + sim["warmup_h"]
                k = int(round((u["arrival"]["area"]["locks_up_at"] - start) * 4))
                row["locks_up_quarter"] = k
                if k > 0:
                    key = f"{u['scenario']}.{u['roads']}.arrival.before"
                    counts[key] = counts.get(key, 0) + only[:, k - 1]
                    groups[key] = groups.get(key, 0) + 1
            row[phase] = {}
            for pid, p in u[phase]["probes"].items():
                d = np.array(p["game"]) - np.array(p["base"])
                row[phase][pid] = [round(float(d.max()), 1), round(float(p["base"][int(d.argmax())]), 1)]
        cases.append(row)
    # the typical day of the page: bytes of 32 x log2(travel time over an empty road's), per half hour
    speed, starts = {}, {}
    for key, m in made["maps"].items():
        b = np.fromfile(f"{study}/site/{m['file']}", np.uint8)
        n = len(b) // (3 + 2 * m["slots"])
        for j, day in enumerate(("base", "game")):
            code = b[(3 + j * m["slots"]) * n:(3 + (j + 1) * m["slots"]) * n].reshape(m["slots"], n).T
            level = np.zeros((len(ids), m["slots"]), np.uint8)
            level[:n] = (code > 16.47).astype(np.uint8) + (code > 32) + (code > 55.58)
            speed[f"speed.{key}.{day}"] = level
        starts[key] = {"start_h": m["start"], "step_h": m["step"], "runs": m["runs"]}
    np.savez_compressed(f"{out}/roads.npz", ids=np.array(ids), **{k: v.astype(np.uint16) for k, v in counts.items()}, **speed)
    json.dump({"jam_factor": JAM, "groups": groups, "cases": cases, "speed": starts}, open(f"{out}/roads.json", "w"), separators=(",", ":"))
    print(f"{len(cases)} runs of {study}: {len(groups)} groups written to {out}")


if __name__ == "__main__":
    main()
