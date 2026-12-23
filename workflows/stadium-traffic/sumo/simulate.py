#!/usr/bin/env python3
"""One scenario of one case: an ordinary day and the same day with a game, before and after it.

Both days share the same random everyday trips, so their difference is the game. SUMO's
mesoscopic model moves every vehicle; drivers choose routes on the traffic of the moment, the
way navigation apps do, so a run is one evening and never has to converge to an equilibrium:
the spread between evenings comes from the seeds and the sampled assumptions."""
import csv, gzip, json, math, os, shutil, subprocess, sys, time
import xml.etree.ElementTree as ET

import numpy as np

import common as C
import graph
import signals

S, M = C.CFG["simulation"], C.CFG["model"]
# the traffic model's settings, checked against the Highway Capacity Manual by benchmark.py
MESO = ["--mesosim", "--meso-tauff", str(M["meso_tau_s"]), "--meso-taujf", str(M["meso_tau_jam_free_s"]),
        "--meso-lane-queue", "true", "--meso-tls-penalty", str(M["tls_penalty"]),
        "--meso-tls-flow-penalty", str(M["tls_flow_penalty"]), "--meso-minor-penalty", "3"]


class Model:
    """What every simulation of one road network shares."""

    def __init__(self, netdir, roads):
        self.netdir, self.roads = netdir, roads
        self.net = f"{netdir}/{roads}.net.xml"
        self.g = graph.load(netdir, roads)
        b = np.load(f"{netdir}/background.npz")
        self.ptr, ed = b["ptr"], b["edges"]
        ids = b["ids"]
        self.edges = np.array([self.g.ix[e] for e in ids])[ed]
        self.bg = {k: b[k] for k in b.files if k[0] == "d" and k[1].isdigit()}
        self.pop = list(csv.DictReader(gzip.open(C.data("population.csv.gz"), "rt")))
        self.gate_tables()
        self.signals = signals.Signals(self.net, self.g)
        f = f"{netdir}/{roads}.budget.json"
        self.budget = json.load(open(f)) if os.path.exists(f) else None
        self.turns = {}

    def everyday_turns(self, hour):
        if hour not in self.turns:
            self.turns[hour] = signals.movements(self.ptr, self.edges, self.bg[hour])
        return self.turns[hour]

    def game_plan(self, road, outbound, hour, out):
        """Signals within a couple of miles of the site timed with these fans added, everyone on
        the fastest path between home and their lot; the rest keep their everyday timing."""
        from scipy.sparse.csgraph import dijkstra
        g = self.g
        flow = self.everyday_turns(hour).copy()
        peak = np.bincount(road, minlength=g.n) * M["peak_hour_share"]
        gates = g.gates_out if outbound else g.gates_in
        for gate, part in zip(gates, g.lanes[gates] / g.lanes[gates].sum()):
            d, nxt = dijkstra(g.matrix(g.t0, transpose=not outbound), indices=gate, return_predecessors=True)
            cars = peak * part
            for e in np.argsort(-np.where(np.isfinite(d), d, -1)):
                p = nxt[e]
                if p >= 0 and cars[e] > 0:
                    flow[(int(p), int(e)) if outbound else (int(e), int(p))] += cars[e]
                    cars[p] += cars[e]
        self.signals.write(self.everyday_turns("d2h17"), out, self.budget,
                           self.signals.near(M["event_control_miles"]), flow)

    def gate_tables(self):
        g = self.g
        cost = g.to_target(g.t0, g.gates_in).min(axis=0)
        la = np.array([float(p["lat"]) for p in self.pop])
        lo = np.array([float(p["lon"]) for p in self.pop])
        self.people = np.array([float(p["population"]) for p in self.pop])
        c = C.CFG["site"]["center"]
        self.miles = np.array([C.miles((a, b), c) for a, b in zip(la, lo)])
        inside = np.array([C.inside(a, b) for a, b in zip(la, lo)])
        ent = g.entries[np.isfinite(cost[g.entries])]
        exi = g.exits
        back = g.paths(g.t0, g.gates_out)[0].min(axis=0)
        # outside the area: the entry that gives the shortest trip from home, with some spread
        mph = np.where(g.cls[ent] == "motorway", 48.0, 27.0)
        d = np.array([[C.miles((a, b), g.mid[i]) for i in ent] for a, b in zip(la, lo)])
        t = d * 1.2 / mph * 60 + cost[ent] / 60
        self.p_in = np.exp(-(t - t.min(axis=1, keepdims=True)) / M["entry_spread_min"])
        self.p_in /= self.p_in.sum(axis=1, keepdims=True)
        mph = np.where(g.cls[exi] == "motorway", 48.0, 27.0)
        d = np.array([[C.miles((a, b), g.mid[i]) for i in exi] for a, b in zip(la, lo)])
        t = d * 1.2 / mph * 60 + np.where(np.isfinite(back[exi]), back[exi], 1e6) / 60
        self.p_out = np.exp(-(t - t.min(axis=1, keepdims=True)) / M["entry_spread_min"])
        self.p_out /= self.p_out.sum(axis=1, keepdims=True)
        self.ent, self.exi, self.inside = ent, exi, inside
        ok = np.isin(g.cls, ["tertiary", "secondary", "primary", "residential"]) & np.isfinite(cost) & np.isfinite(back)
        local = np.where(ok)[0]
        self.home = np.full(len(la), -1)
        for k in np.where(inside)[0]:
            dd = np.hypot((g.mid[local, 0] - la[k]) * 69, (g.mid[local, 1] - lo[k]) * 51.3)
            self.home[k] = local[np.argmin(dd)]
        self.cost_in, self.cost_out = cost, back

    def fans(self, case, rng):
        """Where each car's people live: a census tract, by population thinning with distance."""
        cars = int(round(case["attendance"] * case["drive_share"] / case["people_per_car"]))
        w = self.people * np.exp(-self.miles / case["fan_decay_miles"])
        return rng.choice(len(w), cars, p=w / w.sum())

    def edge_of(self, tract, rng, outbound):
        """The road each car enters or leaves the area on; its own street for those who live inside."""
        table, roads = (self.p_out, self.exi) if outbound else (self.p_in, self.ent)
        cum = table.cumsum(axis=1)
        pick = (cum[tract] < rng.random(len(tract))[:, None]).sum(axis=1).clip(0, len(roads) - 1)
        return np.where(self.inside[tract], self.home[tract], roads[pick])

    def kinds(self, case, n, rng):
        """What each car does: 0 parks on the site, 1 parks on a street or lot within walking
        distance, 2 drops its people at a gate and drives away (ride-hail). The lots take no more
        cars than they have spaces; the rest park off the site."""
        hail, off = int(round(n * case["ride_hail_share"])), int(round(n * case["park_offsite_share"]))
        spaces = int(case["parking_spaces"])
        if spaces:
            off = max(off, n - hail - spaces)
        kind = np.zeros(n, int)
        kind[:hail], kind[hail:hail + off] = 2, 1
        return rng.permutation(kind)

    def places(self):
        """Streets within walking distance where cars park off the site, and the public roads at
        the gates where ride-hail cars stop."""
        if not hasattr(self, "streets"):
            g = self.g
            lo, hi = M["offsite_miles"]
            d = np.array([C.miles(m, C.CFG["site"]["center"]) for m in g.mid])
            ok = np.isin(g.cls, ["residential", "tertiary", "secondary", "unclassified"]) & ~g.site & (d > lo) & (d < hi)
            ok &= np.isfinite(self.cost_in) & np.isfinite(self.cost_out)
            self.streets, self.street_p = np.where(ok)[0], g.len[ok] / g.len[ok].sum()
            drives = {i for i, e in enumerate(g.ids) if e.startswith("in0_")}
            self.curbs = np.array(sorted({int(a) for a, b in zip(g.a, g.b)
                                          if int(b) in drives and not g.site[a] and g.cls[a] != "motorway"}))
        return self.streets, self.street_p, self.curbs


