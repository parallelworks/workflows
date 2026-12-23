#!/usr/bin/env python3
"""Volumes and travel times per road and hour, from the events of a MATSim run's last iteration.

    roads.py OUTPUT_FOLDER ROADS_CSV

Reads output_network.xml.gz (each link's length, free speed, capacity and lanes; the capacity is
turned into vehicles an hour from the network's own capacity period) and output_events.xml.gz. A vehicle counts on a link in the hour it leaves it. Its travel time on the
link is counted when it also entered the link from another one, so the first link of a trip, which
a vehicle joins part of the way along, adds to the volume and not to the travel time. Writes one
row per link and hour that saw a vehicle, and prints a one-line summary as JSON.
"""
import csv
import gzip
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def elements(path, tag):
    """Every <tag> of a gzip-compressed XML file, one at a time. Each element is taken out of the
    tree once it has been read, so the memory used does not grow with the file."""
    with gzip.open(path, "rb") as f:
        open_ones = []
        for event, e in ET.iterparse(f, events=("start", "end")):
            if event == "start":
                open_ones.append(e)
                continue
            open_ones.pop()
            if e.tag == tag:
                yield e
            if open_ones:
                open_ones[-1].remove(e)


def capacity_period_s(path):
    """The seconds a link's capacity is counted over: the capperiod of the network's <links>, an hour when absent."""
    with gzip.open(path, "rb") as f:
        for _, e in ET.iterparse(f, events=("start",)):
            if e.tag == "links":
                h, m, sec = (float(x) for x in (e.get("capperiod") or "01:00:00").split(":"))
                return h * 3600 + m * 60 + sec
    return 3600.0


def main():
    out, target = Path(sys.argv[1]), Path(sys.argv[2])
    for name in ("output_network.xml.gz", "output_events.xml.gz"):
        if not (out / name).is_file():
            sys.exit(f"::error::MATSim wrote no {name} in {out}: it did not run to its end")
    period = capacity_period_s(out / "output_network.xml.gz")
    links = {e.get("id"): {"from": e.get("from"), "to": e.get("to"), "length_m": float(e.get("length")), "freespeed_mps": float(e.get("freespeed")),
                           "capacity": float(e.get("capacity")) * 3600 / period, "lanes": float(e.get("permlanes"))}
             for e in elements(out / "output_network.xml.gz", "link")}
    entered, volume, seconds, timed = {}, {}, {}, {}
    for e in elements(out / "output_events.xml.gz", "event"):
        kind = e.get("type")
        if kind == "entered link":
            entered[e.get("vehicle")] = (e.get("link"), float(e.get("time")))
        elif kind == "left link":
            link, t = e.get("link"), float(e.get("time"))
            key = (link, int(t // 3600))
            volume[key] = volume.get(key, 0) + 1
            came = entered.pop(e.get("vehicle"), None)
            if came and came[0] == link:
                seconds[key] = seconds.get(key, 0.0) + t - came[1]
                timed[key] = timed.get(key, 0) + 1
        elif kind == "vehicle leaves traffic":
            entered.pop(e.get("vehicle"), None)
    tmp = target.with_name(target.name + ".tmp")
    with open(tmp, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["link", "from_node", "to_node", "length_m", "lanes", "capacity_vph", "hour", "vehicles", "travel_time_s", "free_flow_time_s"])
        for link, hour in sorted(volume, key=lambda k: (k[1], k[0])):
            k, key = links.get(link), (link, hour)
            if k is None:
                continue
            free = k["length_m"] / k["freespeed_mps"] if k["freespeed_mps"] > 0 else ""
            w.writerow([link, k["from"], k["to"], f"{k['length_m']:g}", f"{k['lanes']:g}", f"{k['capacity']:g}", hour, volume[key],
                        f"{seconds[key] / timed[key]:.1f}" if timed.get(key) else "", f"{free:.1f}" if free != "" else ""])
    tmp.replace(target)
    print(json.dumps({"links": len(links), "links_used": len({k[0] for k in volume}), "link_hours": len(volume), "vehicles_leaving_links": sum(volume.values()),
                      "vehicle_hours_on_links": round(sum(seconds.values()) / 3600, 2)}))


if __name__ == "__main__":
    main()
