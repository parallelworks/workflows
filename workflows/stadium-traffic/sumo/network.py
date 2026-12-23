#!/usr/bin/env python3
"""Build the road network from the OpenStreetMap snapshot and match the state's
traffic counts to it.

Writes, under --out:
  existing.net.xml, ramps.net.xml   the SUMO networks (today's roads; plus direct IL-53 ramps)
  edges.json                        per network: name, class, lanes, speed, length, capacity, shape
  counts.csv                        one row per counted direction or ramp: edge, AADT, year, road,
                                    share of trucks
"""
import argparse, csv, glob, gzip, json, math, os, re, subprocess, sys
import xml.etree.ElementTree as ET

import common as C


def sh(cmd, log):
    with open(log, "a") as f:
        r = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT)
    if r.returncode:
        sys.exit(f"::error::{os.path.basename(cmd[0])} failed, see {log}")


def base_net(osm, out, log):
    sh([C.binary("netconvert"), "--osm-files", osm, "-t", C.data("us.typ.xml"), "-o", out,
        "--geometry.remove", "--roundabouts.guess", "--ramps.guess", "--junctions.join",
        "--tls.guess-signals", "--tls.discard-simple", "--tls.join", "--tls.default-type", "static",
        "--tls.cycle.time", "120", "--osm.turn-lanes", "--no-turnarounds.except-deadend",
        "--keep-edges.in-geo-boundary", ",".join(str(v) for p in C.CFG["network"]["boundary"] for v in p), "--keep-edges.components", "1",
        "--output.street-names", "--output.original-names", "--no-internal-links",
        "--aggregate-warnings", "5"], log)


def rebuild(net_file, out, log, lanes={}, nodes=(), edges=(), touched=()):
    """Rebuild a network with new lane counts, nodes and edges. A road's turns are guessed only
    when none is given, so all of them are dropped for roads that lead into a change."""
    pre = out + ".plain"
    sh([C.binary("netconvert"), "-s", net_file, "--plain-output-prefix", pre,
        "--output.street-names", "--output.original-names", "--aggregate-warnings", "5"], log)
    t = ET.parse(pre + ".nod.xml")
    for n in nodes:
        ET.SubElement(t.getroot(), "node", n)
    t.write(pre + ".nod.xml")
    t = ET.parse(pre + ".edg.xml")
    redo = set(lanes)
    for e in t.getroot().findall("edge"):
        if e.get("to") in touched:
            redo.add(e.get("id"))
        if e.get("id") in lanes:
            e.set("numLanes", str(lanes[e.get("id")]))
            keep = e.find("lane/param")
            for c in list(e):
                if c.tag == "lane":
                    e.remove(c)
            if keep is not None:
                for i in range(lanes[e.get("id")]):
                    ET.SubElement(e, "lane", index=str(i)).append(keep)
    for e in edges:
        ET.SubElement(t.getroot(), "edge", e)
    t.write(pre + ".edg.xml")
    t = ET.parse(pre + ".con.xml")
    redo |= {c.get("from") for c in t.getroot() if c.get("to") in lanes}
    for c in list(t.getroot()):
        if c.get("from") in redo:
            t.getroot().remove(c)
    t.write(pre + ".con.xml")
    sh([C.binary("netconvert"), "-n", pre + ".nod.xml", "-e", pre + ".edg.xml", "-x", pre + ".con.xml",
        "-t", pre + ".typ.xml," + C.data("us.typ.xml"), "-o", out, "--no-internal-links",
        "--tls.default-type", "static", "--tls.cycle.time", "120", "--no-turnarounds.except-deadend", "--offset.disable-normalization",
        "--output.street-names", "--output.original-names", "--aggregate-warnings", "5"], log)
    for f in glob.glob(pre + ".*"):
        os.remove(f)


def continuity(info):
    """Short stretches tagged with fewer lanes than the same road has around them, within 1 km."""
    roads = {}
    for e, i in info.items():
        if i["name"] and i["cls"] not in ("residential", "unclassified", "living_street") and "link" not in i["cls"]:
            (a, b), (c, d) = i["shape"][0], i["shape"][-1]
            h = math.atan2(c - a, (d - b) * 0.74)
            roads.setdefault((i["name"], i["cls"]), []).append((e, i["shape"][0], h, i["len"], i["lanes"]))
    out = {}
    for segs in roads.values():
        for e, p, h, L, n in segs:
            if L > 250:
                continue
            near = sorted((m, l) for x, q, k, l, m in segs if math.cos(k - h) > 0.5 and C.miles(p, q) < 0.6)
            half, run = sum(l for _, l in near) / 2, 0
            for m, l in near:
                run += l
                if run >= half:
                    break
            if n < m:
                out[e] = m
    return out


