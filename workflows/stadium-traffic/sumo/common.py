"""Paths, constants and small geometry helpers shared by the model's steps."""
import json, math, os, sys

APP = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(APP, "config.json")))
# the game day is common to every tool of this folder: where the site is, the games, how long one
# lasts, the uncertain assumptions and the public report's schedule
GAME = json.load(open(os.path.join(APP, os.pardir, "common", "game-day.json")))
CFG["site"]["center"] = GAME["site"]["center"]
CFG["simulation"]["game_h"] = GAME["game_h"]
CFG.update({k: GAME[k] for k in ("scenarios", "parameters", "report")})


def data(name):
    return os.path.join(APP, "data", name)


def home():
    import sumo
    os.environ["SUMO_HOME"] = sumo.SUMO_HOME
    return sumo.SUMO_HOME


def binary(name):
    return os.path.join(home(), "bin", name)


def sumolib():
    tools = os.path.join(home(), "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import sumolib
    return sumolib


def capacity(cls, lanes):
    """Planning capacity of one direction, vehicles/hour (per-lane values in config.json)."""
    c = CFG["capacity_per_lane"]
    return round(lanes * c.get(cls, c["other"]))


def point_at(shape, frac):
    """(point, heading in radians) at a fraction of a polyline's length."""
    seg = [math.dist(a, b) for a, b in zip(shape, shape[1:])]
    left = frac * sum(seg)
    for (a, b), L in zip(zip(shape, shape[1:]), seg):
        if left <= L and L > 0:
            t = left / L
            return ((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])), math.atan2(b[1] - a[1], b[0] - a[0]))
        left -= L
    a, b = shape[-2], shape[-1]
    return (b, math.atan2(b[1] - a[1], b[0] - a[0]))


def seg_dist(p, a, b):
    L2 = (b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2
    t = max(0.0, min(1.0, ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / L2)) if L2 else 0.0
    q = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
    return math.dist(p, q), t


def miles(a, b):
    """Distance between two (lat, lon) points."""
    la = math.radians((a[0] + b[0]) / 2)
    return math.hypot((a[0] - b[0]) * 69.05, (a[1] - b[1]) * 69.17 * math.cos(la))


def rim_miles(lat, lon):
    """Distance from a point to the study area's boundary."""
    b = CFG["network"]["boundary"]
    k = math.cos(math.radians(lat))
    p = (lon * k, lat)
    return 69.1 * min(seg_dist(p, (a[0] * k, a[1]), (c[0] * k, c[1]))[0] for a, c in zip(b, b[1:] + b[:1]))


def inside(lat, lon):
    b, ok = CFG["network"]["boundary"], False
    for (x0, y0), (x1, y1) in zip(b, b[1:] + b[:1]):
        if (y0 > lat) != (y1 > lat) and lon < (x1 - x0) * (lat - y0) / (y1 - y0) + x0:
            ok = not ok
    return ok
