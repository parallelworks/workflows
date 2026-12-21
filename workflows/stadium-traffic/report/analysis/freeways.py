"""Ordinary-day speeds and flows on the freeways in the simulated runs, per quarter hour."""
import glob, json, re, sys
import numpy as np
study, model = sys.argv[1:3]
E = json.load(open(f"{model}/edges.json"))["existing"]
made = json.load(open(f"{study}/site/study.json"))
sim = made["simulation"]
def pick(ref, axis_dir, box):
    """motorway edges of a route heading one way (dlat, dlon sign) inside a box (lat0, lat1, lon0, lon1)"""
    out = []
    for e, i in E.items():
        if i["cls"] != "motorway" or not re.search(rf"\b{ref}\b", i["ref"]): continue
        a, b = i["shape"][0], i["shape"][-1]
        m = i["shape"][len(i["shape"]) // 2]
        d = (b[0] - a[0], b[1] - a[1])
        if d[axis_dir[0]] * axis_dir[1] <= 0 or abs(d[axis_dir[0]]) < abs(d[1 - axis_dir[0]]) * 0.5: continue
        if box[0] <= m[0] <= box[1] and box[2] <= m[1] <= box[3]: out.append(e)
    return out
SEG = {"I-90 WB": pick("I 90", (1, -1), (41.97, 42.10, -88.125, -87.89)),
       "I-90 EB": pick("I 90", (1, 1), (41.97, 42.10, -88.125, -87.89)),
       "IL-53/I-290 NB": pick("(IL 53|I 290)", (0, 1), (42.00, 42.16, -88.06, -88.00)),
       "IL-53/I-290 SB": pick("(IL 53|I 290)", (0, -1), (42.00, 42.16, -88.06, -88.00)),
       "I-294 NB": pick("I 294", (0, 1), (41.97, 42.10, -87.92, -87.85)),
       "I-294 SB": pick("I 294", (0, -1), (41.97, 42.10, -87.92, -87.85))}
def cross(ref, at, way):
    out = []
    for e, i in E.items():
        if i["cls"] != "motorway" or not re.search(rf"\b{ref}\b", i["ref"]): continue
        for a, b in zip(i["shape"], i["shape"][1:]):
            if (a[1] - at) * (b[1] - at) <= 0 and a[1] != b[1] and (b[1] - a[1]) * way > 0 and 41.97 < a[0] < 42.1:
                out.append(e); break
    return out
SCREEN = {"I-90 WB at -88.005": cross("I 90", -88.005, -1), "I-90 EB at -88.005": cross("I 90", -88.005, 1),
          "I-90 WB at -88.06": cross("I 90", -88.06, -1), "I-90 EB at -88.06": cross("I 90", -88.06, 1)}
res = {}
for sc in ("monday_night", "thursday_night", "sunday_noon"):
    start = made["scenarios"][sc]["kickoff"] + sim["arrival_window_h"][0] + sim["warmup_h"]
    sp = {k: [] for k in SEG}; fl = {k: [] for k in SCREEN}; mph_area = []
    for f in sorted(glob.glob(f"{study}/cases/case_*/{sc}.existing.npz")):
        u = json.load(open(f[:-4] + ".json"))
        z = np.load(f); ix = {e: i for i, e in enumerate(z["ids"])}
        t, v = z["arrival_t_base"], z["arrival_v_base"]
        for k, es in SEG.items():
            ii = [ix[e] for e in es]
            L = np.array([E[e]["len"] for e in es])
            sp[k].append(L.sum() / t[ii].sum(axis=0) * 2.237)
        for k, es in SCREEN.items():
            fl[k].append(v[[ix[e] for e in es]].sum(axis=0) * 4.0)
        mph_area.append(u["arrival"]["area"]["ordinary_mph_min"])
    res[sc] = {"start_h": start, "cases": len(mph_area),
               "speed_mph_median": {k: np.round(np.median(v, axis=0), 1).tolist() for k, v in sp.items()},
               "speed_mph_p15": {k: np.round(np.percentile(v, 15, axis=0), 1).tolist() for k, v in sp.items()},
               "flow_vph_median": {k: np.round(np.median(v, axis=0)).tolist() for k, v in fl.items()},
               "miles": {k: round(sum(E[e]["len"] for e in es) / 1609, 1) for k, es in SEG.items()},
               "area_min_mph": sorted(mph_area)}
json.dump(res, sys.stdout)
