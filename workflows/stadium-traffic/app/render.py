#!/usr/bin/env python3
"""Pictures of one game day: the area's roads colored by how slow they are, the ordinary day
beside the same day with the game, quarter hour by quarter hour.

The roads are drawn once per view as a picture of which road lies under each pixel, so a frame
is a lookup. Per game day it writes an animation of the whole area (.gif) and two stills: the
slowest quarter hour before the game over the area, and after the game around the site.

    python render.py <model directory> <run's .json> <output directory> [--light]
"""
import json, math, os, sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.sparse import csr_matrix

import common as C

# how slow: share of the speed of an empty road, the limits of the four colors
LIMITS = (0.7, 0.5, 0.3)
LEVELS = ("over 70%", "50 to 70%", "30 to 50%", "under 30%")
# one hue, checked for the dark and the light background (lightness steps, contrast)
THEMES = {
    "dark": {"bg": "#111418", "panel": "#151c25", "road": "#343b43", "freeway": "#4b535c", "text": "#e9f1fa",
             "muted": "#9da5ad", "accent": "#5b9ccf", "slow": ("#a64643", "#ff6056", "#ffc1b8")},
    "light": {"bg": "#ffffff", "panel": "#ffffff", "road": "#d6d9dc", "freeway": "#b4b8bc", "text": "#0a101b",
              "muted": "#4e5664", "accent": "#06354f", "slow": ("#f18d89", "#ea4841", "#a11a1b")},
}
WIDTH = {"motorway": 3.2, "trunk": 2.2, "primary": 2.0, "secondary": 1.5, "tertiary": 1.0, "motorway_link": 1.4,
         "trunk_link": 1.0, "primary_link": 1.0, "secondary_link": 1.0, "tertiary_link": 1.0,
         "residential": 0.6, "unclassified": 0.6}
PLACES = (("I-90", 42.0265, -87.957), ("IL-53", 42.134, -88.047), ("I-294", 42.088, -87.862), ("O'Hare", 41.982, -87.925))
SS = 2  # the index picture is drawn at twice the size and averaged down


def rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def font(size):
    return ImageFont.load_default(size=size)


def clock(h):
    h = h % 24
    m = int(round(h * 60))
    return f"{(m // 60 - 1) % 12 + 1}:{m % 60:02d} {'AM' if m < 720 else 'PM'}"


def stretches(info, ids, reach=450.0):
    """Each road with the same-named road before and after it, up to a quarter mile each way: a
    map shows stretches of road, not the 40 m in front of each traffic light."""
    pos = {e: k for k, e in enumerate(ids)}
    nxt, prv = {}, {}
    by_from = {}
    for e in ids:
        by_from.setdefault(info[e]["from"], []).append(e)
    for e in ids:
        i = info[e]
        if not i["name"]:
            continue
        same = [o for o in by_from.get(i["to"], ()) if info[o]["name"] == i["name"] and info[o]["to"] != i["from"]]
        if len(same) == 1:
            nxt[e] = same[0]
            prv.setdefault(same[0], e)
    rows, cols = [], []
    for e in ids:
        group = [e]
        for step in (nxt, prv):
            o, far = e, 0.0
            while o in step and far < reach:
                o = step[o]
                if o in group:
                    break
                group.append(o)
                far += info[o]["len"]
        rows += [pos[e]] * len(group)
        cols += [pos[o] for o in group]
    return csr_matrix((np.ones(len(rows), np.float32), (rows, cols)), shape=(len(ids), len(ids)))


