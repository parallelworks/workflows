#!/usr/bin/env python3
"""Everyday traffic: candidate trips over the network, weighted until the traffic they put on
the counted roads and ramps matches the state's counts, hour by hour.

The daily counts (IDOT AADT) become hourly targets with the hour-of-day and day-of-week shares
measured by Illinois' continuous count stations (FHWA TMAS 2023, September to December). Trucks
count as more than one car, by the share of them the state counted on each road. On the
tollways the two directions take the split the Tollway counted in its morning and evening peak
hours; everywhere else, and at other hours, they carry half each. A fifth of the counted roads
is held out of a first fit to see how well uncounted roads are predicted; the final fit uses
every count.

Writes background.npz, targets.npz and calibration.json under --net."""
import argparse, csv, json, re

import numpy as np
from scipy.sparse import csr_matrix, vstack

import common as C
import graph

M = C.CFG["model"]


def candidates(g, counts, rng):
    """Trips between the area's edges and inside it, on fastest paths under randomized times."""
    aadt = np.zeros(g.n)
    for c in counts:
        aadt[g.ix[c["edge"]]] = float(c["aadt_dir"])
    size = g.cap * 8
    size[aadt > 0] = aadt[aadt > 0]
    inner = np.where(np.isin(g.cls, ["primary", "secondary", "tertiary", "residential", "unclassified"]) & ~g.site)[0]
    dens = {"primary": 1.0, "secondary": 1.0, "tertiary": 0.8, "residential": 0.35, "unclassified": 0.5}
    w_in = g.len[inner] * np.array([dens[c] for c in g.cls[inner]])
    w_in /= w_in.sum()
    w_out = np.zeros(g.n)
    w_out[g.exits] = size[g.exits] / size[g.exits].sum()
    w_dst = np.zeros(g.n)
    w_dst[inner] = w_in
    slow = np.where(np.isin(g.cls, ["residential", "unclassified", "living_street"]), M["local_street_aversion"], 1.0)
    routes = []
    for _ in range(M["route_rounds"]):
        times = g.t0 * slow * rng.lognormal(0, 0.25, g.n)
        src = np.concatenate([g.entries, rng.choice(inner, M["inner_origins"], replace=False, p=w_in)])
        for k in range(0, len(src), 100):
            block = src[k:k + 100]
            d, pred = g.paths(times, block)
            for s, ds, ps in zip(block, d, pred):
                entry = s in set(g.entries)
                near = np.where(np.isfinite(ds), np.exp(-ds / 60 / (25 if entry else 11)), 0)
                long_enough = ds > 150
                for w, m in ((w_out, 45 if entry else 8), (w_dst, 30 if entry else 14)):
                    p = w * near * long_enough
                    if p.sum() <= 0:
                        continue
                    for t in rng.choice(g.n, m, p=p / p.sum()):
                        r = g.trace(ps, s, t)
                        if r:
                            routes.append(tuple(r))
    return sorted(set(routes))


def incidence(routes, n):
    rows = np.concatenate([np.unique(r) for r in map(np.array, routes)])
    size = [len(set(r)) for r in routes]
    cols = np.repeat(np.arange(len(routes)), size)
    return csr_matrix((np.ones(len(rows)), (rows, cols)), shape=(n, len(routes)))


def typical(g, edges, aadt):
    """What an uncounted road probably carries: the median of counted roads of its class and width."""
    groups = {}
    for e, v in zip(edges, aadt):
        groups.setdefault((g.cls[e], g.lanes[e]), []).append(v)
        groups.setdefault(g.cls[e], []).append(v)
    out = np.zeros(g.n)
    for i in range(g.n):
        v = groups.get((g.cls[i], g.lanes[i]), [])
        v = v if len(v) >= 8 else groups.get(g.cls[i])
        out[i] = np.median(v) if v else 0
    out[np.isin(g.cls, ["residential", "living_street"])] = M["residential_daily"]
    return out


class Fit:
    """Multiplicative updates: scale every trip by how far the roads it uses are from their
    target. Counted roads weigh 1; uncounted ones pull weakly toward what is typical for their
    class, or the fit hides traffic on them."""

    def __init__(self, g, F, edges, aadt):
        used = np.asarray(F.sum(axis=1)).ravel() > 0
        ty = typical(g, edges, aadt)
        free = used & (ty > 0)
        free[edges] = False
        self.prior = np.where(free)[0]
        self.R = vstack([F[edges], F[self.prior]]).tocsr()
        self.Rt = self.R.T.tocsr()
        self.w = np.concatenate([np.ones(len(edges)), M["uncounted_weight"] * np.minimum(g.len[self.prior] / 200, 1)])
        self.k = np.maximum(self.Rt @ self.w, 1e-9)
        self.prior_daily = ty[self.prior]

    def __call__(self, counted, prior_scale, x, rounds):
        target = np.concatenate([counted, self.prior_daily * prior_scale])
        for _ in range(rounds):
            v = self.R @ x
            ratio = np.where(v > 0, target / np.maximum(v, 1e-9), 1.0)
            x = x * np.maximum((self.Rt @ (self.w * np.clip(ratio, 0.2, 5))) / self.k, 1e-6)
        return x