def nearest_node(net, lat, lon, want=None):
    x, y = net.convertLonLat2XY(lon, lat)
    best = min((math.hypot(n.getCoord()[0] - x, n.getCoord()[1] - y), n.getID())
               for n in net.getNodes() if want is None or want(n))
    if best[0] > 80:
        sys.exit(f"::error::no junction within 80 m of {lat},{lon} (nearest {best[0]:.0f} m): "
                 "the road snapshot changed, update the gates in config.json")
    return best[1]


def motorway_node(net, lat, lon, heading):
    """A node on the IL-53 carriageway that runs in this compass heading."""
    def ok(n):
        for e in n.getIncoming():
            if e.getType() == "highway.motorway":
                (x0, y0), (x1, y1) = e.getShape()[-2:]
                h = math.degrees(math.atan2(x1 - x0, y1 - y0)) % 360
                if min(abs(h - heading), 360 - abs(h - heading)) < 60 and \
                        any(o.getType() == "highway.motorway" for o in n.getOutgoing()):
                    return True
        return False
    x, y = net.convertLonLat2XY(lon, lat)
    d, i = min((math.hypot(n.getCoord()[0] - x, n.getCoord()[1] - y), n.getID())
               for n in net.getNodes() if ok(n))
    if d > 500:
        sys.exit(f"::error::no IL-53 junction within 500 m of {lat},{lon}")
    return i


def add_site(net_file, out, log, ramps):
    """Parking lots as dead-end edges behind gate lanes, joined to today's driveways;
    with ramps, two-lane direct ramps between IL-53 and a west lot as well. Only fans' cars (the
    simulator's class "hov") may use them, or everyday drivers would cut through the lots."""
    net = C.sumolib().net.readNet(net_file)
    s = C.CFG["site"]
    nod, edg, touched = [], [], set()
    for g in s["gates"] + (s["ramp_gates"] if ramps else []):
        i, lanes = g["id"], str(g["lanes"])
        x, y = net.convertLonLat2XY(g["lot"][1], g["lot"][0])
        if "ramp_heading" in g:
            off = motorway_node(net, *g["exit_at"], g["ramp_heading"])
            on = motorway_node(net, *g["entry_at"], g["ramp_heading"])
            speed = "15.6"
        else:
            off = on = nearest_node(net, *g["at"])
            speed = "8.9"
        touched |= {off, on}
        mx, my = [(a + b) / 2 for a, b in zip((x, y), net.getNode(off).getCoord())]
        nod += [dict(id=f"lot_{i}", x=f"{x:.1f}", y=f"{y:.1f}", type="dead_end"),
                dict(id=f"pre_{i}", x=f"{mx:.1f}", y=f"{my:.1f}", type="priority")]
        # the driveway, then the gate lanes, whose speed sets how many cars they admit per hour
        edg += [{"id": f"in0_{i}", "from": off, "to": f"pre_{i}", "numLanes": lanes, "speed": speed,
                 "type": "site.drive", "priority": "5", "allow": "hov"},
                {"id": f"in_{i}", "from": f"pre_{i}", "to": f"lot_{i}", "numLanes": lanes,
                 "speed": str(s["gate_speed"]), "type": "site.gate", "priority": "5", "allow": "hov"},
                {"id": f"out_{i}", "from": f"lot_{i}", "to": on, "numLanes": lanes, "speed": speed,
                 "type": "site.drive", "priority": "5", "allow": "hov"}]
    rebuild(net_file, out, log, nodes=nod, edges=edg, touched=touched)


def osm_tags(osm):
    tags = {}
    for _, e in ET.iterparse(osm):
        if e.tag == "way":
            tags[e.get("id")] = {t.get("k"): t.get("v") for t in e.findall("tag")}
            e.clear()
    return tags