class View:
    """One framing of the map at one size and theme."""

    def __init__(self, info, ids, box, width, theme, local=False):
        self.t = THEMES[theme]
        la0, la1, lo0, lo1 = box
        k = math.cos(math.radians((la0 + la1) / 2))
        self.w = width
        self.h = int(round(width * (la1 - la0) / ((lo1 - lo0) * k)))
        W, H = self.w * SS, self.h * SS
        self.xy = lambda la, lo: ((lo - lo0) / (lo1 - lo0) * W, (la1 - la) / (la1 - la0) * H)
        index = Image.new("I", (W, H), 0)
        base = Image.new("RGB", (W, H), self.t["panel"])
        di, db = ImageDraw.Draw(index), ImageDraw.Draw(base)
        scale = SS * width / 520 * (2.4 if local else 1.0)
        order = sorted(range(len(ids)), key=lambda j: WIDTH.get(info[ids[j]]["cls"], 0))
        for j in order:
            i = info[ids[j]]
            wd = WIDTH.get(i["cls"])
            if wd is None or (wd < 1.0 and not local):
                continue
            pts = [self.xy(la, lo) for la, lo in i["shape"]]
            if not any(-50 < x < W + 50 and -50 < y < H + 50 for x, y in pts):
                continue
            px = max(1, int(round(wd * scale)))
            # each direction on its own side of the line, as it is driven
            (x0, y0), (x1, y1) = pts[0], pts[-1]
            d = math.hypot(x1 - x0, y1 - y0) or 1.0
            ox, oy = -(y1 - y0) / d * px * 0.55, (x1 - x0) / d * px * 0.55
            pts = [(x + ox, y + oy) for x, y in pts]
            di.line(pts, fill=j + 1, width=px)
            db.line(pts, fill=self.t["freeway" if i["cls"] == "motorway" else "road"], width=px)
        self.index = np.asarray(index, np.int32)
        self.base = np.asarray(base, np.uint8)
        self.colors = np.array([(0, 0, 0)] + [rgb(c) for c in self.t["slow"]], np.uint8)
        self.site = self.xy(*C.CFG["site"]["center"])
        self.local = local

    def draw(self, level):
        """level: 0 to 3 per road. Returns the picture of the roads at this size."""
        lv = np.concatenate([[0], level])[self.index]
        img = np.where((lv > 0)[..., None], self.colors[lv], self.base)
        out = Image.fromarray(img, "RGB").resize((self.w, self.h), Image.Resampling.BOX)
        d = ImageDraw.Draw(out)
        x, y = self.site[0] / SS, self.site[1] / SS
        r = 7 if not self.local else 12
        d.ellipse((x - r, y - r, x + r, y + r), outline=self.t["accent"], width=2)
        f = font(11)
        d.text((x + r + 4, y - 7), "Stadium", fill=self.t["text"], font=f, stroke_width=2, stroke_fill=self.t["panel"])
        if not self.local:
            for name, la, lo in PLACES:
                px, py = self.xy(la, lo)
                d.text((px / SS, py / SS), name, fill=self.t["muted"], font=f, stroke_width=2, stroke_fill=self.t["panel"], anchor="mm")
        return out


class Atlas:
    """What every picture of one road network shares."""

    def __init__(self, info, theme="dark", width=430):
        self.info, self.ids = info, list(info)
        self.pos = {e: k for k, e in enumerate(self.ids)}
        self.free = np.array([max(i["len"] / i["speed"], 0.1) for i in info.values()], np.float32)
        self.near = stretches(info, self.ids)
        self.near_free = self.near @ self.free
        self.site = np.array([i["cls"].startswith("site") for i in info.values()])
        self.lane_m = np.array([i["len"] * i["lanes"] for i in info.values()], np.float32)
        self.theme, self.t = theme, THEMES[theme]
        b = C.CFG["network"]["boundary"]
        la, lo = [p[1] for p in b], [p[0] for p in b]
        self.area = View(info, self.ids, (min(la), max(la), min(lo), max(lo)), width, theme)
        c = C.CFG["site"]["center"]
        dy, dx = 0.048, 0.048 / math.cos(math.radians(c[0])) * self.area.w / self.area.h
        self.local = View(info, self.ids, (c[0] - dy, c[0] + dy, c[1] - dx, c[1] + dx), width, theme, local=True)

    def levels(self, z_ids, t):
        """0 to 3 per road and quarter hour, from travel times (roads x quarters) over a stretch."""
        at = np.array([self.pos[e] for e in z_ids])
        full = np.repeat(self.free[:, None], t.shape[1], axis=1)
        full[at] = t
        share = self.near_free[:, None] / np.maximum(self.near @ full, 1e-6)
        lv = (share < LIMITS[0]).astype(np.int8) + (share < LIMITS[1]) + (share < LIMITS[2])
        lv[self.site] = 0
        return lv

    def legend(self, d, x, y):
        f = font(12)
        d.text((x, y), "Speed, share of an empty road's:", fill=self.t["muted"], font=f, anchor="lm")
        x += d.textlength("Speed, share of an empty road's:", font=f) + 12
        for name, col in zip(LEVELS, (self.t["freeway"],) + self.t["slow"]):
            d.line((x, y, x + 18, y), fill=col, width=4)
            d.text((x + 24, y), name, fill=self.t["text"], font=f, anchor="lm")
            x += 24 + d.textlength(name, font=f) + 16

    def sheet(self, panels, titles, head, sub, foot=None, bar=None):
        """Panels side by side under a heading; bar: (position 0..1, kickoff 0..1 or None, label)."""
        t, pad, gap = self.t, 16, 12
        w = pad * 2 + sum(p.width for p in panels) + gap * (len(panels) - 1)
        top, bottom = 78, 64 if bar else 34
        img = Image.new("RGB", (w, top + panels[0].height + bottom), t["bg"])
        d = ImageDraw.Draw(img)
        d.text((pad, 12), head, fill=t["text"], font=font(17))
        d.text((pad, 35), sub, fill=t["muted"], font=font(12))
        x = pad
        for p, name in zip(panels, titles):
            d.text((x, 58), name, fill=t["text"], font=font(13))
            img.paste(p, (x, top))
            x += p.width + gap
        y = top + panels[0].height
        if bar:
            at, kick, label = bar
            d.text((pad, y + 20), label, fill=t["text"], font=font(18), anchor="lm")
            x0, x1 = pad + 290, w - pad
            d.line((x0, y + 20, x1, y + 20), fill=t["freeway"], width=3)
            d.line((x0, y + 20, x0 + (x1 - x0) * at, y + 20), fill=t["accent"], width=3)
            px = x0 + (x1 - x0) * at
            d.ellipse((px - 5, y + 15, px + 5, y + 25), fill=t["accent"])
            if kick is not None:
                kx = x0 + (x1 - x0) * kick
                d.line((kx, y + 11, kx, y + 29), fill=t["text"], width=1)
                d.text((kx + 4, y + 9), foot or "", fill=t["muted"], font=font(11), anchor="lm")
            self.legend(d, pad, y + 48)
        else:
            self.legend(d, pad, y + 17)
        return img