def peak_direction(g, edges):
    """Per counted road: the share of its two-way traffic that goes its way in the Tollway's
    morning and evening peak hours (Illinois Tollway, Traffic Data Report 2024, Appendix B);
    one half where the Tollway gives nothing."""
    am, pm = np.full(len(edges), 0.5), np.full(len(edges), 0.5)
    rows = list(csv.DictReader(open(C.data("tollway_peak.csv"))))
    for k, e in enumerate(edges):
        i = g.info[e]
        if i["cls"] != "motorway":
            continue
        (a0, a1), (b0, b1) = i["shape"][0], i["shape"][-1]
        mid = i["shape"][len(i["shape"]) // 2]
        for r in rows:
            lon = r["axis"] == "lon"
            x = mid[1] if lon else mid[0]
            if int(r["route"].split()[1]) in refs(i["ref"]) and float(r["from"]) <= x < float(r["to"]):
                up = (b1 > a1) if lon else (b0 > a0)
                for out, t in ((am, "am"), (pm, "pm")):
                    u, d = float(r[t + "_up"]), float(r[t + "_down"])
                    out[k] = (u if up else d) / (u + d)
    return am, pm


def refs(text):
    return {int(n) for n in re.findall(r"\d+", text or "")}


def geh(m, c):
    return np.sqrt(2 * (m - c) ** 2 / np.maximum(m + c, 1e-9))


def score(model, count):
    g = geh(model, count)
    return {"roads": int(len(count)), "geh_under_5": round(float(np.mean(g < 5)), 3),
            "median_geh": round(float(np.median(g)), 2),
            "r2": round(float(np.corrcoef(model, count)[0, 1] ** 2), 3),
            "total_ratio": round(float(model.sum() / count.sum()), 3)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--net", required=True)
    a = ap.parse_args()
    rng = np.random.default_rng(2026)
    g = graph.load(a.net, "base")
    counts = [c for c in csv.DictReader(open(f"{a.net}/counts.csv"))]
    routes = candidates(g, counts, rng)
    F = incidence(routes, g.n)
    edges = np.array([g.ix[c["edge"]] for c in counts])
    aadt = np.array([float(c["aadt_dir"]) for c in counts])
    cls = np.array([c["cls"] for c in counts])
    road = np.array([c["road"] for c in counts])
    covered = np.asarray(F[edges].sum(axis=1)).ravel() > 0
    print(f"background: {len(routes)} candidate routes from {len(g.entries)} entries and the streets inside; "
          f"{covered.sum()} of {len(counts)} counted directions are on a route", flush=True)
    edges, aadt, cls, road = edges[covered], aadt[covered], cls[covered], road[covered]
    start = np.full(len(routes), aadt.sum() / F[edges].sum())
    peak, rounds = M["check_hour_share"], M["fit_rounds"]
    # roads are held out whole, so a neighboring segment cannot give the answer away
    held = []
    for k in range(M["holdout_draws"]):
        out = np.isin(road, np.random.default_rng(k).choice(np.unique(road), len(np.unique(road)) // 5, replace=False))
        x = Fit(g, F, edges[~out], aadt[~out])(aadt[~out], 1.0, start, rounds)
        held.append(score(peak * (F[edges[out]] @ x), peak * aadt[out]))
    full = Fit(g, F, edges, aadt)
    x = full(aadt, 1.0, start, rounds)
    cal = {"all_counts": score(peak * (F[edges] @ x), peak * aadt),
           "held_out": {k: round(float(np.mean([h[k] for h in held])), 3) for k in held[0]},
           "counted_directions": len(counts), "check_hour_share": peak}
    hourly = json.load(open(C.data("hourly.json")))
    # a truck takes the room of several cars (config: truck_cars), so the targets are in cars
    trucks = np.array([float(c.get("trucks") or 0) for c in counts])[covered]
    cars = 1 + trucks * (M["truck_cars"] - 1)
    am, pm = peak_direction(g, edges)
    demand, targets = {}, {}
    for dow in sorted({s["dow"] for s in C.CFG["scenarios"].values()}):
        f, t = hourly["freeway"][str(dow)], hourly["arterial"][str(dow)]
        for h in range(24):
            share = np.where(cls == "freeway", f[h], t[h])
            way = np.ones(len(edges))
            if 2 <= dow <= 6:
                way = 2 * (am if h in M["am_peak_hours"] else pm if h in M["pm_peak_hours"] else 0.5 * way)
            targets[f"d{dow}h{h}"] = (aadt * share * cars * way).astype(np.float32)
            demand[f"d{dow}h{h}"] = full(targets[f"d{dow}h{h}"], t[h], x * t[h], 20).astype(np.float32)
    np.savez_compressed(f"{a.net}/targets.npz", ids=np.array([g.ids[e] for e in edges]), cls=cls, **targets)
    cal["vehicles"] = {k: int(v.sum()) for k, v in demand.items()}
    cal["ramps"] = int((cls == "ramp").sum())
    cal["truck_share"] = {k: round(float((aadt * trucks)[cls == k].sum() / aadt[cls == k].sum()), 3) for k in np.unique(cls)}
    cal["peak_direction_roads"] = int(((am != 0.5) | (pm != 0.5)).sum())
    ptr = np.cumsum([0] + [len(r) for r in routes])
    np.savez_compressed(f"{a.net}/background.npz", ptr=ptr, edges=np.concatenate([np.array(r, np.int32) for r in routes]),
                        ids=np.array(g.ids), **demand)
    v = F @ demand["d2h17"]
    json.dump({g.ids[i]: round(float(v[i])) for i in np.where(v > 0)[0]}, open(f"{a.net}/peak_flow.json", "w"))
    json.dump(cal, open(f"{a.net}/calibration.json", "w"), indent=1)
    print("background fit to all counts: ", cal["all_counts"])
    print("background fit, held-out roads:", cal["held_out"])


if __name__ == "__main__":
    main()
