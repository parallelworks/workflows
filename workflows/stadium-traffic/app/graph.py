"""The road network as arrays: edges, the turns between them, and shortest paths over both."""
import json

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

import common as C


class Graph:
    def __init__(self, net_file, info):
        net = C.sumolib().net.readNet(net_file)
        self.ids = [e.getID() for e in net.getEdges()]
        self.ix = {e: i for i, e in enumerate(self.ids)}
        n = self.n = len(self.ids)
        self.info = [info[e] for e in self.ids]
        self.cls = np.array([i["cls"] for i in self.info])
        self.len = np.array([i["len"] for i in self.info])
        self.speed = np.array([i["speed"] for i in self.info])
        self.cap = np.array([i["cap"] for i in self.info], float)
        self.lanes = np.array([i["lanes"] for i in self.info])
        self.signal = np.array([i["signal"] for i in self.info])
        self.mid = np.array([i["shape"][len(i["shape"]) // 2] for i in self.info])
        self.t0 = self.len / self.speed + np.where(self.signal, C.CFG["model"]["signal_delay_s"], 1.0) * \
            (self.cls != "motorway")
        a, b = [], []
        for e in net.getEdges():
            for o in e.getOutgoing():
                a.append(self.ix[e.getID()])
                b.append(self.ix[o.getID()])
        self.a, self.b = np.array(a), np.array(b)
        frm = np.array([i["from"] for i in self.info])
        to = np.array([i["to"] for i in self.info])
        # a U-turn at a dead end does not make the road continue
        uturn = (frm[self.a] == to[self.b]) & (to[self.a] == frm[self.b])
        has_in, has_out = np.zeros(n, bool), np.zeros(n, bool)
        has_in[self.b[~uturn]] = True
        has_out[self.a[~uturn]] = True
        site = np.char.startswith(self.cls.astype(str), "site")
        # only the roads cut by the study area's edge are entries and exits, not dead-end streets
        def rim(end):
            return np.array([C.rim_miles(*i["shape"][end]) < 1.1 for i in self.info])
        through = np.isin(self.cls, ["motorway", "trunk", "primary", "secondary", "tertiary"])
        self.entries = np.where(~has_in & rim(0) & through)[0]
        self.exits = np.where(~has_out & rim(-1) & through)[0]
        self.gates_in = np.array([i for i, e in enumerate(self.ids) if e.startswith("in_")])
        self.gates_out = np.array([i for i, e in enumerate(self.ids) if e.startswith("out_")])
        self.site = site

    def matrix(self, times, transpose=False):
        a, b = (self.b, self.a) if transpose else (self.a, self.b)
        w = times[b] if not transpose else times[b]
        return csr_matrix((np.maximum(w, 1e-3), (a, b)), shape=(self.n, self.n))

    def paths(self, times, sources):
        """Cost from the start of each source edge to the end of every edge, and predecessors."""
        d, p = dijkstra(self.matrix(times), indices=sources, return_predecessors=True)
        return d + times[np.asarray(sources)][:, None], p

    def to_target(self, times, targets):
        """Cost from the start of every edge to the end of the nearest target edge."""
        d = dijkstra(self.matrix(times, transpose=True), indices=targets)
        d = d + times[np.asarray(targets)][:, None]
        return d

    @staticmethod
    def trace(pred, src, dst):
        r = [dst]
        while dst != src:
            dst = pred[dst]
            if dst < 0:
                return None
            r.append(dst)
        return r[::-1]


def load(netdir, name):
    info = json.load(open(f"{netdir}/edges.json"))[name]
    return Graph(f"{netdir}/{name}.net.xml", info)