def table_times(n, table, rng):
    """Hours drawn from rows of [from, to, share]."""
    t = np.array(table, float)
    k = rng.choice(len(t), n, p=t[:, 2] / t[:, 2].sum())
    return t[k, 0] + (t[k, 1] - t[k, 0]) * rng.random(n)


def beta_arrivals(n, lead, rng):
    """Hours before kickoff: a beta curve from 4.5 h before to 15 min after, with the given mean."""
    lo, hi = -0.25, 4.5
    m = (lead - lo) / (hi - lo)
    sd = 0.42 * lead / (hi - lo)
    k = m * (1 - m) / sd ** 2 - 1
    return lo + (hi - lo) * rng.beta(m * k, (1 - m) * k, n)


def everyday(model, sc, case, t0, t1, rng):
    out = []
    h = int(t0)
    while h < t1:
        share = min(h + 1, t1) - max(h, t0)
        x = model.bg[f"d{sc['dow'] % 7 + 1 if h >= 24 else sc['dow']}h{h % 24}"] if h < 24 or \
            f"d{sc['dow'] % 7 + 1}h0" in model.bg else model.bg[f"d{sc['dow']}h{h % 24}"]
        n = rng.poisson(x * case["background"] * share)
        j = np.repeat(np.arange(len(n)), n)
        out.append(np.stack([(max(h, t0) + share * rng.random(len(j))) * 3600, j], 1))
        h += 1
    v = np.concatenate(out)
    return v[np.argsort(v[:, 0], kind="stable")]


