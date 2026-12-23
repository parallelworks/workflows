#!/usr/bin/env python3
"""Does the simulator pass as many cars as the Highway Capacity Manual says a lane can?

Textbook situations with known capacity: a freeway lane, a freeway merge, a lane at a traffic
light. The same settings then run the study. Fails when one is off by more than 10%."""
import argparse, json, os, re, shutil, subprocess, sys

import common as C
import simulate

M = C.CFG["model"]


def run(work, nodes, edges, flows, count, extra=""):
    os.makedirs(work, exist_ok=True)
    w = lambda n, s: open(f"{work}/{n}", "w").write(s)
    w("n.nod.xml", "<nodes>" + "".join(f'<node id="{i}" x="{x}" y="{y}" type="{t}"/>' for i, x, y, t in nodes) + "</nodes>")
    w("n.edg.xml", "<edges>" + "".join(f'<edge id="{i}" from="{a}" to="{b}" numLanes="{n}" speed="{v}" priority="{p}"/>'
                                       for i, a, b, n, v, p in edges) + "</edges>")
    subprocess.run([C.binary("netconvert"), "-n", f"{work}/n.nod.xml", "-e", f"{work}/n.edg.xml", "-o", f"{work}/n.net.xml",
                    "--no-internal-links", "--no-turnarounds"], check=True, capture_output=True)
    net = open(f"{work}/n.net.xml").read()
    states = re.search(r'<phase duration="\d+" +state="(\w+)"', net)
    w("r.rou.xml", '<routes><vType id="c"/>' + "".join(
        f'<flow id="{a}" type="c" from="{a}" to="{b}" begin="0" end="5400" vehsPerHour="{v}" departLane="best" '
        f'departSpeed="max"/>' for a, b, v in flows) + "</routes>")
    w("a.add.xml", "<additional>" + (extra.replace("GG", "G" * len(states[1])).replace("RR", "r" * len(states[1])) if states else "")
      + f'<edgeData id="e" file="{work}/e.xml" begin="1800" end="5400" period="3600"/></additional>')
    subprocess.run([C.binary("sumo"), "-n", f"{work}/n.net.xml", "-r", f"{work}/r.rou.xml", "-a", f"{work}/a.add.xml",
                    "-e", "5400", "--no-step-log"] + simulate.MESO, check=True, capture_output=True)
    e = re.search(rf'<edge id="{count}"[^>]*entered="(\d+)"', open(f"{work}/e.xml").read())
    return int(e[1])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    work = os.path.abspath(a.out + ".work")
    rows = []
    fr = [("a", 0, 0, "priority"), ("b", 2000, 0, "priority"), ("c", 2300, 0, "priority"), ("d", 5000, 0, "priority"),
          ("r", 1500, -300, "priority")]
    v = run(work, fr, [("ab", "a", "b", 3, 27, 14), ("bc", "b", "c", 4, 27, 14), ("cd", "c", "d", 3, 27, 14),
                       ("rb", "r", "b", 1, 18, 9)], [("ab", "cd", 9000)], "cd")
    rows.append(("Freeway lane, demand above capacity", v / 3, 2250, "HCM basic freeway segment at 55 to 60 mph: 2,250 to 2,300 cars/h/lane"))
    v = run(work, fr, [("ab", "a", "b", 3, 27, 14), ("bc", "b", "c", 4, 27, 14), ("cd", "c", "d", 3, 27, 14),
                       ("rb", "r", "b", 1, 18, 9)], [("ab", "cd", 6500), ("rb", "cd", 1200)], "cd")
    rows.append(("Freeway lane after a merge", v / 3, 2250, "HCM merge segment: same as the freeway downstream"))
    # the last case is a short approach, 40 m, which a wrong red-light delay would choke
    for share, length in ((0.25, 400), (0.4, 400), (0.6, 400), (0.4, 40)):
        g = int(120 * share)
        v = run(work, [("z", -1500, 0, "priority"), ("a", 800 - length, 0, "priority"), ("b", 800, 0, "traffic_light"), ("c", 1600, 0, "priority"),
                       ("s", 800, -600, "priority"), ("n", 800, 600, "priority")],
                [("za", "z", "a", 2, 17.9, 5), ("ab", "a", "b", 2, 17.9, 5), ("bc", "b", "c", 2, 17.9, 5), ("sb", "s", "b", 1, 17.9, 5), ("bn", "b", "n", 1, 17.9, 5)],
                [("za", "bc", 6000)], "bc",
                f'<tlLogic id="b" type="static" programID="x" offset="0"><phase duration="{g}" state="GG"/>'
                f'<phase duration="{120 - g}" state="RR"/></tlLogic>')
        rows.append((f"Lane at a traffic light, green {share:.0%} of the time" + (", short approach" if length < 100 else ""), v / 2, 1900 * share,
                     "HCM signalized intersection: 1,900 cars/h of green"))
    shutil.rmtree(work)
    out = [{"case": n, "simulated": round(s), "manual": round(m), "error": round(s / m - 1, 3), "source": src} for n, s, m, src in rows]
    json.dump(out, open(a.out, "w"), indent=1)
    for r in out:
        print(f"{r['case']:<52} simulated {r['simulated']:>5}  manual {r['manual']:>5}  {r['error']:+.1%}")
    if max(abs(r["error"]) for r in out) > 0.10:
        sys.exit("::error::the simulator's capacities are more than 10% off the Highway Capacity Manual: "
                 "do not trust a study run with these settings")


if __name__ == "__main__":
    main()
