"""The report's figures, drawn by build.py from the runs' files in ../data."""
import gzip, json, math

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D

INK, INK2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
BLUE, ORANGE, GRAY = "#257de0", "#f47230", "#b5b5b5"
RAMP = ["#f29a9a", "#e45a5b", "#c22f31", "#8a1a1c"]   # share of game days, light to dark
CLASSES = [(0.10, "10 to 35%"), (0.35, "35 to 65%"), (0.65, "65 to 90%"), (0.90, "over 90%")]
AREA = (-88.125, -87.855, 41.972, 42.165)             # the study area's frame: west, east, south, north

plt.rcParams.update({
    "font.family": ["Helvetica Neue", "Helvetica", "Arial", "DejaVu Sans"], "font.size": 8.5,
    "text.color": INK, "axes.labelcolor": INK2, "axes.edgecolor": AXIS, "axes.linewidth": 0.8,
    "xtick.color": INK2, "ytick.color": INK2, "xtick.labelsize": 8, "ytick.labelsize": 8,
    "axes.titlesize": 9.5, "axes.titlelocation": "left",
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.color": GRID,
    "grid.linewidth": 0.8, "axes.axisbelow": True, "legend.frameon": False, "legend.fontsize": 8,
    "figure.dpi": 100, "savefig.dpi": 200, "savefig.bbox": "tight", "savefig.pad_inches": 0.08,
})


def thousands(ax, axis="x"):
    f = matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}")
    (ax.xaxis if axis == "x" else ax.yaxis).set_major_formatter(f)


def dots(ax, x, y, color, label=None, size=30, marker="o", z=3):
    return ax.scatter(x, y, s=size, c=color, marker=marker, edgecolors="white", linewidths=1.0, label=label, zorder=z)


def inflow(path, panels):
    """What wants in against what gets in, per hour. panels: [(title, {label: game days})]."""
    fig, axes = plt.subplots(1, len(panels), figsize=(7.4, 2.8), sharey=True, sharex=True)
    wanted = max(r["busiest_hour_cars"] for _, series in panels for rs in series.values() for r in rs)
    got = max(r["peak_hour_into_lots"] for _, series in panels for rs in series.values() for r in rs)
    top = math.ceil(got * 1.12 / 1000) * 1000
    for ax, (title, series) in zip(axes, panels):
        for (label, rs), color, marker in zip(series.items(), (BLUE, ORANGE), ("o", "^")):
            dots(ax, [r["busiest_hour_cars"] for r in rs], [r["peak_hour_into_lots"] for r in rs], color, label, marker=marker)
        ax.plot([0, top], [0, top], color=INK2, linewidth=1.2, dashes=(6, 4), zorder=2)
        ax.annotate("everyone gets in\nwhen they planned to", (top * 0.9, top * 0.9), xytext=(8, -2), textcoords="offset points",
                    ha="left", va="top", fontsize=7.5, color=INK2)
        ax.set_title(title)
        ax.set_xlabel("Cars wanting to arrive in the busiest hour")
        ax.set_xlim(0, wanted * 1.04), ax.set_ylim(0, top)
        thousands(ax, "x"), thousands(ax, "y")
    axes[0].set_ylabel("Most cars entering the lots in any hour")
    axes[0].legend(loc="lower right", handletextpad=0.2, borderaxespad=0.2)
    fig.tight_layout(w_pad=1.5)
    fig.savefig(path)
    plt.close(fig)


def response(path, panels):
    """A result against the number of cars, one panel per kickoff. panels: [(title, key of the
    result, game days with every assumption varied, {label: game days}, (reference value, its name))]."""
    fig, axes = plt.subplots(1, len(panels), figsize=(7.4, 3.0), sharex=True, sharey=True)
    for ax, (title, key, context, series, ref) in zip(axes, panels):
        dots(ax, [r["cars"] for r in context], [100 * r[key] for r in context], GRAY, "every assumption varied", size=16, z=2)
        for (label, rs), color, marker in zip(series.items(), (BLUE, ORANGE), ("o", "^")):
            dots(ax, [r["cars"] for r in rs], [100 * r[key] for r in rs], color, label, marker=marker)
        # the threshold: dashed, in the secondary ink, named where it ends
        ax.axhline(ref[0], color=INK2, linewidth=1.2, dashes=(6, 4), zorder=2)
        ax.annotate(ref[1], (1, ref[0]), xycoords=("axes fraction", "data"), xytext=(-2, 3), textcoords="offset points",
                    ha="right", va="bottom", fontsize=7.5, color=INK2)
        ax.set_title(title)
        ax.set_xlabel("Cars per game")
        ax.set_ylim(0, 105), ax.set_xlim(left=0)
        ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(decimals=0))
        thousands(ax, "x")
    axes[0].set_ylabel("Area speed in the worst half hour,\nshare of the same day without a game")
    axes[-1].legend(loc="upper right", handletextpad=0.2, borderaxespad=0.3)
    fig.tight_layout(w_pad=1.5)
    fig.savefig(path)
    plt.close(fig)