def write_routes(path, model, bg, trips):
    g, ids = model.g, model.g.ids
    lines = [(t, f'<vehicle id="b{i}" type="bg" route="{int(j)}" depart="{t:.0f}" departLane="best" departSpeed="max"/>\n')
             for i, (t, j) in enumerate(bg)] + trips
    lines.sort(key=lambda x: x[0])
    with open(path, "w") as f:
        f.write('<routes>\n<vType id="bg"/>\n<vType id="fan" vClass="hov"><param key="has.rerouting.device" value="true"/>'
                '<param key="has.tripinfo.device" value="true"/></vType>\n'
                '<vType id="hail"><param key="has.rerouting.device" value="true"/></vType>\n')
        for j in np.unique(bg[:, 1].astype(int)):
            r = model.edges[model.ptr[j]:model.ptr[j + 1]]
            f.write(f'<route id="{j}" edges="{" ".join(ids[e] for e in r)}"/>\n')
        f.writelines(x for _, x in lines)
        f.write("</routes>\n")


def extras(path, model, case, out):
    g = model.g
    v = gate_speed(case["gate_rate"])
    with open(path, "w") as f:
        f.write("<additional>\n")
        for i in g.gates_in:
            e = g.ids[i]
            lanes = " ".join(f"{e}_{k}" for k in range(g.lanes[i]))
            f.write(f'<variableSpeedSign id="vss_{e}" lanes="{lanes}"><step time="0" speed="{v:.2f}"/></variableSpeedSign>\n')
        p = f'period="{S["interval_s"]}" excludeEmpty="true"'
        f.write(f'<edgeData id="all" file="{out}/all.xml" {p}/>\n<edgeData id="bg" file="{out}/bg.xml" {p} vTypes="bg"/>\n')
        f.write("</additional>\n")


def gate_speed(rate):
    """Speed at which a mesoscopic lane passes this many cars an hour (headway = tau + length/speed)."""
    return 7.5 / max(3600.0 / rate - M["meso_tau_s"], 0.3)


def sumo(model, routes, add, t0, t1, case, seed, out):
    cmd = [C.binary("sumo"), "-n", model.net, "-r", routes, "-a", ",".join(add), *MESO,
           "-b", str(int(t0 * 3600)), "-e", str(int(t1 * 3600)), "--seed", str(seed),
           "--device.rerouting.probability", f"{case['nav_share']:.3f}", "--device.rerouting.period", "600",
           "--device.rerouting.adaptation-interval", "60",
           "--routing-algorithm", "CCH", "--weights.priority-factor", str(S["priority_factor"]),
           "--time-to-teleport", str(S["teleport_s"]), "--no-step-log", "--no-warnings",
           "--tripinfo-output", f"{out}/trips.xml", "--device.tripinfo.probability", "0",
           "--tripinfo-output.write-unfinished", "--tripinfo-output.write-undeparted",
           "--statistic-output", f"{out}/stats.xml", "--duration-log.statistics",
           "--ignore-route-errors"]
    with open(f"{out}/sumo.log", "w") as f:
        r = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT)
    if r.returncode:
        raise RuntimeError(f"sumo failed in {out}: " + open(f"{out}/sumo.log").read()[-600:])


def edge_data(path, g, t0, n, keys):
    d = {k: np.zeros((g.n, n), np.float32) for k in keys}
    k = -1
    for ev, e in ET.iterparse(path, events=("start", "end")):
        if ev == "start" and e.tag == "interval":
            k = int(round((float(e.get("begin")) - t0 * 3600) / S["interval_s"]))
        elif ev == "end" and e.tag == "edge":
            i = g.ix.get(e.get("id"))
            if i is not None and 0 <= k < n:
                for key in keys:
                    v = e.get(key)
                    if v is not None:
                        d[key][i, k] = float(v)
            e.clear()
        elif ev == "end" and e.tag == "interval":
            e.clear()
    return d