def summary(u, sc):
    a = u["arrival"]
    cars = f"{a['cars']:,} cars"
    if a.get("cars_off_site") or a.get("cars_ride_hail"):
        cars += f": {a['cars_on_site']:,} park on the site, {a['cars_off_site']:,} off it, {a['cars_ride_hail']:,} drop off"
    area = a["area"]
    fate = f"the area locks up at {clock(area['locks_up_at'])}" if area["locks_up"] else \
        f"the area holds, at {area['speed_share']:.0%} of its ordinary speed in the worst half hour"
    roads = "with the new ramps" if u["roads"] == "ramps" else "on today's roads"
    return f"{sc['label']}, {roads}  ·  case {u['case']}", f"{cars}; {fate}"


def game_day(atlas, u, z, out):
    """traffic.gif, before.png and after.png of one game day, in the directory out; z: the run's .npz."""
    os.makedirs(out, exist_ok=True)
    sc, sim = C.CFG["scenarios"][u["scenario"]], C.CFG["simulation"]
    head, sub = summary(u, sc)
    lv, start = {}, {}
    for phase in ("arrival", "departure"):
        for day in ("base", "game"):
            lv[phase, day] = atlas.levels(z["ids"], z[f"{phase}_t_{day}"])
        start[phase] = sc["kickoff"] + (sim["game_h"] if phase == "departure" else 0) + sim[f"{phase}_window_h"][0] + sim["warmup_h"]
    titles = ("The day without a game", "The same day with the game")
    frames = []
    for phase in ("arrival", "departure"):
        n = lv[phase, "base"].shape[1]
        for k in range(n):
            now = start[phase] + k / 4
            when = "before the game" if now < sc["kickoff"] else "during the game" if now < sc["kickoff"] + sim["game_h"] else "after the game"
            span = start["arrival"], start["departure"] + lv["departure", "base"].shape[1] / 4
            # the two windows share one bar, the hours of the game itself squeezed out of it
            cut = max(0.0, start["departure"] - (start["arrival"] + lv["arrival", "base"].shape[1] / 4))
            at = ((now - span[0]) - (cut if phase == "departure" else 0)) / (span[1] - span[0] - cut)
            kick = (sc["kickoff"] - span[0]) / (span[1] - span[0] - cut)
            panels = [atlas.area.draw(lv[phase, day][:, k]) for day in ("base", "game")]
            frames.append(atlas.sheet(panels, titles, head, sub, "kickoff", (at, kick, f"{clock(now)}, {when}")))
    first = frames[0].quantize(colors=64, dither=Image.Dither.NONE)
    rest = [f.quantize(palette=first, dither=Image.Dither.NONE) for f in frames[1:]]
    first.save(f"{out}/traffic.gif.tmp", format="GIF", save_all=True, append_images=rest, duration=380, loop=0, optimize=True)
    os.replace(f"{out}/traffic.gif.tmp", f"{out}/traffic.gif")
    # the stills: the quarter hour with the most road slowed only by the game
    for phase, view, name in (("arrival", atlas.area, "before"), ("departure", atlas.local, "after")):
        extra = (lv[phase, "game"] >= 2) & (lv[phase, "base"] < 2)
        k = int(np.argmax((extra * atlas.lane_m[:, None]).sum(axis=0)))
        now = start[phase] + k / 4
        panels = [view.draw(lv[phase, day][:, k]) for day in ("base", "game")]
        where = "the whole area" if view is atlas.area else "around the site"
        img = atlas.sheet(panels, titles, head, f"{sub}  ·  {clock(now)}, {name} the game, {where}")
        img.save(f"{out}/{name}.png.tmp", format="PNG", optimize=True)
        os.replace(f"{out}/{name}.png.tmp", f"{out}/{name}.png")


def main():
    model, run, out = sys.argv[1:4]
    theme = "light" if "--light" in sys.argv else "dark"
    u = json.load(open(run))
    info = json.load(open(f"{model}/edges.json"))[u["roads"]]
    game_day(Atlas(info, theme), u, np.load(run[:-5] + ".npz"), out)


if __name__ == "__main__":
    main()
