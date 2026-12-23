#!/usr/bin/env python3
"""Green time for every signalized turn, by critical-movement analysis.

Signal timing plans are not public and phase plans guessed from a map are poor at large
junctions, so each signal is reduced to what the mesoscopic model uses: the share of the cycle
each movement is green. For each street the critical demand is the larger of (through + opposing
left) in the two directions, the planning method of the Highway Capacity Manual; the streets
share the usable cycle in proportion to it. Times are set for an ordinary weekday evening peak;
on game days the signals near the site are timed again with the fans added, the stand-in for
police control."""
import collections
import math

import numpy as np

import common as C

M = C.CFG["model"]


def movements(routes_ptr, routes_edges, weights):
    """Vehicles per hour on every turn (edge, next edge), from weighted routes."""
    n = np.diff(routes_ptr)
    w = np.repeat(weights, n)
    a, b = routes_edges[:-1], routes_edges[1:]
    last = np.zeros(len(routes_edges), bool)
    last[routes_ptr[1:] - 1] = True
    ok = ~last[:-1]
    key = a[ok].astype(np.int64) << 32 | b[ok].astype(np.int64)
    u, inv = np.unique(key, return_inverse=True)
    v = np.bincount(inv, weights=w[:-1][ok])
    return collections.Counter({(int(k >> 32), int(k & 0xFFFFFFFF)): float(x) for k, x in zip(u, v)})


class Signals:
    """The signals of one network: what each controls, and green times for given traffic."""

    def __init__(self, net_file, g):
        self.g = g
        self.lights = {i["to"] for i in g.info if i["signal"]}
        self.links, self.size, self.center = {}, {}, {}
        net = C.sumolib().net.readNet(net_file, withPrograms=True)
        for tls in net.getTrafficLights():
            links, size = {}, 0
            for a, b, k in tls.getConnections():
                e, f = a.getEdge(), b.getEdge()
                con = next((c for c in e.getOutgoing().get(f, []) if c.getTLLinkIndex() == k), None)
                links[k] = (a.getID(), (g.ix[e.getID()], g.ix[f.getID()]), con.getDirection() if con else "s")
                size = max(size, k + 1)
            if links:
                i = tls.getID()
                self.links[i], self.size[i] = links, size
                self.center[i] = g.info[next(iter(links.values()))[1][0]]["shape"][-1]

    def near(self, miles):
        c = C.CFG["site"]["center"]
        return {i for i, p in self.center.items() if C.miles(p, c) < miles}

    def write(self, flow, out, budget=None, retime=None, retimed_flow=None):
        """One SUMO additional file with every signal timed for `flow`, except those in `retime`,
        timed for `retimed_flow`. Returns each signal's critical load on its mapped lanes (1 =
        the cycle is full) and its budget: the share of the cycle its movements may take in
        total. The budget is raised above the textbook value only where the everyday traffic
        the state counts would not fit, which means turn lanes are missing from the map; game
        plans reuse it."""
        rows, load, budgets = [], {}, {}
        for i, links in self.links.items():
            f = retimed_flow if retime and i in retime else flow
            text, load[i], budgets[i] = self.time(i, links, f, budget[i] if budget else None)
            rows += text
        with open(out, "w") as fh:
            fh.write("<additional>\n" + "\n".join(rows) + "\n</additional>\n")
        return load, budgets

    def time(self, name, links, flow, given):
        g, lights = self.g, self.lights
        cyc, usable = M["cycle_s"], 1 - 4 * M["lost_s_per_phase"] / M["cycle_s"]
        lanes_of = collections.Counter(m for _, m, _ in links.values())
        head = {}
        for _, m, _ in links.values():
            (a, b), (c, d) = g.info[m[0]]["shape"][-2:]
            head[m[0]] = math.atan2(c - a, (d - b) * 0.74)
        main = max(head, key=lambda e: g.cap[e])
        # turns that share a lane share its green, so demand is counted by lane
        lane, left_only, road = collections.Counter(), {}, {}
        for ln, m, t in links.values():
            lane[ln] += flow.get(m, 0) / lanes_of[m] / M["saturation_flow"]
            left_only[ln] = left_only.get(ln, True) and t in "lLt"
            road[ln] = m[0]
        # a short link between two signals is cleared by the green of the one before it; timing it
        # twice would lock the junction, so those stay open
        inner = {ln for ln, e in road.items() if g.len[e] < M["signal_pair_m"] and g.info[e]["from"] in lights}
        crit, side, where = {}, {}, {}
        for ln, v in lane.items():
            if ln in inner:
                continue
            turn = head[road[ln]] - head[main]
            axis = int(abs(math.cos(turn)) < 0.7)
            way = (math.sin(turn) if axis else math.cos(turn)) > 0
            key = where[ln] = (axis, way, "l" if left_only[ln] else "s")
            side[key] = max(side.get(key, 0), v)
        for axis in (0, 1):
            crit[axis] = max(side.get((axis, w, "s"), 0) + side.get((axis, not w, "l"), 0) for w in (True, False))
        total = sum(crit.values())
        mine = given if given else max(usable, M["spare_capacity"] * total)
        # each street's time is split, in both directions, between through traffic and the left
        # turns that oppose it, so a movement with little traffic still gets what is left over
        least = M["min_green_s"] / cyc
        share = {}
        for axis in (0, 1):
            own = max(mine * crit[axis] / total if total > 0 else mine / 2, 2 * least)
            for w in (True, False):
                thr, opp = (axis, w, "s"), (axis, not w, "l")
                if opp not in side:
                    share[thr] = own
                    continue
                # a ramp that ends in turn lanes only has no through traffic to share with
                if thr not in side:
                    share[opp] = own
                    continue
                part = side[opp] / max(side[opp] + side.get(thr, 0), 1e-9)
                share[opp] = min(max(own * part, least), own - least)
                share[thr] = own - share[opp]
        green = {}
        for k, (ln, m, t) in links.items():
            if ln in inner:
                green[k] = cyc
                continue
            v = share[where[ln]]
            if all(u in "rR" for l2, _, u in links.values() if l2 == ln):
                v += M["right_on_red"]
            green[k] = min(max(v * cyc, M["min_green_s"]), 0.92 * cyc)
        cuts = sorted({round(v) for v in green.values()} | {cyc})
        rows, t = [f'<tlLogic id="{name}" type="static" programID="timed" offset="0">'], 0
        for c in cuts:
            state = "".join("G" if k in green and green[k] >= c - 0.5 else "r" for k in range(self.size[name]))
            rows.append(f'  <phase duration="{c - t}" state="{state}"/>')
            t = c
        return rows + ["</tlLogic>"], total / usable, mine