def run_phase(model, sc, case, phase, game, seed, work):
    """Simulate one window of one day; returns the per-road, per-quarter-hour measures."""
    out = os.path.abspath(f"{work}/{phase}_{'game' if game else 'base'}")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    g = model.g
    anchor = sc["kickoff"] + (S["game_h"] if phase == "departure" else 0)
    w = S[f"{phase}_window_h"]
    t0, t1 = anchor + w[0], anchor + w[1]
    n = int(round((t1 - t0) * 3600 / S["interval_s"]))
    bg = everyday(model, sc, case, t0, t1, np.random.default_rng([seed, 1 if phase == "arrival" else 2]))
    rng = np.random.default_rng([seed, 3 if phase == "arrival" else 4])
    trips = []
    plan = f"{model.netdir}/{model.roads}.timed.add.xml"
    if game:
        leaving = phase == "departure"
        tract = model.fans(case, rng)
        road = model.edge_of(tract, rng, leaving)
        cars = len(road)
        public = case["report_timing"] >= 0.5
        if leaving:
            late = table_times(cars, C.CFG["report"]["departure_h_after"], rng) if public else rng.gamma(2.2, case["exit_mean_h"] / 2.2, cars)
            want = anchor + late
        else:
            lead = table_times(cars, C.CFG["report"]["arrival_h_before"], rng) if public else beta_arrivals(cars, case["arrival_lead_h"], rng)
            want = anchor - lead
        gates = g.gates_out if leaving else g.gates_in
        # every car that parks on the site has a pass for one lot, as many per lot as it has gate lanes
        lot = rng.choice(gates, cars, p=g.lanes[gates] / g.lanes[gates].sum())
        kind = model.kinds(case, cars, rng)
        streets, street_p, curbs = model.places()
        street = rng.choice(streets, cars, p=street_p)
        curb = rng.choice(curbs, cars)
        back = model.edge_of(tract, rng, not leaving)
        # arriving, fans allow for their free-flow drive plus a fifth; so do the cars that pick up
        ahead = np.maximum(want * 3600 - 1.2 * model.cost_in[road], t0 * 3600)
        ids = g.ids
        for i in range(cars):
            if kind[i] == 2:
                a, b = (back[i], road[i]) if leaving else (road[i], back[i])
                trips.append((ahead[i] if not leaving else max(want[i] * 3600 - 1.2 * model.cost_in[a], t0 * 3600),
                              f'<trip id="h{i}" type="hail" from="{ids[a]}" to="{ids[b]}" via="{ids[curb[i]]}" '))
                continue
            place = lot[i] if kind[i] == 0 else street[i]
            tag = "fn"[kind[i]]
            if leaving:
                trips.append((want[i] * 3600, f'<trip id="{tag}{i}" type="fan" from="{ids[place]}" to="{ids[road[i]]}" '))
            else:
                trips.append((ahead[i], f'<trip id="{tag}{i}" type="fan" from="{ids[road[i]]}" to="{ids[place]}" '))
        trips = [(t, f'{x}depart="{t:.0f}" departLane="best" departSpeed="max"/>\n') for t, x in trips]
        plan = f"{out}/signals.xml"
        model.game_plan(road[kind != 1], leaving, f"d{sc['dow']}h{int(anchor + (-2 if phase == 'arrival' else 1)) % 24}", plan)
    write_routes(f"{out}/routes.xml", model, bg, trips)
    extras(f"{out}/extras.xml", model, case, out)
    sumo(model, f"{out}/routes.xml", [plan, f"{out}/extras.xml"], t0, t1, case, seed, out)
    d = edge_data(f"{out}/all.xml", g, t0, n, ("speed", "density", "entered", "left", "traveltime"))
    b = edge_data(f"{out}/bg.xml", g, t0, n, ("timeLoss", "departed"))
    d["bg_loss"], d["bg_departed"] = b["timeLoss"], b["departed"]
    st = {k: dict(v.attrib) for v in ET.parse(f"{out}/stats.xml").getroot() for k in [v.tag]}
    fans = []
    if game:
        for _, e in ET.iterparse(f"{out}/trips.xml"):
            if e.tag == "tripinfo":
                fans.append((float(e.get("depart")), float(e.get("arrival")), float(e.get("departDelay")),
                             float(e.get("duration")), float(e.get("timeLoss")), e.get("id")[0] == "n"))
                e.clear()
    d["fans"] = np.array(fans, float).reshape(-1, 6)
    d["wanted"] = want * 3600 if game else np.zeros(0)
    d["cars"] = np.bincount(kind, minlength=3).tolist() if game else [0, 0, 0]
    d["stats"], d["t0"], d["n"] = st, t0, n
    d["anchor"] = anchor
    if not os.environ.get("KEEP"):
        for f in ("routes.xml", "all.xml", "bg.xml", "trips.xml"):
            os.remove(f"{out}/{f}")
    return d


def time_signals(netdir):
    """Everyday signal plans for both networks."""
    for roads in ("existing", "ramps"):
        m = Model(netdir, roads)
        load, budget = m.signals.write(m.everyday_turns("d2h17"), f"{netdir}/{roads}.timed.add.xml")
        json.dump(budget, open(f"{netdir}/{roads}.budget.json", "w"))
        load = np.array(list(load.values()))
        print(f"signals: {len(load)} on the {roads} network; on an ordinary evening peak {np.mean(load > 1):.0%} "
              f"are over their critical capacity, median load {np.median(load):.2f}; "
              f"{len(m.signals.near(M['event_control_miles']))} are retimed on game days")


if __name__ == "__main__":
    time_signals(sys.argv[1])
