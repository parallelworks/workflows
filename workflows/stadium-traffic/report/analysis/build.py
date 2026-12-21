#!/usr/bin/env python3
"""Builds the report from the runs' files.

    python build.py            the figures, then ../stadium-traffic-report.md from report.template.md
    python build.py --pdf      the same, then the PDF, printed by Google Chrome
    python build.py --numbers  only prints every value the template can use

Every number in the report is a {{placeholder}} in report.template.md, filled here from the
files in ../data/run-<n>/: study.json and results.csv as each run's results job wrote them,
assumptions.txt as the run was given it, and roads.npz with roads.json, which roads.py made on
the cluster from the run's road files. fetch.sh copied them. ../data/first-edition/ keeps the
two main runs of the report's first edition, and what freeways.py measured in the first of them.
Links to the code point at the commit the runs recorded in study.json under "code"; their line
numbers are looked up in the files of that commit, and so are the constants the template states
in words.

Needs numpy, matplotlib and markdown, and git for the files of the commit.
"""
import csv, gzip, json, os, re, subprocess, sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPORT = os.path.dirname(HERE)
DATA = os.path.join(REPORT, "data")
sys.path.insert(0, HERE)
import figures as F

# the report's workflow runs, by number: their files are in ../data/run-<n>/
RUNS = {"mc": 1, "sweep": 2, "full": 3, "center": 4, "drive": 5, "transit": 6, "parking": 7}
FIRST = {"mc": "first-edition/run-1", "sweep": "first-edition/run-2"}
CASES = {"transit": "High transit", "center": "Center", "drive": "High drive"}     # the public report's own names
GAMES = {"monday_night": "Monday night, 7:15 PM", "thursday_night": "Thursday night, 7:15 PM",
         "sunday_noon": "Sunday, noon", "sunday_late": "Sunday, 3:25 PM",
         "monday_815": "Monday night, 8:15 PM", "sunday_1pm": "Sunday, 1:00 PM"}
SHORT = {"monday_night": "Monday night", "thursday_night": "Thursday night", "sunday_noon": "Sunday noon", "sunday_late": "Sunday 3:25 PM",
         "monday_815": "Monday 8:15 PM", "sunday_1pm": "Sunday 1:00 PM"}
ROADS = {"existing": "today's roads", "ramps": "with the ramps"}
# the map's road names, as the report writes them
NAMES = {"Jane Addams Memorial Tollway": "I-90 (Jane Addams Tollway)", "I 290;IL 53": "I-290 / IL-53", "IL 53": "IL-53", "I 290": "I-290",
         "Tri-State Tollway": "I-294 (Tri-State Tollway)", "Kennedy Expressway": "I-90 (Kennedy Expressway)"}
# what the template states in words, and the text of the commit each statement rests on
STATED = [("app/simulate.py", "lo, hi = -0.25, 4.5"),                         # arrivals from 4.5 h before kickoff to 15 min after
          ("app/simulate.py", "1.2 * model.cost_in[road]"),                   # the free-flow drive plus a fifth
          ("app/simulate.py", 'rng.gamma(2.2, case["exit_mean_h"] / 2.2'),    # leaving: a gamma curve
          ("app/simulate.py", "\"--device.rerouting.probability\", f\"{case['nav_share']"),
          ("app/metrics.py", "dens > 45, ratio < 0.30"),                      # fails
          ("app/metrics.py", "low < 0.5"),                                    # locks up: below half
          ("app/metrics.py", "np.maximum(r[1:], r[:-1])"),                    # ... in two quarter hours running
          ("app/capacity.py", 'C.miles(x, C.CFG["site"]["center"]) < 3'),     # the screen: within 3 miles
          ("app/background.py", "len(np.unique(road)) // 5"),                 # a fifth of the counted roads held out
          ("app/background.py", "if 2 <= dow <= 6:"),                         # the Tollway's split on weekdays only
          ("app/network.py", "votes[best[1]] = votes.get(best[1], 0) + (2 if frac == 0.5 else 1)"),   # a ramp count by the middle of its line
          ("app/render.py", "LIMITS = (0.7, 0.5, 0.3)"),                      # the map's four colors
          ("README.md", "census tracts within 100 miles"),
          ("README.md", "| 2026-12-17 |"), ("README.md", "counts of 2017 to 2025"),
          ("README.md", "FHWA TMAS 2023 volumes, Illinois urban stations, September to December"),
          ("README.md", "US Census 2020 centers of population by tract"),
          ("README.md", "pages B-3 and B-7")]


def load(run):
    d = f"{DATA}/run-{RUNS[run]}"
    s = json.load(open(f"{d}/study.json"))
    s["table"] = list(csv.DictReader(open(f"{d}/results.csv")))
    s["road_counts"] = np.load(f"{d}/roads.npz")
    roads = json.load(open(f"{d}/roads.json"))
    s["road_groups"], s["road_cases"], s["speed"] = roads["groups"], roads["cases"], roads["speed"]
    s["given"] = {w[0]: (float(w[1]), float(w[2])) for w in map(str.split, open(f"{d}/assumptions.txt")) if len(w) == 3}
    return s


def first(run):
    """A run of the report's first edition: only what its results job wrote."""
    return json.load(open(f"{DATA}/{FIRST[run]}/study.json"))


def rows(s, game, roads="existing"):
    """The game days a study kept (study.json leaves out those whose ordinary day jams)."""
    return [r for r in s["rows"] if r["scenario"] == game and r["roads"] == roads]


def col(rs, key):
    return np.array([np.nan if r[key] is None else r[key] for r in rs], float)


def n0(x):
    return f"{x:,.0f}"


def n1(x):
    return f"{x:.1f}"


def pct(x):
    return f"{100 * x:.0f}%"


def span(values, fmt=n0):
    """lowest to highest"""
    v = np.asarray(values, float)
    v = v[np.isfinite(v)]
    if not len(v):
        return "none"
    lo, hi = fmt(v.min()), fmt(v.max())
    return lo if lo == hi else f"{lo} to {hi}"


def clock(h):
    m = int(round((h % 24) * 60))
    return f"{(m // 60 - 1) % 12 + 1}:{m % 60:02d} {'AM' if m < 720 else 'PM'}"


