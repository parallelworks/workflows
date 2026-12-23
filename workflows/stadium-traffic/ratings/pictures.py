"""Two pictures of a case for Design Explorer: its intersections on the map, by their worst hour's
grade, and the vehicles in queue when each 15-minute interval ends."""
from pathlib import Path

GRADE_COLORS = {"A": "#8fa9bd", "B": "#8fa9bd", "C": "#e8c45c", "D": "#ee9a3f", "E": "#de5b34", "F": "#9c1622"}
MAJOR = {"motorway": 1.6, "trunk": 1.3, "primary": 1.1, "secondary": 0.9, "motorway_link": 0.7, "tertiary": 0.6}


def draw(study, net, unit, worst, intervals, folder):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection
    from matplotlib.lines import Line2D
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    label = study.scenarios[unit["scenario"]].label
    title = f"{label if len(label) < 76 else label[:74] + '…'} · {study.cases[unit['case']].label}"
    credit = str(net.credit) if hasattr(net, "credit") and net.credit else ""

    fig, ax = plt.subplots(figsize=(9, 6.6), dpi=110)
    shut = net.closed_in(study.scenarios[unit["scenario"]].network)    # the plan's streets today, the streets it removes later
    for wide in (False, True):                  # the main roads over the local streets
        lines, widths = [], []
        for k in net.links:
            w = MAJOR.get(k.road_class)
            if (w is not None) == wide and k.id not in shut:
                lines.append(list(k.geometry.coords))
                widths.append(w or 0.3)
        ax.add_collection(LineCollection(lines, linewidths=widths, colors="#9aa3ad" if wide else "#cfd4d9", zorder=2 if wide else 1))
    xs, ys = [], []
    for i in study.intersections:
        x, y = net.xy(i.at)
        xs.append(x)
        ys.append(y)
        w = worst.get(i.name)
        if w is None:
            ax.scatter([x], [y], s=36, facecolors="white", edgecolors="#6b7480", linewidths=1.0, zorder=3)
        else:
            step = "ABCDEF".index(w["los"])
            ax.scatter([x], [y], s=(7 + 1.2 * step) ** 2, c=GRADE_COLORS[w["los"]], edgecolors="white", linewidths=0.8, zorder=4 + step)
    pad = 0.12 * max(max(xs) - min(xs), max(ys) - min(ys))
    ax.set_xlim(min(xs) - pad, max(xs) + pad)
    ax.set_ylim(min(ys) - pad, max(ys) + pad)
    ax.set_aspect("equal")
    ax.set_axis_off()
    ax.set_title(f"{title}\nEach intersection's grade in its worst hour", fontsize=11, loc="left")
    keys = [Line2D([], [], marker="o", ls="", ms=8, mfc=GRADE_COLORS[g], mec="white", label=lab) for g, lab in (("A", "A or B"), ("C", "C"), ("D", "D"), ("E", "E"), ("F", "F"))]
    keys.append(Line2D([], [], marker="o", ls="", ms=6, mfc="white", mec="#6b7480", label="not rated"))
    ax.legend(handles=keys, loc="lower left", fontsize=8, frameon=True, framealpha=0.9, title="Level of service", title_fontsize=8)
    if credit:
        fig.text(0.99, 0.01, credit, ha="right", va="bottom", fontsize=6, color="#6b7480")
    fig.tight_layout()
    fig.savefig(folder / "ratings.png")
    plt.close(fig)

    if intervals and intervals["clock"]:
        fig, ax = plt.subplots(figsize=(9, 3.6), dpi=110)
        n = len(intervals["clock"])
        ax.bar(range(n), intervals["waiting"], width=0.85, color="#de5b34")
        step = max(1, n // 12)
        ax.set_xticks(range(0, n, step))
        ax.set_xticklabels(intervals["clock"][::step], fontsize=8)
        ax.set_ylabel("Vehicles in queue", fontsize=9)
        ax.set_title(f"{title}\nVehicles in queue at the study intersections when each 15-minute interval ends", fontsize=11, loc="left")
        ax.spines[["top", "right"]].set_visible(False)
        ax.tick_params(axis="y", labelsize=8)
        fig.tight_layout()
        fig.savefig(folder / "queues.png")
        plt.close(fig)
