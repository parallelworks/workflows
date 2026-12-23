"""What a pair of simulated days says: how much longer trips take, which roads fail, how fast
the lots fill and empty."""
import numpy as np

import common as C

S = C.CFG["simulation"]
HOUR = 3600.0


def failing(g, d):
    """Level of service F per road and quarter hour, with the Highway Capacity Manual limits:
    freeways above 45 cars per mile per lane, streets below 30% of their free speed."""
    dens = d["density"] * 1.609 / g.lanes[:, None]
    ratio = np.where(d["speed"] > 0, d["speed"] / g.speed[:, None], 1.0)
    fw = g.cls == "motorway"
    busy = d["entered"] + d["density"] * g.len[:, None] / 1000 >= 5
    return np.where(fw[:, None], dens > 45, ratio < 0.30) & busy


def lasting(f):
    """Failing for two quarter hours in a row at least once."""
    return (f[:, 1:] & f[:, :-1]).any(axis=1)


def times(g, d):
    """Travel time of every road in every quarter hour; free flow where nobody drove."""
    t = np.where(d["traveltime"] > 0, d["traveltime"], g.len[:, None] / g.speed[:, None])
    return np.clip(t, g.len[:, None] / (g.speed[:, None] * 1.2), g.len[:, None] / 0.9)


def nearest(g, lat, lon):
    ok = np.isin(g.cls, ["motorway", "primary", "secondary", "tertiary", "trunk"])
    d = np.hypot((g.mid[:, 0] - lat) * 69, (g.mid[:, 1] - lon) * 51.3) + ~ok * 1e6
    return np.argsort(d)[:12]


def probe_minutes(g, t, t0, probes):
    """Fastest trip for each probe leaving at each quarter hour, on that quarter hour's times."""
    out = {p["id"]: [] for p in probes}
    for k in range(t.shape[1]):
        for p in probes:
            a, b = nearest(g, *p["from"]), nearest(g, *p["to"])
            d, _ = g.paths(t[:, k], a[:6])
            out[p["id"]].append(round(float(np.nanmin(np.where(np.isfinite(d[:, b]), d[:, b], np.nan)) / 60), 1))
    return out


def busiest_hour(t):
    """Most events in any 60 minutes."""
    t = np.sort(t)
    return int((np.searchsorted(t, t + HOUR) - np.arange(len(t))).max()) if len(t) else 0


def arrival(g, sc, base, game):
    """Columns of fans: depart, arrival, wait to enter the road, duration, time lost, parked off the site."""
    f = game["fans"]
    kick = sc["kickoff"] * HOUR
    on, off, hail = game["cars"]
    parked = len(f)
    came = np.sort(f[f[:, 1] > 0, 1])
    lots = f[(f[:, 1] > 0) & (f[:, 5] == 0), 1]
    bins = np.arange(game["t0"] * HOUR, (game["t0"] + game["n"] / 4) * HOUR + 1, 900)
    per_q = np.histogram(lots, bins)[0]
    roll = np.convolve(per_q, np.ones(4), "valid")
    late = 1 - np.searchsorted(came, kick) / max(parked, 1)
    return {"cars": on + off + hail, "cars_on_site": on, "cars_off_site": off, "cars_ride_hail": hail,
            "busiest_hour": busiest_hour(game["wanted"]), "peak_hour_in": int(roll.max()), "late_share": round(float(late), 3),
            "parked_95_h": round(float((came[int(0.95 * parked)] - kick) / HOUR), 2) if len(came) > 0.95 * parked else None,
            "fan_delay_min": round(float(np.median((f[:, 4] + np.maximum(f[:, 2], 0)) / 60)), 1) if parked else None,
            "in_per_quarter": per_q.tolist()}