class Geo:
    """The road map of the runs' results page (site/geo.json): today's roads first, then the
    ramps of the other network."""

    def __init__(self, path):
        g = json.load(gzip.open(path, "rt"))
        e = g["edges"]
        self.center = g["center"]
        self.name = np.array(g["names"])[e["name"]]
        self.cls = np.array(g["classes"])[e["cls"]]
        self.site = np.char.startswith(self.cls.astype(str), "site")      # driveways, gates and lots
        self.today = np.arange(len(self.name)) < g["existing"]
        self.lane_miles = np.array(e["len"]) / 1609 * np.array(e["lanes"])
        self.shape = []
        for s in e["shape"]:
            a = np.array(s, float).reshape(-1, 2).cumsum(axis=0)
            self.shape.append(np.stack([-88 + a[:, 1] / 1e5, 42 + a[:, 0] / 1e5], 1))
        mid = np.array([s[len(s) // 2] for s in self.shape])
        self.k = math.cos(math.radians(self.center[0]))
        self.miles = np.hypot((mid[:, 1] - self.center[0]) * 69.05, (mid[:, 0] - self.center[1]) * 69.17 * self.k)


def road_map(path, geo, panels):
    """Roads colored by the share of game days in which they are affected. panels: [(title, share
    per road, (west, east, south, north) or None for the whole area, [(label, lat, lon)], miles of the scale bar)]."""
    fig, axes = plt.subplots(1, len(panels), figsize=(7.4, 4.0))
    local = np.isin(geo.cls, ["residential", "unclassified"])
    free = np.isin(geo.cls, ["motorway", "motorway_link", "trunk"])
    main = ~local & ~free & ~geo.site
    for ax, (title, share, box, labels, bar) in zip(axes, panels):
        b, wide = box or AREA, box is None
        if not wide:
            ax.add_collection(LineCollection([geo.shape[i] for i in np.where(local)[0]], colors="#e9e9e9", linewidths=0.4, zorder=1))
        ax.add_collection(LineCollection([geo.shape[i] for i in np.where(main)[0]], colors="#d6d6d6", linewidths=0.35 if wide else 0.9, zorder=1))
        ax.add_collection(LineCollection([geo.shape[i] for i in np.where(free)[0]], colors="#c0c0c0", linewidths=0.9 if wide else 1.8, zorder=1))
        for n, ((lo, _), color) in enumerate(zip(CLASSES, RAMP)):
            hi = CLASSES[n + 1][0] if n + 1 < len(CLASSES) else 2
            pick = np.where((share >= lo) & (share < hi) & ~geo.site)[0]
            if len(pick):
                ax.add_collection(LineCollection([geo.shape[i] for i in pick], colors=color, capstyle="round", zorder=3 + n,
                                                 linewidths=np.where(free[pick], 2.0, 1.2) * (1.0 if wide else 1.5)))
        ax.plot(geo.center[1], geo.center[0], marker="o", ms=7, mfc="white", mec=INK, mew=1.4, zorder=20)
        ax.annotate("Stadium site", (geo.center[1], geo.center[0]), xytext=(0, 7), textcoords="offset points", ha="center",
                    fontsize=7.5, fontweight="bold", zorder=21, bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.85))
        for text, lat, lon in labels:
            ax.annotate(text, (lon, lat), ha="center", va="center", fontsize=6.8, color=INK2, zorder=19,
                        bbox=dict(boxstyle="round,pad=0.12", fc="white", ec="none", alpha=0.8))
        ax.set_xlim(b[0], b[1]), ax.set_ylim(b[2], b[3])
        ax.set_aspect(1 / geo.k)
        ax.set_title(title, fontsize=8.6)
        ax.grid(False)
        ax.set_xticks([]), ax.set_yticks([])
        for s in ax.spines.values():
            s.set_visible(True), s.set_color(AXIS)
        x0, y0 = b[0] + 0.04 * (b[1] - b[0]), b[2] + 0.04 * (b[3] - b[2])
        ax.plot([x0, x0 + bar / (69.17 * geo.k)], [y0, y0], color=INK, linewidth=1.5, solid_capstyle="butt", zorder=20)
        ax.annotate(f"{bar:g} miles", (x0, y0), xytext=(0, 3), textcoords="offset points", fontsize=7, zorder=20)
    fig.legend(handles=[Line2D([], [], color=c, linewidth=2.5, label=t) for (_, t), c in zip(CLASSES, RAMP)], loc="lower center", ncol=4,
               title="Share of the game days in which the road is affected", title_fontsize=8, bbox_to_anchor=(0.5, -0.01),
               handlelength=1.6, columnspacing=1.4)
    fig.tight_layout(rect=(0, 0.08, 1, 1), w_pad=1.0)
    fig.savefig(path)
    plt.close(fig)
