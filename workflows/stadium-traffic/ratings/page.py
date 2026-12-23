#!/usr/bin/env python3
"""The results page of a study: the tool's tables, read into the files the page draws from.

    page.py --work DIR --site DIR [--run SLUG] [--explorer URL]

DIR/site gets index.html with its styles and fonts, study.json (the study, the map and one line per
case), data/<scenario>.<case>.json (every hour's ratings of a case), tables/ (every CSV table the
tool wrote and its report.docx, unchanged) and stadium-ratings.html, the same page in one file
that opens without a server. Without the tool's tables (a case did not finish, so its `run` could not
assemble them) the page shows the cases that did finish, from their own summaries.
"""
import argparse
import base64
import datetime as dt
import gzip
import json
import os
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
READ = ("intersections", "movements", "ramps", "freeway_segments", "runs", "interval_summary")    # the tables the page itself draws from


def empty(x):
    return x is None or x != x                  # a table's empty cell is a NaN, the one value that is not itself


def num(x, digits=3):
    return None if empty(x) else round(float(x), digits)


def text(x):
    return None if empty(x) else str(x)


def the_map(study, net):
    """Streets, intersections and ramps in metres from the map's south-west corner."""
    xs = [c[0] for k in net.links for c in (k.geometry.coords[0], k.geometry.coords[-1])]
    ys = [c[1] for k in net.links for c in (k.geometry.coords[0], k.geometry.coords[-1])]
    x0, y0 = min(xs), min(ys)
    classes, cls, shape, proposed = [], [], [], []
    new, gone = net.closed_in("existing"), net.closed_in("proposed")    # the plan's streets, and the ones it removes
    for k in net.links:
        c = k.road_class
        if c not in classes:
            classes.append(c)
        pts = list(k.geometry.simplify(4).coords)
        flat, px, py = [], 0, 0
        for x, y in pts:
            ix, iy = round(x - x0), round(y - y0)
            flat += [ix - px, iy - py]
            px, py = ix, iy
        cls.append(classes.index(c))
        shape.append(flat)
        proposed.append(1 if k.id in new else 2 if k.id in gone else 0)
    here = lambda at: [round(v) for v in (net.xy(at)[0] - x0, net.xy(at)[1] - y0)]   # noqa: E731
    return {"width": round(max(xs) - x0), "height": round(max(ys) - y0),
            "streets": {"classes": classes, "cls": cls, "shape": shape, "proposed": proposed},
            "intersections": [{"name": i.name, "xy": here(i.at), "control": i.control} for i in study.intersections],
            "ramps": [{"name": r.name, "xy": here(r.at), "kind": r.kind} for r in study.ramps]}


def case_file(t, s, c, names, ramps, unit):
    """One case's ratings by hour, in rows the page reads by position."""
    pick = lambda df: df[(df.scenario == s) & (df.case == c)] if len(df) else df    # noqa: E731
    out = {"rate": {}, "moves": {}, "ramps": {}, "segments": {}, "runs": {}, "cautions": [], "queues": [], "ramp_methods": [], "intervals": (unit or {}).get("intervals")}
    cautions = {}
    for r in pick(t["intersections"]).itertuples():
        if r.intersection not in names:
            continue
        note = text(getattr(r, "caution", None))
        if note and note not in cautions:
            cautions[note] = len(cautions)
        out["rate"].setdefault(r.hour, []).append([
            names[r.intersection], text(r.los), num(r.delay_s, 1), num(r.max_v_c), num(getattr(r, "v_c_low", None)), num(getattr(r, "v_c_high", None)),
            text(getattr(r, "los_low", None)), text(getattr(r, "los_high", None)), num(r.entering_vph, 0), num(r.project_vph, 0),
            cautions.get(note) if note else None, text(r.status), text(r.worst_movement), text(getattr(r, "even_seed_los", None))])
    out["cautions"] = list(cautions)
    for r in pick(t["movements"]).itertuples():
        if r.intersection in names:
            out["moves"].setdefault(r.hour, {}).setdefault(str(names[r.intersection]), []).append([
                r.approach, str(r.group), num(r.lanes, 0), num(r.volume_vph, 0), num(r.capacity_vph, 0), num(r.v_c), num(r.delay_s, 1), text(r.los),
                num(r.queue_95_ft, 0), num(r.storage_ft, 0)])
    for r in pick(t["ramps"]).itertuples():
        if r.ramp in ramps and r.status == "checked":
            out["ramps"].setdefault(r.hour, []).append([ramps[r.ramp], num(r.ramp_vph, 0), num(r.ramp_v_c), num(r.freeway_vph, 0), num(r.freeway_v_c), num(r.project_vph, 0)])
            how = text(getattr(r, "method", None))             # the method as the tool's own table states it
            if how and how not in out["ramp_methods"]:
                out["ramp_methods"].append(how)
    for r in pick(t["freeway_segments"]).itertuples():
        out["segments"].setdefault(r.hour, []).append([r.segment, text(getattr(r, "los", None)), num(getattr(r, "density_pc_mi_ln", None), 1), num(getattr(r, "v_c", None)),
                                                       num(getattr(r, "project_vph", None), 0), text(r.status)])
    for r in pick(t["runs"]).itertuples():
        out["runs"][r.hour] = [int(r.passes), bool(r.settled), num(r.change_vph, 0)]
    for r in pick(t["interval_summary"]).itertuples():      # every lane group that had a queue; the page orders them
        if (num(r.most_waiting, 1) or 0) > 0:
            out["queues"].append([r.intersection, r.approach, str(r.group), num(r.most_waiting, 0), text(r.at), text(r.cleared_by), num(r.queue_95_ft_max, 0),
                                  text(r.worst_los), text(r.queue_reaches)])
    return out