def split(rs, key):
    """The run's rule for its limit (collect.py, limit) on any measure: the value that best
    separates the game days that hold from those that lock up, to the nearest hundred, and how
    many fall on the wrong side of it."""
    x, bad = col(rs, key), col(rs, "locks_up") > 0
    v = np.sort(x)
    cuts = (v[1:] + v[:-1]) / 2
    wrong = np.array([((x > c) != bad).sum() for c in cuts])
    best = np.where(wrong == wrong.min())[0]
    return int(round(float(np.median(cuts[best])) / 100) * 100), int(wrong.min())


def sides(rs):
    return [x for x in rs if not x["locks_up"]], [x for x in rs if x["locks_up"]]


# ---------------------------------------------------------------- the code of the commit

class Code:
    """The workflow's files at the commit the runs used."""

    def __init__(self, tree_url):
        m = re.match(r"https://github.com/([^/]+/[^/]+)/tree/([0-9a-f]{40})/(.+)$", tree_url)
        self.repo, self.sha, self.path = m.groups()
        self.files = {}

    def text(self, name):
        if name not in self.files:
            root = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=HERE, capture_output=True, text=True, check=True).stdout.strip()
            self.files[name] = subprocess.run(["git", "show", f"{self.sha}:{self.path}/{name}"], cwd=root,
                                              capture_output=True, text=True, check=True).stdout.split("\n")
        return self.files[name]

    def url(self, name, start=None, end=None):
        """Link to a file; or to its lines from the one that contains `start` to the end of
        that block (Python: the indented body; JSON: the closing bracket) or to the line that
        contains `end`."""
        base = f"https://github.com/{self.repo}/blob/{self.sha}/{self.path}/{name}"
        if start is None:
            return base
        lines = self.text(name)
        hits = [i for i, l in enumerate(lines) if start in l]
        if len(hits) != 1:
            raise SystemExit(f"{name}: '{start}' is on {len(hits)} lines of the commit, expected 1")
        a = b = hits[0]
        if end is not None:
            b = next(i for i in range(a, len(lines)) if end in lines[i])
        elif name.endswith(".json"):
            depth = 0
            for i in range(a, len(lines)):
                depth += sum(lines[i].count(c) for c in "{[") - sum(lines[i].count(c) for c in "}]")
                if depth <= 0:
                    b = i
                    break
        else:
            indent = len(lines[a]) - len(lines[a].lstrip())
            for i in range(a + 1, len(lines)):
                if lines[i].strip() and len(lines[i]) - len(lines[i].lstrip()) <= indent:
                    break
                if lines[i].strip():
                    b = i
        return f"{base}#L{a + 1}" + (f"-L{b + 1}" if b > a else "")


def links(code):
    """Where each method and assumption is in the code."""
    u = code.url
    return {
        "network": u("app/network.py"), "background": u("app/background.py"), "signals": u("app/signals.py"),
        "metrics": u("app/metrics.py"), "capacity": u("app/capacity.py"), "benchmark": u("app/benchmark.py"),
        "collect": u("app/collect.py"), "yaml": u("yamls/general.yaml"), "readme": u("README.md"), "render": u("app/render.py"),
        # the workflow as it is now, not at the commit: where a reader finds it
        "workflow": f"https://github.com/{code.repo}/tree/canary/{code.path}",
        "report_streets": u("app/data/report_streets.csv"), "tollway_csv": u("app/data/tollway_peak.csv"),
        "base_net": u("app/network.py", "def base_net"), "continuity": u("app/network.py", "def continuity"),
        "stage_site": u("app/network.py", "def stage_site"), "match_counts": u("app/network.py", "def match_counts"),
        "match_ramps": u("app/network.py", "def match_ramps"), "add_site": u("app/network.py", "def add_site"),
        "ranges": u("yamls/general.yaml", "attendance          55000  75000", "background          0.92   1.05"),
        "run_phase": u("app/simulate.py", "def run_phase"), "fans": u("app/simulate.py", "def fans("),
        "kinds": u("app/simulate.py", "def kinds("), "places": u("app/simulate.py", "def places("),
        "beta": u("app/simulate.py", "def beta_arrivals"), "table_times": u("app/simulate.py", "def table_times"),
        "fan_trips": u("app/simulate.py", "tract = model.fans(case, rng)", "model.game_plan(road"),
        "gate_tables": u("app/simulate.py", "def gate_tables"), "gate_speed": u("app/simulate.py", "def gate_speed"),
        "sumo": u("app/simulate.py", "def sumo("), "game_plan": u("app/simulate.py", "def game_plan"),
        "meso": u("app/simulate.py", "MESO = [", '"--meso-minor-penalty"'),
        "gates": u("app/config.json", '"gates": ['), "ramp_gates": u("app/config.json", '"ramp_gates": ['),
        "scenarios": u("app/config.json", '"scenarios": {'), "capacity_per_lane": u("app/config.json", '"capacity_per_lane": {'),
        "report_cfg": u("app/config.json", '"report": {'), "checks_cfg": u("app/config.json", '"checks": {'),
        "fit": u("app/background.py", "class Fit"), "demand": u("app/background.py", "demand, targets = {}, {}", "demand[f"),
        "peak_direction": u("app/background.py", "def peak_direction"),
        "score": u("app/background.py", "def score"), "holdout": u("app/background.py", "held = []", "held.append"),
        "signal_time": u("app/signals.py", "def time("), "ramp_green": u("app/signals.py", "if thr not in side:"),
        "busiest": u("app/metrics.py", "def busiest_hour"), "area": u("app/metrics.py", "def area("),
        "failing": u("app/metrics.py", "def failing"), "probes": u("app/metrics.py", "def probe_minutes"),
        "limit": u("app/collect.py", "def limit("), "check_counts": u("app/collect.py", "def check_counts"),
        "check_tollway": u("app/collect.py", "def check_tollway"),
        "good": u("app/collect.py", "def ordinary_day_ok"), "drivers": u("app/collect.py", "def drivers("),
    }


# ---------------------------------------------------------------- the tables

