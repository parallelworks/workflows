#!/usr/bin/env python3
"""The study's tables, from the cases that finished.

    collect.py --study DIR --expected N

DIR/results gets roads.csv (every case's volumes and travel times per road and hour, one after
another, with the case's number and seed in front) and cases.csv (one line per case: its seed, what
it took and what moved). Prints how many of the N cases finished; a case without its case.json did
not run to its end and is left out.
"""
import argparse
import csv
import json
from pathlib import Path


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--study", required=True)
    p.add_argument("--expected", type=int, required=True)
    a = p.parse_args()
    study = Path(a.study)
    out = study / "results"
    out.mkdir(parents=True, exist_ok=True)
    done = []
    for n in range(1, a.expected + 1):
        f = study / "cases" / f"case_{n}" / "case.json"
        if f.is_file() and (f.parent / "roads.csv").is_file():
            done.append(json.loads(f.read_text()))
    with open(out / "roads.csv.tmp", "w", newline="") as f:
        w, header = csv.writer(f), None
        for c in done:
            with open(study / "cases" / f"case_{c['case']}" / "roads.csv", newline="") as g:
                rows = csv.reader(g)
                first = next(rows)
                if header is None:
                    header = first
                    w.writerow(["case", "seed", *header])
                w.writerows([c["case"], c["seed"], *r] for r in rows)
    (out / "roads.csv.tmp").replace(out / "roads.csv")
    with open(out / "cases.csv.tmp", "w", newline="") as f:
        w = csv.writer(f)
        keys = ["links", "links_used", "link_hours", "vehicles_leaving_links", "vehicle_hours_on_links"]
        w.writerow(["case", "seed", "threads", "host", "matsim_seconds", *keys])
        w.writerows([c["case"], c["seed"], c["threads"], c["host"], c["matsim_seconds"], *(c["roads"][k] for k in keys)] for c in done)
    (out / "cases.csv.tmp").replace(out / "cases.csv")
    print(f"{len(done)} of {a.expected} cases finished")


if __name__ == "__main__":
    main()
