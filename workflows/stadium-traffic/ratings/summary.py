"""What one case found, in a few numbers and two pictures, for Design Explorer and the results page."""
from pathlib import Path

GRADES = "ABCDEF"


def hour_at_worst(result, name, rating):
    """One intersection in one solved hour, read at its worst. The tool gives an hour several ratings
    when its route choice did not settle: the summary counts the worst of them."""
    grade, delay, v_c = rating["los"], rating["delay_s"], rating["max_v_c"]
    for other in result["swings"].get(name, []):
        if "los" in other:
            grade, delay = max(grade, other["los"]), max(delay, other["delay_s"])
    for bound in result["ranges"].get(name, ()):
        v_c = max(v_c, bound)
    queue = 0.0
    for group in rating.get("groups", []):
        queue = max(queue, group.get("queue_95_ft") or 0.0)
    return grade, delay, v_c, queue


def worst_by_intersection(results):
    """{intersection: its worst hour's facts} over a case's solved hours."""
    out = {}
    for result in results:
        for name, rating in result["ratings"].items():
            if "los" not in rating:
                continue
            grade, delay, v_c, queue = hour_at_worst(result, name, rating)
            best = out.get(name)
            if best is None:
                out[name] = {"los": grade, "delay_s": delay, "v_c": v_c, "hour": result["hour"], "settled": result["settled"], "queue_95_ft": queue}
                continue
            if (grade, delay) > (best["los"], best["delay_s"]):
                best.update(los=grade, delay_s=delay, hour=result["hour"], settled=result["settled"])
            best["v_c"], best["queue_95_ft"] = max(best["v_c"], v_c), max(best["queue_95_ft"], queue)
    return out


def of_case(pipeline, study, net, bg, unit, folder):
    from trafficstudy import interval_model
    s, c = unit["scenario"], unit["case"]
    results = [pipeline.solve(study, net, bg, None, s, c, h) for h in unit["hours"]]
    worst = worst_by_intersection(results)
    numbers = {
        "intersections_rated": len(worst),
        "intersections_at_e_or_f": sum(1 for x in worst.values() if x["los"] in "EF"),
        "intersections_at_f": sum(1 for x in worst.values() if x["los"] == "F"),
        "worst_v_c": round(max((x["v_c"] for x in worst.values()), default=0.0), 3),
        "worst_delay_s": round(max((x["delay_s"] for x in worst.values()), default=0.0), 1),
        "longest_queue_ft": round(max((x["queue_95_ft"] for x in worst.values()), default=0.0)),
        "hours_not_settled": sum(1 for r in results if not r["settled"]),
    }
    intervals = None
    if unit["intervals"]:
        rows, summary = interval_model.run(study, net, bg, None, s, c)
        by_time = {}
        for x in rows:
            by_time[x["interval"]] = by_time.get(x["interval"], 0.0) + x["waiting_after"]
        numbers["most_vehicles_waiting"] = round(max(by_time.values(), default=0.0))
        numbers["lane_groups_not_cleared"] = sum(1 for x in summary if x["cleared_by"] == "not cleared")
        order, seen = [], set()
        for x in rows:                          # in the order the intervals ran, which crosses midnight on a weeknight
            if x["interval"] not in seen:
                seen.add(x["interval"])
                order.append(x["interval"])
        intervals = {"clock": order, "waiting": [round(by_time[t], 1) for t in order]}
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    try:
        from pictures import draw
        draw(study, net, unit, worst, intervals, folder / "images")
    except Exception as e:                      # a picture never fails a case
        print(f"::warning::case {unit['id']}: no pictures ({type(e).__name__}: {e})", flush=True)
    tmp = folder / "results.out.tmp"
    tmp.write_text("".join(f"{v} {k}\n" for k, v in numbers.items()), encoding="utf-8")
    tmp.replace(folder / "results.out")
    return {"numbers": numbers, "worst": worst, "intervals": intervals,
            "hours": [{"hour": r["hour"], "passes": r["passes"], "settled": r["settled"], "change_vph": round(r["change_vph"], 1)} for r in results]}