def limits_table(s, games):
    """Monte Carlo, per kickoff: how many game days lock up, and the limit by two measures."""
    head = ("| Kickoff | Game days | Lock up | Limit, cars per game | On the wrong side | Limit, cars in the busiest hour | On the wrong side | "
            "With the ramps: lock up | limit, cars per game | on the wrong side |\n|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|\n")
    out = []
    for g in games:
        L, R = s["limits"][f"{g}.existing"], s["limits"][f"{g}.ramps"]
        today = rows(s, g)
        if split(today, "cars") != (L["at"], L["wrong"]):
            raise SystemExit(f"{g}: the limit rule here and the run's disagree")
        out.append(f"| {SHORT[g]} | {L['runs']} | {L['locked']} | {n0(L['at'])} | {L['wrong']} | {n0(L['hour']['at'])} | {L['hour']['wrong']} | "
                   f"{R['locked']} of {R['runs']} | {n0(R['at'])} | {R['wrong']} |")
    return head + "\n".join(out)


def sweep_table(s, games):
    """Sweep, per kickoff and road network: the game days on either side of the limit."""
    head = ("| Kickoff | Roads | Game days | Lock up | Most cars that hold | Fewest that lock up | Car share that holds | "
            "Car share that locks up | A tenth slower from, cars |\n|---|---|--:|--:|--:|--:|--:|--:|--:|\n")
    out = []
    for g in games:
        for r in ROADS:
            L, rs = s["limits"][f"{g}.{r}"], rows(s, g, r)
            held, locked = sides(rs)
            out.append(f"| {SHORT[g]} | {ROADS[r]} | {L['runs']} | {L['locked']} | {n0(max(x['cars'] for x in held))} | {n0(min(x['cars'] for x in locked))} | "
                       f"{pct(max(x['drive_share'] for x in held))} | {pct(min(x['drive_share'] for x in locked))} | {n0(slower(rs)['cars'])} |")
    return head + "\n".join(out)


def lock_time(rs):
    t = col(rs, "locks_up_at")
    t = t[np.isfinite(t)]
    return "never" if not len(t) else clock(t.min()) if t.min() == t.max() else f"{clock(t.min())} to {clock(t.max())}"


def cases_table(S, games):
    """The public report's three cases, a row per case and kickoff: twelve seeds each."""
    head = ("| Case | Cars | on the site | off it | drop off | Kickoff | Lock up | The area locks up at | Area speed, worst half hour | "
            "Not parked by kickoff |\n|---|--:|--:|--:|--:|---|--:|---|--:|--:|\n")
    out = []
    for k, name in CASES.items():
        for n, g in enumerate(games):
            rs = rows(S[k], g)
            lead = [name] + [span(col(rs, c)) for c in ("cars", "cars_on_site", "cars_off_site", "cars_ride_hail")] if n == 0 else [""] * 5
            out.append("| " + " | ".join(lead + [GAMES[g], f"{int(col(rs, 'locks_up').sum())} of {len(rs)}", lock_time(rs),
                                                span(col(rs, "speed_share_of_ordinary"), pct), span(col(rs, "missed_kickoff_share"), pct)]) + " |")
    return head + "\n".join(out)


def slower(rs):
    """The game day with the fewest cars whose area is more than a tenth slower than without a game."""
    return min((x for x in rs if x["speed_share_of_ordinary"] < 0.9), key=lambda x: x["cars"])


def fixed_table(sets):
    """One column per set of game days with the same assumptions; ranges are over the seeds."""
    lines = [("Cars", lambda rs: span(col(rs, "cars"))),
             ("Cars wanting to arrive in the busiest hour", lambda rs: span(col(rs, "busiest_hour_cars"))),
             ("Game days that lock up", lambda rs: f"{int(col(rs, 'locks_up').sum())} of {len(rs)}"),
             ("The area locks up at", lock_time),
             ("Area speed in the worst half hour, share of ordinary", lambda rs: span(col(rs, "speed_share_of_ordinary"), pct)),
             ("Most cars into the lots in any hour", lambda rs: span(col(rs, "peak_hour_into_lots"))),
             ("Fans not parked by kickoff", lambda rs: span(col(rs, "missed_kickoff_share"), pct)),
             ("Lots 90% empty, hours after the game", lambda rs: span(col(rs, "lots_empty_90_hours_after_game"), n1))]
    head = "| | " + " | ".join(t for t, _ in sets) + " |\n|---|" + "--:|" * len(sets) + "\n"
    return head + "\n".join(f"| {name} | " + " | ".join(f(rs) for _, rs in sets) + " |" for name, f in lines)


def drivers_table(s, game):
    """The run's rank correlations between each assumption and three results."""
    D = s["drivers"][game]
    order = sorted(D["rows"], key=lambda x: -max(abs(x[m] or 0) for m in D["measures"]))
    return ("| Assumption | " + " | ".join(D["measures"].values()) + " |\n|---|" + "--:|" * len(D["measures"]) + "\n" + "\n".join(
        f"| {s['parameters'][x['id']]['label']} | " + " | ".join("" if x[m] is None else f"{x[m]:+.2f}" for m in D["measures"]) + " |" for x in order))


def trips_table(s, games):
    """Named trips of people not going to the game, in each trip's worst quarter hour before
    the game: the ordinary day's minutes and the minutes the game adds, median over game days.
    Also returns the largest median the game adds after it."""
    cases = {(c["case"], c["scenario"], c["roads"]): c for c in s["road_cases"]}
    lines, after = [], []
    for p in s["probes"]:
        cells = []
        for g in games:
            rs = rows(s, g)
            med = lambda sub, phase="arrival", i=0: np.median([cases[(x["case"], g, "existing")][phase][p["id"]][i] for x in sub])
            held, locked = sides(rs)
            cells += [f"{med(rs, i=1):.0f}", f"+{med(held):.0f}", f"+{med(locked):.0f}"]
            after.append(med(rs, "departure"))
        lines.append(f"| {p['label']} | " + " | ".join(cells) + " |")
    head = ("| Trip | " + " | ".join(f"{SHORT[g]}: ordinary day | extra when it holds | extra when it locks up" for g in games) + " |\n"
            "|---|" + "--:|" * (3 * len(games)) + "\n")
    return head + "\n".join(lines), max(after)