def describe(net, tags):
    out = {}
    for e in net.getEdges():
        ways = [w for w in (e.getLanes()[0].getParam("origId") or "").split() if w.strip("-").isdigit()]
        t = {}
        for w in ways:
            t = tags.get(w.lstrip("-"), {})
            if t.get("name") or t.get("ref"):
                break
        cls = e.getType().split("|")[0].replace("highway.", "")
        signal = e.getToNode().getType().startswith("traffic_light")
        out[e.getID()] = {
            "name": t.get("name") or t.get("ref") or ("Parking gate" if cls.startswith("site") else ""),
            "ref": t.get("ref", ""), "cls": cls, "lanes": e.getLaneNumber(),
            "speed": round(e.getSpeed(), 2), "len": round(e.getLength(), 1),
            "from": e.getFromNode().getID(), "to": e.getToNode().getID(), "signal": signal,
            "cap": C.capacity(cls, e.getLaneNumber()),
            "shape": [[round(v, 5) for v in net.convertXY2LonLat(*p)[::-1]] for p in e.getShape()],
        }
    return out


WORDS = {"rd", "road", "st", "street", "ave", "av", "avenue", "dr", "drive", "ln", "lane", "pkwy",
         "parkway", "hwy", "highway", "expwy", "expressway", "expy", "blvd", "boulevard", "ct", "pl",
         "place", "tollway", "memorial", "north", "south", "east", "west", "n", "s", "e", "w", "the"}


def words(name):
    return {w for w in re.sub(r"[^a-z0-9 ]", " ", (name or "").lower()).split() if w not in WORDS}


def refs(text):
    """IL 53, I 90, US 14;IL 58 -> {53, 90, 14, 58}"""
    return {int(n) for n in re.findall(r"\d+", text or "")}


