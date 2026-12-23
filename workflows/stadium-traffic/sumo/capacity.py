#!/usr/bin/env python3
"""The first step of any traffic study, with no simulation in it: cars wanting to use each road
in the busiest hour, over what the road can carry.

Everyday traffic is the fit to the state's counts; fans take the fastest routes from home to
their lot, with some spread. Also puts the May 2026 public report's most loaded streets through the same sum,
because that report divided a whole arrival period's cars by one hour of capacity, gave
four-lane arterials the capacity of a residential street, and left everyday traffic out."""
import argparse, csv, json

import numpy as np

import common as C
import simulate

REPORT_PEAK_SHARE = 0.65   # the report's own timing: 35% + 30% of cars in its busiest hour


def peak_share(lead):
    a = np.sort(simulate.beta_arrivals(40000, lead, np.random.default_rng(0)))
    best = max(np.searchsorted(a, a[i] + 1, "right") - i for i in range(0, len(a), 50))
    t = max(range(0, len(a), 50), key=lambda i: np.searchsorted(a, a[i] + 1, "right") - i)
    return best / len(a), a[t]


def fan_flow(m, case, rng, rounds=6):
    """Cars per road for everyone going to the game, each with a parking pass for one lot."""
    from scipy.sparse.csgraph import dijkstra
    g = m.g
    road = m.edge_of(m.fans(case, rng), rng, False)
    out = np.zeros(g.n)
    lots = g.lanes[g.gates_in] / g.lanes[g.gates_in].sum()
    for gate, part in zip(g.gates_in, lots):
        start = np.bincount(road, minlength=g.n) * part / rounds
        for _ in range(rounds):
            t = g.t0 * rng.lognormal(0, 0.2, g.n)
            d, nxt = dijkstra(g.matrix(t, transpose=True), indices=gate, return_predecessors=True)
            f = start.copy()
            for e in np.argsort(-np.where(np.isfinite(d), d, -1)):
                if nxt[e] >= 0:
                    f[nxt[e]] += f[e]
            out += f
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--net", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    m = simulate.Model(a.net, "existing")
    g = m.g
    case = {k: v["default"] for k, v in C.CFG["parameters"].items()}
    cars = case["attendance"] * case["drive_share"] / case["people_per_car"]
    parkers = cars * (1 - case["park_offsite_share"] - case["ride_hail_share"])
    share, lead = peak_share(case["arrival_lead_h"])
    fans = fan_flow(m, case, np.random.default_rng(0))
    n = np.diff(m.ptr)
    near = np.array([C.miles(x, C.CFG["site"]["center"]) < 3 for x in g.mid])
    use = near & ~g.site
    result = {"cars": round(cars), "busiest_hour_share": round(float(share), 2), "scenarios": {}}
    rows = []
    for sid, sc in C.CFG["scenarios"].items():
        h = int(sc["kickoff"] - lead - 0.5)
        every = np.bincount(m.edges, weights=np.repeat(m.bg[f"d{sc['dow']}h{h}"], n), minlength=g.n)
        before, after = every / g.cap, (every + fans * share) / g.cap
        streets = {}
        for i in np.where(use & (after > 0.5))[0]:
            nm = g.info[i]["name"]
            if nm and after[i] > streets.get(nm, (0,))[0]:
                streets[nm] = (after[i], before[i], every[i], fans[i] * share, g.cap[i], int(g.lanes[i]), g.cls[i])
        mi = g.len / 1609
        result["scenarios"][sid] = {
            "hour": h, "gates_needed_over_capacity": round(float(parkers * share / g.cap[g.gates_in].sum()), 2),
            "miles_over_before": round(float(mi[use & (before > 1)].sum()), 1),
            "miles_over_after": round(float(mi[use & (after > 1)].sum()), 1)}
        for nm, v in sorted(streets.items(), key=lambda kv: -kv[1][0]):
            rows.append({"scenario": sid, "road": nm, "class": v[6], "lanes": v[5], "capacity_per_hour": round(v[4]),
                         "everyday_cars": round(v[2]), "game_cars": round(v[3]), "ratio_everyday": round(v[1], 2),
                         "ratio_with_game": round(v[0], 2)})
    noon = np.bincount(m.edges, weights=np.repeat(m.bg["d1h11"], n), minlength=g.n)
    check = []
    for r in csv.DictReader(open(C.data("report_streets.csv"))):
        e = [i for i in np.where(use)[0] if g.info[i]["name"] == r["street"]]
        if not e:
            continue
        e = np.array(e)
        cap = float(np.average(g.cap[e], weights=g.len[e]))
        every = float(np.average(noon[e], weights=g.len[e]))
        cars_h = float(r["report_cars"]) * REPORT_PEAK_SHARE
        check.append({"street": r["street"], "class": str(g.cls[e][np.argmax(g.len[e])]), "lanes_each_way": round(float(np.average(g.lanes[e], weights=g.len[e])), 1),
                      "report_capacity": int(r["report_capacity"]), "capacity": round(cap), "report_ratio": float(r["report_ratio"]),
                      "game_ratio": round(cars_h / cap, 2), "total_ratio": round((cars_h + every) / cap, 2)})
    result["report_check"] = check
    with open(f"{a.out}/capacity.csv", "w", newline="") as f:
        w = csv.DictWriter(f, rows[0].keys())
        w.writeheader()
        w.writerows(rows)
    json.dump(result, open(f"{a.out}/capacity.json", "w"), indent=1)
    print(f"capacity screen: {cars:.0f} cars, {share:.0%} of them in the busiest hour")
    for sid, s in result["scenarios"].items():
        print(f"  {sid}: {s['miles_over_before']} miles of road within 3 miles of the site are over capacity on an ordinary day, "
              f"{s['miles_over_after']} with a game; the gates are asked for {s['gates_needed_over_capacity']:.0%} of what they can pass")
    over = [c for c in check if c["total_ratio"] > 1]
    print(f"  of the {len(check)} streets the May 2026 report lists as most overloaded, {len(over)} are over capacity "
          f"with real lane counts, its own busiest-hour share and everyday traffic: {', '.join(c['street'] for c in over) or 'none'}")


if __name__ == "__main__":
    main()