def standalone(site, files):
    """The whole page in one file that opens without a server."""
    read = lambda f: (site / f).read_text(encoding="utf-8")    # noqa: E731
    b64 = lambda f: base64.b64encode((site / f).read_bytes()).decode()   # noqa: E731
    page, fonts = read("index.html"), read("fonts.css")
    for f in ("Geist-Variable.woff2", "GeistMono-Variable.woff2"):
        fonts = fonts.replace(f"./{f}", "data:font/woff2;base64," + b64(f))
    for f, css in (("fonts.css", fonts), ("theme.css", read("theme.css")), ("styles.css", read("styles.css"))):
        page = page.replace(f'<link rel="stylesheet" href="{f}">', f"<style>{css}</style>")
    data = {f: base64.b64encode(gzip.compress((site / f).read_bytes(), 9)).decode() for f in files}
    js = f"<script>window.EMBED={json.dumps(data)}</script><script>{read('app.js')}</script>"
    (site / "stadium-ratings.html").write_text(page.replace('<script src="app.js"></script>', js), encoding="utf-8")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--work", required=True)
    p.add_argument("--site", required=True)
    p.add_argument("--run", default="")
    p.add_argument("--explorer", default="")
    a = p.parse_args()
    import pandas as pd
    from ratings import open_study, read_json, write_json
    work, site = Path(a.work), Path(a.site)
    plan = read_json(work / "plan.json")
    _, study, net, _ = open_study(work, plan)
    study_all = (plan["scenario_labels"], plan["case_labels"])     # every scenario and demand case of the study file
    (site / "data").mkdir(parents=True, exist_ok=True)
    for f in os.listdir(HERE / "web"):
        shutil.copy2(HERE / "web" / f, site / f)
    merged = read_json(work / "merged.json") if (work / "merged.json").is_file() else None
    run = Path(merged["run"]) if merged else None
    units = {}
    for u in plan["units"]:
        f = work / "cases" / f"case_{u['id']}.json"
        units[u["id"]] = read_json(f) if f.is_file() else None
    geo = the_map(study, net)
    names = {x["name"]: n for n, x in enumerate(geo["intersections"])}
    ramps = {x["name"]: n for n, x in enumerate(geo["ramps"])}
    files, tables = {}, []
    if run is not None:
        t = {n: (pd.read_csv(run / f"{n}.csv") if (run / f"{n}.csv").is_file() else pd.DataFrame()) for n in READ}
        for u in plan["units"]:
            name = f"data/{u['scenario']}.{u['case']}.json"
            (site / name).write_text(json.dumps(case_file(t, u["scenario"], u["case"], names, ramps, units[u["id"]]), separators=(",", ":")), encoding="utf-8")
            files[f"{u['scenario']}.{u['case']}"] = name
        (site / "tables").mkdir(exist_ok=True)
        for table in sorted(run.glob("*.csv")):
            shutil.copy2(table, site / "tables" / table.name)
            tables.append(table.name)
        for n in ("report.docx", "run.json"):
            if (run / n).is_file():
                shutil.copy2(run / n, site / "tables" / n)
        note = site / "tables" / "READ-FIRST.txt"
        note.unlink(missing_ok=True)
        if not plan["whole"]:
            left = [] if plan["intervals"] else ["This run left out the 15-minute intervals (the form's \"Run game days in 15-minute intervals\" was off), so these files "
                                                 "hold no interval tables. That is this run's choice, not a limit of the tool: it solves them when the switch is on."]
            part = [f"This run covers part of the study: the scenarios {', '.join(plan['scenarios'])} and the demand cases {', '.join(plan['cases'])}. "
                    "A scenario whose comparison scenario is not in the run is compared with nothing in these files."] if len(plan["scenarios"]) < len(study_all[0]) or len(plan["cases"]) < len(study_all[1]) else []
            note.write_text("\n\n".join(["These are the traffic-study tool's own files, written by its code.", *left, *part]) + "\n", encoding="utf-8")
    data = {
        "title": study.study.name, "variant": plan["variant"], "variant_label": plan["variant_label"], "run": a.run, "explorer": a.explorer,
        "made": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "tool": f"traffic-study {plan['tool_version']}", "tool_files": plan.get("tool_files", ""),
        "credit": str(net.credit) if hasattr(net, "credit") and net.credit else "",
        "whole": plan["whole"], "intervals": plan["intervals"], "part": len(plan["scenarios"]) < len(study_all[0]) or len(plan["cases"]) < len(study_all[1]),
        "merged": run is not None, "report": "tables/report.docx" if run is not None and (run / "report.docx").is_file() else None,
        "scenarios": [{"id": k, "label": v.label, "year": v.year, "network": v.network, "game": bool(v.sites), "intervals": bool(v.intervals),
                       "compare_to": v.compare_to, "hours": list(v.hours)} for k, v in study.scenarios.items()],
        "cases": [{"id": k, "label": v.label} for k, v in study.cases.items()],
        "hours": {k: {"label": v.label, "begins": v.begins} for k, v in study.hours.items()},
        "units": [{"id": u["id"], "scenario": u["scenario"], "case": u["case"], "vehicle_trips_in": u["vehicle_trips_in"], "done": units[u["id"]] is not None,
                   **({k: units[u["id"]][k] for k in ("numbers", "seconds", "cores", "worst")} if units[u["id"]] else {})} for u in plan["units"]],
        "map": geo, "files": files, "tables": tables,
    }
    write_json(site / "study.json", data)
    standalone(site, ["study.json", *files.values()])
    done = sum(1 for u in units.values() if u)
    print(f"{done} of {len(units)} cases on the page" + ("" if run is not None else "; no tables from the tool, which needs every case"), flush=True)


if __name__ == "__main__":
    main()