def road_share(s, key):
    """The share of a group's game days in which each road is affected (roads.py)."""
    return s["road_counts"][key] / s["road_groups"][key]


def heading(geo, i):
    s = geo.shape[i]
    a = np.degrees(np.arctan2((s[-1, 0] - s[0, 0]) * geo.k, s[-1, 1] - s[0, 1])) % 360
    return ("northbound", "eastbound", "southbound", "westbound")[int(((a + 45) % 360) // 90)]


def before_table(geo, s, games, top=6):
    """Roads jammed only with the game in the quarter hour before the area locks up, in at
    least three quarters of the game days that lock up: lane-miles by road and direction."""
    agg = {}
    for n, g in enumerate(games):
        share = road_share(s, f"{g}.existing.arrival.before")
        for i in np.where((share >= 0.75) & ~geo.site & (geo.name != ""))[0]:
            a = agg.setdefault((geo.name[i], heading(geo, i)), {"lm": [0.0] * len(games), "mi": []})
            a["lm"][n] += geo.lane_miles[i]
            a["mi"].append(geo.miles[i])
    big = sorted(agg.items(), key=lambda kv: -kv[1]["lm"][0])[:top]
    head = "| Road | " + " | ".join(f"{SHORT[g]}: lane-miles" for g in games) + " | Miles from the site |\n|---|" + "--:|" * (len(games) + 1) + "\n"
    return head + "\n".join(f"| {NAMES.get(n, n)}, {h} | " + " | ".join(f"{v:.0f}" for v in x["lm"]) + f" | {span(x['mi'], n1)} |" for (n, h), x in big)


def polygon_sq_miles(boundary):
    lat = np.radians(np.mean([p[1] for p in boundary]))
    x = np.array([p[0] for p in boundary]) * 69.17 * np.cos(lat)
    y = np.array([p[1] for p in boundary]) * 69.05
    return abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2


# ---------------------------------------------------------------- the numbers

def numbers():
    S = {k: load(k) for k in RUNS}
    mc, sw, full, park = S["mc"], S["sweep"], S["full"], S["parking"]
    old = {k: first(k) for k in FIRST}
    code = Code(mc["code"])
    cfg = json.loads("\n".join(code.text("app/config.json")))
    geo = F.Geo(f"{DATA}/geo.json.gz")
    N = {f"L.{k}": v for k, v in links(code).items()}
    for name, snippet in STATED:
        if not any(snippet in line for line in code.text(name)):
            raise SystemExit(f"report.template.md states something {name} of the commit does not have: {snippet}")

    # ---- the runs
    for k, s in S.items():
        if s["code"] != mc["code"]:
            raise SystemExit(f"workflow run {RUNS[k]} used another commit: {s['code']}")
        if len(s["table"]) != s["expected"] or s["units"] != len(s["rows"]):
            raise SystemExit(f"workflow run {RUNS[k]}: {len(s['table'])} of {s['expected']} game days finished")
        N[f"run.{k}"], N[f"n.{k}"], N[f"made.{k}"] = f"workflow run {RUNS[k]}", RUNS[k], s["made"].replace(" UTC", "")
        N[f"kept.{k}"], N[f"expected.{k}"] = s["units"], s["expected"]
        N[f"cases.{k}"] = len({r["case"] for r in s["table"]})
    N["sha"], N["commit"] = code.sha[:7], f"https://github.com/{code.repo}/commit/{code.sha}"
    N["runs"] = len(S)
    # per case and kickoff: the ordinary day and, per road network, the game day, each before and after the game
    N["simulations"] = n0(sum(2 * len({(r["case"], r["scenario"]) for r in s["table"]}) + 2 * len(s["table"]) for s in S.values()))
    N["runs_total"] = n0(sum(len(s["table"]) for s in S.values()))
    N["kept_total"] = n0(sum(s["units"] for s in S.values()))
    dropped = lambda table, g: len({r["case"] for r in table if r["ordinary_day_ok"] == "0" and r["scenario"] == g})
    for g in mc["scenarios"]:
        N[f"mc.dropped.{g}"] = dropped(mc["table"], g)
    N["mc.dropped"] = sum(N[f"mc.dropped.{g}"] for g in mc["scenarios"])
    N["dropped.others"] = sum(s["dropped"] for k, s in S.items() if k != "mc")
    old_table = list(csv.DictReader(open(f"{DATA}/{FIRST['mc']}/results.csv")))
    N["old.dropped.thursday_night"], N["old.cases"] = dropped(old_table, "thursday_night"), len({r["case"] for r in old_table})

    # ---- the model: the commit's config, the run's road map and the ranges the run was given
    N["area_sq_mi"] = n0(round(polygon_sq_miles(cfg["network"]["boundary"]), -1))
    N["road_segments"] = n0(geo.today.sum())
    N["lane_miles"] = n0(geo.lane_miles[geo.today & ~geo.site].sum())
    N["gate_lanes"], N["ramp_lanes"] = mc["gate_lanes"], mc["ramp_lanes"]
    N["gates"] = ", ".join(f"{g['label']} {g['lanes']}" for g in cfg["site"]["gates"])
    g0 = lambda v: f"{v:g}"
    fmt = {"attendance": n0, "gate_rate": n0, "drive_share": pct, "nav_share": pct, "fan_decay_miles": n0,
           "people_per_car": g0, "arrival_lead_h": g0, "exit_mean_h": g0, "background": g0, "park_offsite_share": pct, "ride_hail_share": pct}
    for k, (lo, hi) in mc["given"].items():
        N[f"a.{k}"], N[f"a.{k}.mid"] = f"{fmt[k](lo)} to {fmt[k](hi)}", fmt[k](mc["parameters"][k]["default"])
    N["gates.capacity"] = " to ".join(n0(mc["gate_lanes"] * v) for v in mc["given"]["gate_rate"])
    given = {w[0]: w[1:] for w in map(str.split, open(f"{DATA}/{FIRST['mc']}/assumptions.txt")) if len(w) == 3}
    N["old.gate_rate"] = " to ".join(n0(float(v)) for v in given["gate_rate"])
    N["fixed.gate_rate"] = " to ".join(g0(v) for v in full["given"]["gate_rate"])
    N["game_h"], N["teleport_s"] = mc["simulation"]["game_h"], mc["simulation"]["teleport_s"]
    M = cfg["model"]
    N["cycle_s"], N["event_control_miles"] = M["cycle_s"], g0(M["event_control_miles"])
    N["truck_cars"], N["ramp_miles"] = g0(M["truck_cars"]), g0(M["ramp_count_miles"])
    N["offsite_miles"] = " to ".join(g0(v) for v in M["offsite_miles"])
    N["am_hours"] = f"{clock(M['am_peak_hours'][0]).replace(':00', '')} to {clock(M['am_peak_hours'][-1] + 1).replace(':00', '')}"
    N["pm_hours"] = f"{clock(M['pm_peak_hours'][0]).replace(':00', '')} to {clock(M['pm_peak_hours'][-1] + 1).replace(':00', '')}"
    for k in ("motorway", "primary", "secondary", "residential"):
        N[f"cap.{k}"] = n0(cfg["capacity_per_lane"][k])
    rep = cfg["report"]
    N["rep.arrival"] = ", ".join(f"{pct(p)} from {g0(a)} to {g0(b)} h before" for a, b, p in rep["arrival_h_before"])
    N["rep.arrival_peak"] = pct(max(rep["arrival_h_before"][i][2] + rep["arrival_h_before"][i + 1][2] for i in range(len(rep["arrival_h_before"]) - 1)))

    # ---- checks
    N["bench.n"] = len(mc["benchmark"])
    N["bench.lo"], N["bench.hi"] = (f"{100 * f(b['error'] for b in mc['benchmark']):+.1f}%" for f in (min, max))
    cal = mc["calibration"]
    N["cal.counted"], N["cal.ramps"] = n0(cal["counted_directions"]), cal["ramps"]
    N["cal.fit_geh5"], N["cal.held_geh5"] = pct(cal["all_counts"]["geh_under_5"]), pct(cal["held_out"]["geh_under_5"])
    N["cal.held_median_geh"] = n1(cal["held_out"]["median_geh"])
    N["cal.trucks.freeway"], N["cal.trucks.street"] = pct(cal["truck_share"]["freeway"]), pct(cal["truck_share"]["arterial"])
    N["cal.direction_roads"] = cal["peak_direction_roads"]
    N["old.cal.counted"] = n0(old["mc"]["calibration"]["counted_directions"])
    for g in ("monday_night", "sunday_noon"):
        c = mc["counts_check"][g]
        N[f"check.{g}.geh5"], N[f"check.{g}.total"] = pct(c["geh_under_5"]), pct(c["total_ratio"])
        N[f"check.{g}.ramps.geh5"], N[f"check.{g}.ramps.total"] = pct(c["ramps"]["geh_under_5"]), pct(c["ramps"]["total_ratio"])
        a, b = clock(c["hour"]), clock(c["hour"] + 1)
        N[f"check.{g}.span"] = f"{a.split(':')[0]} to {b.split(':')[0]} {b.split()[1]}" if a.split()[1] == b.split()[1] else f"{a} to {b}"
        N[f"ordinary_mph.{g}"] = span(col(rows(mc, g), "ordinary_mph_min"))
        N[f"old.ordinary_mph.{g}"] = span(col(rows(old["mc"], g), "ordinary_mph_min"))
    # the ordinary weekday evening on the tollways, against the Tollway's own measurements
    tw = mc["tollway_check"]["monday_night"]
    way = {(x["road"].split(",")[0], x["way"]): x for x in tw["speed"]}
    for road, w, key in (("I-90", "eastbound", "i90.eb"), ("I-90", "westbound", "i90.wb"), ("I-294", "northbound", "i294.nb"), ("I-294", "southbound", "i294.sb")):
        N[f"tw.{key}"], N[f"tw.{key}.low"] = n0(way[road, w]["model_mph"]), n0(way[road, w]["model_mph_low"])
    N["tw.i90.measured"], N["tw.i294.measured"] = way["I-90", "eastbound"]["measured_mph"], way["I-294", "northbound"]["measured_mph"]
    N["tw.runs"] = tw["runs"]
    N["tw.points"], N["tw.within_10"], N["tw.volume"] = len(tw["volume"]), tw["volume_within_10"], pct(tw["volume_ratio"])
    peak = {(x["segment"], x["way"]): x for x in tw["volume"]}
    seg = "IL 53 / I-290 to Arlington Heights Road"
    N["tw.wb.model"], N["tw.wb.count"] = n0(peak[seg, "westbound"]["model"]), n0(peak[seg, "westbound"]["tollway"])
    N["tw.eb.model"], N["tw.eb.count"] = n0(peak[seg, "eastbound"]["model"]), n0(peak[seg, "eastbound"]["tollway"])
    N["tw.wb.share"] = pct(peak[seg, "westbound"]["tollway"] / (peak[seg, "westbound"]["tollway"] + peak[seg, "eastbound"]["tollway"]))
    # the same stretch of I-90 in the first edition's main run (freeways.py): its evening from 4 to 7 PM
    fw = json.load(open(f"{DATA}/first-edition/freeways.json"))["monday_night"]
    q0 = int(round((16 - fw["start_h"]) * 4))
    N["old.i90.eb"], N["old.i90.wb"] = (n0(np.mean(fw["speed_mph_median"][k][q0:q0 + 12])) for k in ("I-90 EB", "I-90 WB"))
    N["old.i90.cases"] = fw["cases"]

    # ---- the capacity screen, the same in every run: it uses the central assumptions
    cap = mc["capacity"]
    N["screen.cars"], N["screen.share"] = n0(cap["cars"]), pct(cap["busiest_hour_share"])
    N["screen.busiest"] = n0(cap["cars"] * cap["busiest_hour_share"])
    for g in ("monday_night", "sunday_noon"):
        c = cap["scenarios"][g]
        N[f"screen.{g}.before"], N[f"screen.{g}.after"] = g0(c["miles_over_before"]), g0(c["miles_over_after"])
    N["screen.monday_night.gates"] = pct(cap["scenarios"]["monday_night"]["gates_needed_over_capacity"])
    chk = cap["report_check"]
    over, under = [c for c in chk if c["total_ratio"] > 1], [c for c in chk if c["total_ratio"] <= 1]
    N["pub.streets"], N["pub.over"], N["pub.under"] = len(chk), len(over), len(under)
    N["pub.report_capacity"] = span([c["report_capacity"] for c in chk])
    N["pub.over_names"], N["pub.under_names"] = (", ".join(c["street"] for c in cs) for cs in (over, under))
    N["pub.over_range"], N["pub.under_range"] = (span([c["total_ratio"] for c in cs], lambda v: f"{v:.2f}") for cs in (over, under))
    N["pub.under_lanes"] = span([c["lanes_each_way"] for c in under], n1)
    N["pub.under_capacity"] = span([c["capacity"] for c in under])

    # ---- the Monte Carlo
    T = {"mc.limits": limits_table(mc, list(mc["scenarios"])), "drivers": drivers_table(mc, "monday_night")}
    T["trips"], worst = trips_table(mc, ("monday_night", "sunday_noon"))
    N["trips.after_max"] = n0(worst)
    N["mc.cars"], N["mc.busiest"] = span(col(mc["rows"], "cars")), span(col(mc["rows"], "busiest_hour_cars"))
    N["mc.on_site"] = span(col(mc["rows"], "cars_on_site"))
    for r in ROADS:
        N[f"mc.inflow_max.{r}"] = n0(max(x["peak_hour_into_lots"] for x in mc["rows"] if x["roads"] == r))
        N[f"all.inflow_max.{r}"] = n0(max(x["peak_hour_into_lots"] for s in S.values() for x in s["rows"] if x["roads"] == r))
    sundays = ("sunday_noon", "sunday_late")
    weeknights = ("monday_night", "thursday_night")
    N["mc.wrong"] = span([mc["limits"][f"{g}.existing"]["wrong"] for g in mc["scenarios"]])
    N["mc.hour_wrong"] = span([mc["limits"][f"{g}.existing"]["hour"]["wrong"] for g in mc["scenarios"]])
    N["mc.sunday.cars_at"] = span([mc["limits"][f"{g}.existing"]["at"] for g in sundays])
    N["mc.weeknight.cars_at"] = span([mc["limits"][f"{g}.existing"]["at"] for g in weeknights])
    for g in mc["scenarios"]:
        rs, k = rows(mc, g), f"mc.{g}.existing"
        held, locked = sides(rs)
        N[f"{k}.runs"], N[f"{k}.locked"] = len(rs), len(locked)
        N[f"{k}.cars_at"] = n0(mc["limits"][f"{g}.existing"]["at"])
        N[f"{k}.held.speed"] = span(col(held, "speed_share_of_ordinary"), pct)
        N[f"{k}.held.late"], N[f"{k}.locked.late"] = (span(col(q, "missed_kickoff_share"), pct) for q in (held, locked))
        N[f"{k}.lots_empty"] = span(col(rs, "lots_empty_90_hours_after_game"), n1)
        N[f"{k}.lots_empty.mid"] = n1(np.nanmedian(col(rs, "lots_empty_90_hours_after_game")))
        N[f"{k}.fail_before.mid"], N[f"{k}.fail_after.mid"] = (n0(np.median(col(rs, f"roads_failing_{w}_game"))) for w in ("before", "after"))
        # with and without the ramps, case by case
        e, r = ({x["case"]: x for x in rows(mc, g, roads)} for roads in ROADS)
        both = sorted(set(e) & set(r))
        N[f"ramps.{g}.freed"] = sum(e[c]["locks_up"] and not r[c]["locks_up"] for c in both)
        N[f"ramps.{g}.worse"] = sum(r[c]["locks_up"] and not e[c]["locks_up"] for c in both)
        if N[f"ramps.{g}.worse"]:
            raise SystemExit(f"{g}: the text says the ramps never make a game day that holds lock up")
        N[f"ramps.{g}.inflow"] = n0(np.median([r[c]["peak_hour_into_lots"] - e[c]["peak_hour_into_lots"] for c in both]))
        N[f"ramps.{g}.lots_empty"] = f"{np.nanmedian([(e[c]['lots_empty_90_hours_after_game'] or np.nan) - (r[c]['lots_empty_90_hours_after_game'] or np.nan) for c in both]):+.1f}"
        N[f"ramps.{g}.fail_after"] = " to ".join(n0(np.median(col([q[c] for c in both], "roads_failing_after_game"))) for q in (e, r))
        N[f"ramps.{g}.cars_at"] = n0(mc["limits"][f"{g}.ramps"]["at"])
    # the first edition's limits, by the same rule on its own table
    for g in ("monday_night", "sunday_noon"):
        rs = rows(old["mc"], g)
        N[f"old.{g}.cars_at"], N[f"old.{g}.locked"], N[f"old.{g}.runs"] = n0(split(rs, "cars")[0]), len(sides(rs)[1]), len(rs)
    N["old.thursday_night.runs"] = len(rows(old["mc"], "thursday_night"))

    # ---- the sweep: only the car share varies
    T["sweep.limits"] = sweep_table(sw, list(sw["scenarios"]))
    rs = rows(sw, "monday_night")
    held, locked = sides(rs)
    N["sweep.attendance"] = span(col(rs, "attendance"))
    N["sweep.share"], N["sweep.cars"] = span(col(rs, "drive_share"), pct), span(col(rs, "cars"))
    N["sweep.wrong"] = span([sw["limits"][f"{g}.{r}"]["wrong"] for g in sw["scenarios"] for r in ROADS])
    for g in sw["scenarios"]:
        for r in ROADS:
            q, k = rows(sw, g, r), f"sweep.{g}.{r}"
            h, l = sides(q)
            N[f"{k}.share_held"], N[f"{k}.share_locked"] = pct(max(x["drive_share"] for x in h)), pct(min(x["drive_share"] for x in l))
            N[f"{k}.cars_held"], N[f"{k}.cars_locked"] = n0(max(x["cars"] for x in h)), n0(min(x["cars"] for x in l))
            N[f"{k}.cars_at"] = n0(sw["limits"][f"{g}.{r}"]["at"])
            N[f"{k}.slow"], N[f"{k}.slow_share"] = n0(round(slower(q)["cars"], -2)), pct(slower(q)["drive_share"])
    k = "sweep.monday_night.existing"
    # the most cars wanting in during the busiest hour of which the lots still take in nine tenths in their best hour
    N[f"{k}.gets_in"] = n0(round(max(x["busiest_hour_cars"] for x in rs if x["peak_hour_into_lots"] >= 0.9 * x["busiest_hour_cars"] * x["cars_on_site"] / x["cars"]), -2))
    q = rows(old["sweep"], "monday_night")
    N["old.sweep.cars_held"], N["old.sweep.cars_locked"] = n0(max(x["cars"] for x in sides(q)[0])), n0(min(x["cars"] for x in sides(q)[1]))
    # the limit on today's roads over the Monday and Sunday kickoffs of both studies
    lims = [mc["limits"][f"{g}.existing"]["at"] for g in ("monday_night",) + sundays] + [sw["limits"][f"{g}.existing"]["at"] for g in sw["scenarios"]]
    N["limit.cars"] = span(lims)
    N["old.limit.cars"] = span([split(rows(old["mc"], g), "cars")[0] for g in ("monday_night",) + sundays] + [split(rows(old["sweep"], g), "cars")[0] for g in old["sweep"]["scenarios"]])

    # ---- one set of assumptions, a seed per case
    fe, fr = rows(full, "monday_night"), rows(full, "monday_night", "ramps")
    T["fixed"] = fixed_table([("Full stadium, Monday night, today's roads", fe), ("Full stadium, Monday night, with the ramps", fr)])
    N["full.n"], N["full.cars"] = len(fe), span(col(fe, "cars"))
    N["full.on_site"] = span(col(fe, "cars_on_site"))
    N["full.attendance"], N["full.share"] = span(col(fe, "attendance")), span(col(fe, "drive_share"), pct)
    N["full.locked"], N["full.ramps.locked"] = len(sides(fe)[1]), len(sides(fr)[1])
    N["full.late"] = span(col(fe, "missed_kickoff_share"), pct)
    N["full.locks_at"] = lock_time(fe)
    if N["full.locked"] != len(fe) or N["full.ramps.locked"] != len(fr) or max(col(fe + fr, "locks_up_at")) > 17.75:
        raise SystemExit("the text says the full stadium locks up on every seed before 5:45 PM, with or without the ramps")
    # the public report's three cases at four kickoffs
    games = ("monday_night", "monday_815", "sunday_noon", "sunday_1pm")
    T["cases"] = cases_table(S, games)
    for c in CASES:
        s = S[c]
        any_ = rows(s, "monday_night")
        N[f"{c}.n"] = len(any_)
        N[f"{c}.attendance"], N[f"{c}.share"], N[f"{c}.per_car"] = span(col(any_, "attendance")), span(col(any_, "drive_share"), pct), span(col(any_, "people_per_car"), g0)
        N[f"{c}.cars"], N[f"{c}.on_site"] = span(col(any_, "cars")), span(col(any_, "cars_on_site"))
        N[f"{c}.off_site"], N[f"{c}.hail"] = span(col(any_, "cars_off_site")), span(col(any_, "cars_ride_hail"))
        N[f"{c}.busiest_share"] = pct(np.median(col(any_, "busiest_hour_cars") / col(any_, "cars")))
        N[f"{c}.not_site"] = pct(np.median(1 - col(any_, "cars_on_site") / col(any_, "cars")))
        for g in games:
            rs = rows(s, g)
            N[f"{c}.{g}.locked"], N[f"{c}.{g}.runs"] = len(sides(rs)[1]), len(rs)
            N[f"{c}.{g}.speed"] = pct(np.median(col(rs, "speed_share_of_ordinary")))
            N[f"{c}.{g}.late"] = pct(np.median(col(rs, "missed_kickoff_share")))
            N[f"{c}.{g}.locks_at"] = lock_time(rs)
    N["cases.seeds"] = N["center.n"]
    med = lambda g: np.median(col(rows(S["transit"], g), "speed_share_of_ordinary"))
    N["transit.shift"] = span([round(100 * abs(med(a) - med(b))) for a, b in (("monday_night", "monday_815"), ("sunday_noon", "sunday_1pm"))])
    for c in ("center", "drive"):
        if any(len(sides(rows(S[c], g))[0]) for g in games):
            raise SystemExit(f"the text says the public report's {c} case locks up on every seed at every kickoff")
    # where the cars park: the public report's center case, every parker wanting the site
    for g in park["scenarios"]:
        rs = sorted(rows(park, g), key=lambda x: x["parking_spaces"])
        k = f"park.{g}"
        N[f"{k}.runs"], N[f"{k}.locked"] = len(rs), len(sides(rs)[1])
        few, many = rs[:len(rs) // 2], rs[len(rs) // 2:]
        N[f"{k}.speed.few"], N[f"{k}.speed.many"] = (pct(np.median(col(q, "speed_share_of_ordinary"))) for q in (few, many))
        N[f"{k}.late.few"], N[f"{k}.late.many"] = (pct(np.median(col(q, "missed_kickoff_share"))) for q in (few, many))
        N[f"{k}.inflow.few"], N[f"{k}.inflow.many"] = (n0(np.median(col(q, "peak_hour_into_lots"))) for q in (few, many))
        N[f"{k}.speed.corr"] = f"{np.corrcoef(col(rs, 'parking_spaces'), col(rs, 'speed_share_of_ordinary'))[0, 1]:+.2f}"
    rs = rows(park, "monday_night")
    N["park.spaces"], N["park.cars"] = span(np.round(col(rs, "parking_spaces"), -2)), span(col(rs, "cars"))
    N["park.off_site"] = span(col(rs, "cars_off_site"))
    N["park.split"] = n0(np.median(col(rs, "parking_spaces")))

    # ---- where: roads jammed just before the area locks up, and roads failing after the game
    freeway = np.isin(geo.cls, ["motorway", "motorway_link", "trunk", "trunk_link"])
    for g in ("monday_night", "sunday_noon"):
        before = (road_share(mc, f"{g}.existing.arrival.before") >= 0.75) & ~geo.site
        after = (road_share(mc, f"{g}.existing.departure.all") >= 0.5) & ~geo.site
        k = f"where.{g}"
        N[f"{k}.runs"], N[f"{k}.after.runs"] = mc["road_groups"][f"{g}.existing.arrival.before"], mc["road_groups"][f"{g}.existing.departure.all"]
        N[f"{k}.lane_miles"] = n0(geo.lane_miles[before].sum())
        N[f"{k}.freeway"] = pct(geo.lane_miles[before & freeway].sum() / max(geo.lane_miles[before].sum(), 1e-9))
        N[f"{k}.near"], N[f"{k}.far"] = n0(geo.lane_miles[before & (geo.miles < 1)].sum()), n0(geo.lane_miles[before & (geo.miles >= 5)].sum())
        N[f"{k}.after.lane_miles"] = n0(geo.lane_miles[after].sum())
        N[f"{k}.after.reach"] = n1(geo.miles[after].max()) if after.any() else "0"
        named = {}
        for i in np.where(after & (geo.name != ""))[0]:
            named[geo.name[i]] = named.get(geo.name[i], 0) + geo.lane_miles[i]
        N[f"{k}.after.names"] = ", ".join(NAMES.get(n, n) for n in sorted(named, key=lambda n: -named[n])[:5])
    N["where.near_total"] = n0(geo.lane_miles[(geo.miles < 1) & ~geo.site].sum())
    T["where.before"] = before_table(geo, mc, ("monday_night", "sunday_noon"))
    return S, {**N, **T}, geo


def draw(S, geo):
    mc, sw = S["mc"], S["sweep"]
    two = lambda s, g: {"today's roads": rows(s, g), "with new IL-53 ramps": rows(s, g, "ramps")}
    both = ("monday_night", "sunday_noon")
    area = [("I-90", 42.050, -88.105), ("I-90", 42.008, -87.935), ("IL-53", 42.135, -88.018), ("I-290", 42.005, -88.043), ("I-294", 42.085, -87.866),
            ("O'Hare", 41.981, -87.905), ("US-14", 42.127, -88.070)]
    # the public report's center case on a Monday night, hour by hour to the kickoff
    c, key = S["center"], "monday_night.existing.arrival"
    kick = c["scenarios"]["monday_night"]["kickoff"]
    day = [(name, c["road_counts"][f"speed.{key}.{d}"], c["speed"][key]["start_h"], c["speed"][key]["step_h"])
           for name, d in (("Without a game", "base"), ("With the game", "game"))]
    F.day_strip(f"{REPORT}/figures/fig1-day.png", geo, day, [kick - 3, kick - 2, kick - 1, kick], area[:5])
    F.response(f"{REPORT}/figures/fig2-limit.png",
               [(GAMES[g] + " kickoff", "speed_share_of_ordinary", rows(mc, g), two(sw, g), (50, "half an hour below this: locks up")) for g in both])
    games = ("monday_night", "monday_815", "sunday_noon", "sunday_1pm")
    F.cases(f"{REPORT}/figures/fig3-cases.png", [(CASES[k], [(SHORT[g], rows(S[k], g)) for g in games]) for k in CASES])
    near = [("IL-53", 42.107, -88.0335), ("Euclid Ave", 42.0868, -87.992), ("Rohlwing Rd", 42.0795, -88.0225), ("Wilke Rd", 42.076, -88.0015),
            ("US-14", 42.1035, -88.0005), ("Kirchoff Rd", 42.0722, -88.016)]
    # around the site, in the shape of the whole area's frame
    ctr, k, w = geo.center, geo.k, 1.9
    west, east, south, north = F.AREA
    h = w * (north - south) * 69.05 / ((east - west) * 69.17 * k)
    zoom = (ctr[1] - w / (69.17 * k), ctr[1] + w / (69.17 * k), ctr[0] - 1.1 * h / 69.05, ctr[0] + 0.9 * h / 69.05)
    F.road_map(f"{REPORT}/figures/fig4-where.png", geo,
               [("Before the game: jammed only with a game", road_share(mc, "monday_night.existing.arrival.before"), None, area, 2),
                ("After the game, around the site: failing only with a game", road_share(mc, "monday_night.existing.departure.all"), zoom, near, 0.5)])
    F.parking(f"{REPORT}/figures/fig5-parking.png", [(GAMES[g] + " kickoff", rows(S["parking"], g)) for g in both])


# ---------------------------------------------------------------- the report

def fill(template, values):
    asked = set(re.findall(r"\{\{([^}]+)\}\}", template))
    if asked - set(values):
        raise SystemExit("report.template.md asks for values this script does not make: " + ", ".join(sorted(asked - set(values))))
    return re.sub(r"\{\{([^}]+)\}\}", lambda m: str(values[m.group(1)]), template)


def pdf(md_file, out):
    import markdown
    body = markdown.markdown(open(md_file).read(), extensions=["tables", "sane_lists"])
    # a short table stays on one page; a long one may break between rows
    parts = re.split(r"(<table>.*?</table>)", body, flags=re.S)
    body = "".join(p.replace("<table>", '<table class="long">', 1) if p.startswith("<table>") and p.count("<tr>") > 7 else p for p in parts)
    html = f"{REPORT}/.report.html"
    with open(html, "w") as f:
        f.write(f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{re.search(r"<h1>(.*?)</h1>", body).group(1)}</title>'
                f'<style>{open(f"{HERE}/print.css").read()}</style></head><body>{body}</body></html>')
    chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    subprocess.run([chrome, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={out}", f"file://{html}"],
                   check=True, capture_output=True)
    os.remove(html)


if __name__ == "__main__":
    S, values, geo = numbers()
    if "--numbers" in sys.argv:
        for k, v in values.items():
            print(f"{k} = {v}")
        sys.exit()
    text = fill(open(f"{HERE}/report.template.md").read(), values)
    os.makedirs(f"{REPORT}/figures", exist_ok=True)
    draw(S, geo)
    md = f"{REPORT}/stadium-traffic-report.md"
    with open(md, "w") as f:
        f.write(text)
    if "--pdf" in sys.argv:
        pdf(md, md[:-3] + ".pdf")