def departure(g, sc, base, game):
    f = game["fans"]
    end = game["anchor"] * HOUR
    on = f[:, 5] == 0
    left = np.sort(f[on & (f[:, 2] >= 0), 0])
    gone = np.sort(f[f[:, 1] > 0, 1])
    q = lambda a, s, n: round(float((a[int(s * n)] - end) / HOUR), 2) if len(a) > s * n and n else None
    return {"cars": int(sum(game["cars"])), "lots_empty_90_h": q(left, 0.9, int(on.sum())), "area_clear_90_h": q(gone, 0.9, len(f)),
            "fan_exit_min": round(float(np.median((np.maximum(f[:, 2], 0) + f[:, 3]) / 60)), 1) if len(f) else None}


def others(g, base, game):
    """Everyone who is not going to the game: the delay the game adds to them."""
    w = int(S["warmup_h"] * 4)
    c = C.CFG["site"]["center"]
    near = np.array([C.miles(m, c) < 5 for m in g.mid])
    extra = (game["bg_loss"] - base["bg_loss"])[:, w:].sum() / HOUR
    nearby = (game["bg_loss"] - base["bg_loss"])[near, w:].sum() / HOUR
    trips = base["bg_departed"][:, w:].sum()
    return {"extra_hours": round(float(extra)), "extra_hours_5mi": round(float(nearby)),
            "base_hours": round(float(base["bg_loss"][:, w:].sum() / HOUR)),
            "other_trips": int(trips), "extra_min_per_trip": round(float(extra * 60 / trips), 2)}


def area(g, base, game):
    """Does traffic across the area lock up: below half its ordinary speed for half an hour.

    The minutes a locked-up simulation reports are not a forecast, since real drivers would turn
    back or stay home; that it locks up, and at how many cars, is the result."""
    w = int(S["warmup_h"] * 4)

    def speed(d):
        n = d["density"] * g.len[:, None] / 1000
        return (n * d["speed"]).sum(axis=0)[w:] / np.maximum(n.sum(axis=0)[w:], 1) * 2.237
    vb, vg = speed(base), speed(game)
    r = vg / np.maximum(vb, 0.1)
    low = np.maximum(r[1:], r[:-1])
    k = int(np.argmax(low < 0.5))
    return {"speed_share": round(float(low.min()), 3), "locks_up": bool((low < 0.5).any()),
            "locks_up_at": round(game["t0"] + (w + k) / 4, 2) if (low < 0.5).any() else None,
            "ordinary_mph_min": round(float(vb.min()), 1), "game_mph_min": round(float(vg.min()), 1)}


def pair(g, sc, phase, base, game):
    w = int(S["warmup_h"] * 4)
    fb, fg = failing(g, base)[:, w:], failing(g, game)[:, w:]
    probes = C.CFG["probes"]
    tb, tg = times(g, base), times(g, game)
    pb, pg = probe_minutes(g, tb, base["t0"], probes), probe_minutes(g, tg, game["t0"], probes)
    out = {"arrival": arrival, "departure": departure}[phase](g, sc, base, game)
    out["others"] = others(g, base, game)
    out["area"] = area(g, base, game)
    out["probes"] = {p["id"]: {"base": pb[p["id"]][w:], "game": pg[p["id"]][w:]} for p in probes}
    new = lasting(fg) & ~lasting(fb)
    main = g.cls != "residential"
    mi = g.len / 1609 * g.lanes
    out["fail"] = {"base_lane_miles": round(float(mi[lasting(fb)].sum()), 1),
                   "game_lane_miles": round(float(mi[lasting(fg)].sum()), 1),
                   "new_roads": int((new & main).sum()), "new_local": int((new & ~main).sum())}
    out["teleports"] = {k: int(v["stats"].get("teleports", {}).get("total", 0)) for k, v in (("base", base), ("game", game))}
    road = {"fail_base": lasting(fb), "fail_game": lasting(fg),
            "t_base": tb[:, w:].astype(np.float32), "t_game": tg[:, w:].astype(np.float32),
            "v_base": base["entered"][:, w:].astype(np.uint16), "v_game": game["entered"][:, w:].astype(np.uint16)}
    return out, road
