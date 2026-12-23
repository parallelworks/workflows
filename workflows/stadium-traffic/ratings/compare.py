#!/usr/bin/env python3
"""Are two runs of the traffic-study tool the same? Every CSV table, cell for cell.

    compare.py <run folder> <run folder>        the tables of two runs (runs/<time>/)

Used to check a study split into cases against the tool's own run in one piece. Prints one line per
table that differs and a count; exits 1 when anything differs, or when the two runs did not have the
same inputs and the same version of the tool (their run.json). Needs pandas (the tool's environment).
"""
import json
import sys
from pathlib import Path

import pandas as pd


def same_study(a, b):
    """Both runs' run.json: the tool's version and the fingerprint of every input file."""
    ra, rb = (json.loads((x / "run.json").read_text()) for x in (a, b))
    odd = [f"tool version {ra['tool_version']} against {rb['tool_version']}"] if ra["tool_version"] != rb["tool_version"] else []
    odd += [f"input {k} differs" for k in sorted(set(ra["inputs"]) | set(rb["inputs"])) if ra["inputs"].get(k) != rb["inputs"].get(k)]
    plans = [x.parents[2] / "plan.json" for x in (a, b)]            # <work>/study/runs/<time> -> <work>/plan.json
    if all(p.is_file() for p in plans):
        pa, pb = (json.loads(p.read_text()) for p in plans)
        odd += [f"{k} differs: {pa.get(k)} against {pb.get(k)}" for k in ("tool_files", "scenarios", "cases", "intervals", "variant") if pa.get(k) != pb.get(k)]
    print(f"the two runs had the same {len(ra['inputs'])} input files and tool version {ra['tool_version']}" if not odd else "NOT the same study: " + "; ".join(odd))
    return len(odd)


def tables(a, b):
    names = sorted({p.name for p in a.glob("*.csv")} | {p.name for p in b.glob("*.csv")})
    unlike, different, same = same_study(a, b), 0, 0
    for n in names:
        pa, pb = a / n, b / n
        if not pa.is_file() or not pb.is_file():
            print(f"{n}: only in the {'first' if pa.is_file() else 'second'} run")
            different += 1
            continue
        if pa.read_bytes() == pb.read_bytes():
            same += 1
            continue
        da, db = pd.read_csv(pa, low_memory=False), pd.read_csv(pb, low_memory=False)
        if da.shape != db.shape or list(da.columns) != list(db.columns):
            print(f"{n}: {da.shape[0]} rows x {da.shape[1]} columns against {db.shape[0]} x {db.shape[1]}")
            different += 1
            continue
        cells, largest = 0, 0.0
        for c in da.columns:
            x, y = da[c], db[c]
            if pd.api.types.is_numeric_dtype(x) and pd.api.types.is_numeric_dtype(y):
                d = (x - y).abs()
                cells += int((d.fillna(0) > 0).sum()) + int((x.isna() != y.isna()).sum())
                largest = max(largest, float(d.max(skipna=True) or 0))
            else:
                cells += int((x.fillna("").astype(str) != y.fillna("").astype(str)).sum())
        print(f"{n}: {cells} of {da.size} cells differ, largest difference between numbers {largest:g}")
        different += 1
    rows = sum(len(pd.read_csv(a / n, low_memory=False)) for n in names if (a / n).is_file())
    print(f"{same} of {len(names)} tables are the same byte for byte ({rows} rows in the first run), {different} differ")
    return different + unlike


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sys.exit(1 if tables(Path(sys.argv[1]), Path(sys.argv[2])) else 0)