def match_counts(net, info, geojson):
    """The count on a road goes to the network edges that lie on it, run parallel to it and
    carry its name or route number; one edge per direction and count (the longest)."""
    feats = json.load(gzip.open(geojson))["features"]
    rows, seen = [], {}
    cells = {}
    size = 200.0
    for e in net.getEdges():
        i = info[e.getID()]
        if i["cls"].startswith("site") or i["len"] < 15:
            continue
        sh_ = e.getShape()
        m = C.point_at(sh_, 0.5)
        cells.setdefault((int(m[0][0] // size), int(m[0][1] // size)), []).append((e.getID(), m))
    for f in feats:
        p = f["properties"]
        if not p["AADT"] or p["AADT"] < 300:
            continue
        g = f["geometry"]
        lines = g["coordinates"] if g["type"] == "MultiLineString" else [g["coordinates"]]
        route = p["MARKED_NAM"].strip()
        num = int(route[1:]) if route[1:].isdigit() else None
        interstate = route.startswith("I")
        w = words(p["ROAD_NAME"])
        ramp = re.search(r"\b(to|ramp|c/d|exit)\b", (p["ROAD_NAME"] or "").lower())
        if ramp or (not w and num is None):
            continue
        found = {}
        for line in lines:
            xy = [net.convertLonLat2XY(*c[:2]) for c in line]
            for a, b in zip(xy, xy[1:]):
                L = math.dist(a, b)
                if L < 1:
                    continue
                head = math.atan2(b[1] - a[1], b[0] - a[0])
                near = set()
                for k in range(int(L // 100) + 2):
                    q = min(1.0, k * 100 / L)
                    cx, cy = a[0] + q * (b[0] - a[0]), a[1] + q * (b[1] - a[1])
                    for dx in (-1, 0, 1):
                        for dy in (-1, 0, 1):
                            near.add((int(cx // size) + dx, int(cy // size) + dy))
                for c in near:
                    for eid, (mid, ang) in cells.get(c, ()):
                        i = info[eid]
                        mw = i["cls"] == "motorway"
                        if mw != (interstate or num in (53, 390) and p["AADT"] > 45000):
                            continue
                        if i["cls"].endswith("_link"):
                            continue
                        if not ((num is not None and num in refs(i["ref"])) or (w and w & words(i["name"]))):
                            continue
                        dis, along = C.seg_dist(mid, a, b)
                        turn = abs((ang - head + math.pi / 2) % math.pi - math.pi / 2)
                        if dis > (45 if mw else 22) or turn > 0.45:
                            continue
                        d = round(math.cos(ang - head))
                        if d not in found or i["len"] > info[found[d]]["len"]:
                            found[d] = eid
        if not found:
            continue
        top = max(found.values(), key=lambda e: info[e]["cap"])
        if p["AADT"] / 2 * 0.08 > 1.5 * max(info[top]["cap"], 1800 if info[top]["cls"] != "residential" else 0):
            print(f"count dropped as implausible: {p['ROAD_NAME'].strip()} {p['AADT']}/day on "
                  f"{info[top]['lanes']} lane(s) each way (OBJECTID {p['OBJECTID']})")
            continue
        for eid in found.values():
            r = {"edge": eid, "aadt_dir": p["AADT"] / 2 if len(found) == 2 or not one_way(info, eid) else p["AADT"],
                 "aadt": p["AADT"], "year": p["AADT_YR"], "road": p["ROAD_NAME"].strip() or route,
                 "route": route, "cls": "freeway" if info[eid]["cls"] == "motorway" else "arterial",
                 "objectid": p["OBJECTID"], "trucks": truck_share(p)}
            if eid not in seen or p["AADT_YR"] > seen[eid]["year"]:
                seen[eid] = r
    ramps = match_ramps(net, info, feats, cells, size)
    return list(seen.values()) + ramps, len(feats)


def truck_share(p):
    """Heavy commercial vehicles over all vehicles, where the state counted them."""
    return round(min(p.get("HCV_AADT") or 0, 0.4 * p["AADT"]) / p["AADT"], 4)


def match_ramps(net, info, feats, cells, size):
    """A ramp's count goes to the ramp of the network that runs along the middle of its line.
    Two counts on one ramp, or a count far beyond what its lanes carry, mean the lines do not
    correspond (a collector road drawn as one ramp), and both are left out."""
    hits = {}
    reach = C.CFG["model"]["ramp_count_miles"]
    for f in feats:
        p = f["properties"]
        name = (p["ROAD_NAME"] or "").strip()
        if not p["AADT"] or p["AADT"] < 300 or not re.search(r"\b(to|ramp)\b", name.lower()):
            continue
        g = f["geometry"]
        lines = g["coordinates"] if g["type"] == "MultiLineString" else [g["coordinates"]]
        line = max(lines, key=len)
        # near the site only: the big interchanges farther out are drawn too differently to match
        if len(line) < 2 or C.miles(line[len(line) // 2][1::-1], C.CFG["site"]["center"]) > reach:
            continue
        xy = [net.convertLonLat2XY(*c[:2]) for c in line]
        votes = {}
        for frac in (0.35, 0.5, 0.65):
            q, head = C.point_at(xy, frac)
            best = None
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for eid, (mid, ang) in cells.get((int(q[0] // size) + dx, int(q[1] // size) + dy), ()):
                        if not info[eid]["cls"].endswith("_link"):
                            continue
                        sh = net.getEdge(eid).getShape()
                        d = min(C.seg_dist(q, a, b)[0] for a, b in zip(sh, sh[1:]))
                        turn = abs((ang - head + math.pi) % (2 * math.pi) - math.pi)
                        if d < 18 and turn < 0.6 and (best is None or d < best[0]):
                            best = (d, eid)
            if best:
                votes[best[1]] = votes.get(best[1], 0) + (2 if frac == 0.5 else 1)
        if votes:
            eid = max(votes, key=votes.get)
            hits.setdefault(eid, []).append(p)
    rows = []
    for eid, ps in hits.items():
        p = max(ps, key=lambda q: q["AADT_YR"])
        if len({q["ROAD_NAME"].strip() for q in ps}) > 1 or p["AADT"] * 0.08 > 1.5 * info[eid]["cap"]:
            continue
        rows.append({"edge": eid, "aadt_dir": p["AADT"], "aadt": p["AADT"], "year": p["AADT_YR"],
                     "road": p["ROAD_NAME"].strip(), "route": p["MARKED_NAM"].strip(), "cls": "ramp",
                     "objectid": p["OBJECTID"], "trucks": truck_share(p)})
    return rows


def one_way(info, eid):
    e = info[eid]
    return e["cls"] != "motorway" and not any(
        o["from"] == e["to"] and o["to"] == e["from"] for o in info.values())


def stage_base(a, log):
    osm = f"{a.out}/area.osm.xml"
    with gzip.open(C.data("area.osm.gz")) as f, open(osm, "wb") as g:
        g.write(f.read())
    base_net(osm, f"{a.out}/raw.net.xml", log)
    tags = osm_tags(osm)
    os.remove(osm)
    json.dump(tags, open(f"{a.out}/tags.json", "w"))
    net = C.sumolib().net.readNet(f"{a.out}/raw.net.xml")
    fix = continuity(describe(net, tags))
    rebuild(f"{a.out}/raw.net.xml", f"{a.out}/base.net.xml", log, lanes=fix)
    net = C.sumolib().net.readNet(f"{a.out}/base.net.xml")
    info = describe(net, tags)
    json.dump({"base": info}, open(f"{a.out}/edges.json", "w"))
    json.dump({"continuity": fix}, open(f"{a.out}/lane_repairs.json", "w"))
    rows, total = match_counts(net, info, C.data("aadt.geojson.gz"))
    with open(f"{a.out}/counts.csv", "w", newline="") as f:
        w = csv.DictWriter(f, rows[0].keys())
        w.writeheader()
        w.writerows(rows)
    print(f"network: {len(info)} road segments, {sum(i['len'] * i['lanes'] for i in info.values()) / 1609:.0f} lane-miles, "
          f"{len({i['to'] for i in info.values() if i['signal']})} signals; lanes corrected on {len(fix)} short segments; "
          f"{len(rows)} counted directions from {total} count segments, {sum(r['cls'] == 'ramp' for r in rows)} of them ramps")


def stage_site(a, log):
    """Roads must be able to carry the traffic the state counts on them today: where the fitted
    evening peak exceeds capacity, the map's lane tag is taken to be wrong."""
    tags = json.load(open(f"{a.out}/tags.json"))
    info = json.load(open(f"{a.out}/edges.json"))["base"]
    flow = json.load(open(f"{a.out}/peak_flow.json"))
    fix = {}
    for e, v in flow.items():
        i = info[e]
        if v > 0.95 * i["cap"] and i["cls"] not in ("residential", "unclassified", "living_street"):
            fix[e] = min(i["lanes"] + 2, math.ceil(v / (0.95 * i["cap"] / i["lanes"])))
    # a counted ramp is held to its own count, which the fit may not have reached
    for c in csv.DictReader(open(f"{a.out}/counts.csv")):
        i, v = info[c["edge"]], float(c["aadt_dir"]) * C.CFG["model"]["ramp_peak_share"]
        if c["cls"] == "ramp" and v > 0.95 * i["cap"]:
            fix[c["edge"]] = max(fix.get(c["edge"], 0), min(i["lanes"] + 2, math.ceil(v / (0.95 * i["cap"] / i["lanes"]))))
    rebuild(f"{a.out}/base.net.xml", f"{a.out}/carries.net.xml", log, lanes=fix)
    rep = json.load(open(f"{a.out}/lane_repairs.json"))
    rep["demand"] = fix
    json.dump(rep, open(f"{a.out}/lane_repairs.json", "w"))
    out = {"base": info}
    for name, ramps in (("existing", False), ("ramps", True)):
        add_site(f"{a.out}/carries.net.xml", f"{a.out}/{name}.net.xml", log, ramps)
        net = C.sumolib().net.readNet(f"{a.out}/{name}.net.xml")
        out[name] = describe(net, tags)
        for g in C.CFG["site"]["gates"] + (C.CFG["site"]["ramp_gates"] if ramps else []):
            if not net.getEdge(f"in0_{g['id']}").getIncoming() or not net.getEdge(f"out_{g['id']}").getOutgoing():
                sys.exit(f"::error::gate {g['id']} is not connected to the road")
    json.dump(out, open(f"{a.out}/edges.json", "w"))
    near = [e for e in {**rep["continuity"], **fix} if C.miles(info[e]["shape"][0], C.CFG["site"]["center"]) < 3]
    print(f"site: gates added; lanes raised on {len(fix)} segments whose counted traffic exceeds the mapped capacity; "
          f"{len(near)} corrected segments lie within 3 miles of the site")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--stage", choices=["base", "site"], required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    {"base": stage_base, "site": stage_site}[a.stage](a, f"{a.out}/netconvert.log")


if __name__ == "__main__":
    main()
