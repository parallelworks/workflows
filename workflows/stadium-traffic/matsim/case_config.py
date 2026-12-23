#!/usr/bin/env python3
"""The config one case runs with: the scenario's own config with this case's settings in it.

    case_config.py --scenario FOLDER --config NAME --case-dir DIR --seed N --threads N [--iterations N]

MATSim's launcher takes a config file and nothing else, and reads the files a config names from the
folder the config is in. So the case gets a folder of its own, DIR/scenario, with a link to every
entry of the scenario folder and, beside them, case-config.xml: the scenario's config with the
output folder (DIR/output), the random seed, the threads and, when asked for, the number of
iterations set. The scenario folder itself is only read. Output is written gzip-compressed, which
roads.py reads without a package MATSim's default (zstd) would need. Prints the config's path.
"""
import argparse
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

NAME = "case-config.xml"


def module(root, *names):
    """The config module called one of the names (older configs spell controller with one l)."""
    for m in root.findall("module"):
        if m.get("name") in names:
            return m
    return ET.SubElement(root, "module", {"name": names[0]})


def put(mod, name, value):
    for p in mod.findall("param"):
        if p.get("name") == name:
            p.set("value", str(value))
            return
    ET.SubElement(mod, "param", {"name": name, "value": str(value)})


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--scenario", required=True)
    p.add_argument("--config", required=True)
    p.add_argument("--case-dir", required=True)
    p.add_argument("--seed", type=int, required=True)
    p.add_argument("--threads", type=int, default=1)
    p.add_argument("--iterations", type=int)
    a = p.parse_args()
    scenario, case = Path(a.scenario).resolve(), Path(a.case_dir).resolve()
    source = scenario / a.config
    if not source.is_file():
        sys.exit(f"::error::no config file {a.config} in the scenario folder {scenario}")
    # bytes, so that the parser reads the encoding the file declares; the DOCTYPE line is ASCII
    data = source.read_bytes()
    doctype = re.search(r"<!DOCTYPE[^>]*>", data.decode("ascii", "replace"))
    try:
        root = ET.fromstring(data)
    except (ET.ParseError, ValueError, LookupError) as e:
        sys.exit(f"::error::{source} is not a MATSim config file: {e}")
    if root.tag != "config":
        sys.exit(f"::error::{source} is not a MATSim config file: its root is <{root.tag}>, not <config>")
    control = module(root, "controller", "controler")
    put(control, "outputDirectory", case / "output")
    put(control, "overwriteFiles", "deleteDirectoryIfExists")
    put(control, "compressionType", "gzip")
    if a.iterations is not None:
        put(control, "lastIteration", a.iterations)
    put(module(root, "global"), "randomSeed", a.seed)
    put(module(root, "global"), "numberOfThreads", a.threads)
    put(module(root, "qsim"), "numberOfThreads", a.threads)
    mirror = case / "scenario"
    mirror.mkdir(parents=True, exist_ok=True)
    for old in mirror.iterdir():
        if old.is_symlink() or old.name == NAME:
            old.unlink()
    for entry in scenario.iterdir():
        if entry.name != NAME:
            os.symlink(entry, mirror / entry.name)
    out = mirror / NAME
    out.write_text('<?xml version="1.0" encoding="utf-8"?>\n' + (doctype.group(0) + "\n" if doctype else "")
                   + ET.tostring(root, encoding="unicode") + "\n", encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main()
