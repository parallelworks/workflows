"use strict";
const $ = id => document.getElementById(id);
const el = (t, a = {}, ...kids) => { const e = document.createElement(t); for (const k in a) k in e ? e[k] = a[k] : e.setAttribute(k, a[k]); e.append(...kids); return e; };
const fmt = (n, d = 0) => n == null || !isFinite(n) ? "–" : n.toLocaleString("en-US", { maximumFractionDigits: d, minimumFractionDigits: d });
const clock = h => { h = ((h % 24) + 24) % 24; const m = Math.round(h * 60), hh = Math.floor(m / 60) % 24; return `${hh % 12 || 12}:${String(m % 60).padStart(2, "0")} ${hh < 12 ? "AM" : "PM"}`; };
const q = (a, p) => { const s = a.map(v => v == null ? Infinity : v).sort((x, y) => x - y); const k = (s.length - 1) * p, i = Math.floor(k); return i + 1 < s.length && isFinite(s[i + 1]) ? s[i] + (k - i) * (s[i + 1] - s[i]) : s[i]; };
const CAP = 30, capped = v => v == null || v > CAP ? `over ${CAP}` : fmt(v);   // minutes in a locked-up run are not a forecast
const ROADS = { existing: "Today's roads", ramps: "With new IL-53 ramps" };
let S, G, M = {}, st = { scenario: null, roads: "existing", phase: "arrival", layer: "new", slot: 0, from: null, to: null };

const rowsOf = (sc = st.scenario, r = st.roads) => S.rows.filter(x => x.scenario === sc && x.roads === r);
const spread = (rows, k, f) => { const v = rows.map(r => r[k]); return rows.length > 2 ? `${f(q(v, .1))} to ${f(q(v, .9))} in most runs` : `${rows.length} run${rows.length > 1 ? "s" : ""}`; };

/* stadium-traffic.html carries its data inside; the served page fetches it */
const raw = async f => { const e = window.EMBED?.[f]; if (e == null) return new Uint8Array(await (await fetch(f + "?" + Date.now())).arrayBuffer()); const b = atob(e), u = new Uint8Array(b.length); for (let i = 0; i < b.length; i++) u[i] = b.charCodeAt(i); return new Uint8Array(await new Response(new Blob([u]).stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer()); };
const json = async f => JSON.parse(new TextDecoder().decode(await raw(f)));

async function getMap(key) {
  if (M[key]) return M[key];
  const m = S.maps[key]; if (!m) return null;
  const b = await raw(m.file), n = b.length / (3 + 2 * m.slots);
  return M[key] = { ...m, n, base: b.subarray(0, n), game: b.subarray(n, 2 * n), new: b.subarray(2 * n, 3 * n), sbase: b.subarray(3 * n, (3 + m.slots) * n), sgame: b.subarray((3 + m.slots) * n) };
}

/* ---- palette: one hue, from the platform's error token ---- */
function css(expr) { const p = $("stamp"), o = p.style.color; p.style.color = expr; const c = getComputedStyle(p).color; p.style.color = o; return c; }
let pal;
function palette() {
  const mix = p => css(`color-mix(in srgb, var(--theme-error) ${p}%, var(--theme-border-strong))`);
  pal = { road: css("var(--theme-border)"), big: css("var(--theme-border-strong)"), steps: [mix(35), mix(65), css("var(--theme-error)"), css("color-mix(in srgb, var(--theme-error) 55%, var(--theme-app))")], ink: css("var(--theme-app)"), bg: css("var(--theme-panel-bg)"), accent: css("var(--theme-info)"),
    slow: [css("color-mix(in srgb, var(--theme-error) 62%, var(--theme-panel-bg))"), css("var(--theme-error)"), css("var(--theme-error-text)")], muted: css("var(--theme-muted-text-color)"), field: css("var(--theme-muted-panel-bg)") };
}

/* ---- map ---- */
const cv = $("map"), cx = cv.getContext("2d");
let view = { x: 0, y: 0, k: 1 }, E = [], grid = new Map(), nodeXY, adj;
const K = Math.cos(42.09 * Math.PI / 180);
const proj = (la, lo) => [lo * K, -la];           // in 1e-5 degrees from 42, -88
const toXY = ([la, lo]) => proj((la - 42) * 1e5, (lo + 88) * 1e5);
function buildGeo() {
  const e = G.edges, n = e.name.length;
  nodeXY = new Array(G.nodes);
  adj = Array.from({ length: G.nodes }, () => []);
  for (let i = 0; i < n; i++) {
    const s = e.shape[i], p = new Float32Array(s.length); let a = 0, b = 0, x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
    for (let j = 0; j < s.length; j += 2) { a += s[j]; b += s[j + 1]; const [x, y] = proj(a, b); p[j] = x; p[j + 1] = y; x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
    const c = G.classes[e.cls[i]];
    E.push({ i, p, box: [x0, y0, x1, y1], c, w: c === "motorway" ? 3 : c === "trunk" || c === "primary" ? 2.2 : c === "secondary" ? 1.8 : c.includes("link") || c === "tertiary" || c.startsWith("site") ? 1.3 : .7 });
    nodeXY[e.a[i]] = [p[0], p[1]]; nodeXY[e.b[i]] = [p[p.length - 2], p[p.length - 1]];
    adj[e.a[i]].push(i);
    for (let gx = Math.floor(x0 / 400); gx <= x1 / 400; gx++) for (let gy = Math.floor(y0 / 400); gy <= y1 / 400; gy++) { const k = gx + "," + gy; (grid.get(k) || grid.set(k, []).get(k)).push(i); }
  }
}
const ratio = b => 2 ** (b / 32);
function grade(m, i) {                             // 0 = nothing to show, 1..4 = step
  if (!m || i >= m.n) return 0;
  if (st.layer === "new" || st.layer === "base") { const v = m[st.layer][i]; return v < 10 ? 0 : v < 35 ? 1 : v < 65 ? 2 : v < 90 ? 3 : 4; }
  const r = ratio(m[st.layer][st.slot * m.n + i]); return r < 2 ? 0 : r < 3 ? 1 : r < 5 ? 2 : r < 10 ? 3 : 4;
}
let cur = null, routes = [];
function draw() {
  const r = cv.getBoundingClientRect(), d = devicePixelRatio || 1;
  if (cv.width !== Math.round(r.width * d) || cv.height !== Math.round(r.height * d)) { cv.width = Math.round(r.width * d); cv.height = Math.round(r.height * d); }
  cx.setTransform(1, 0, 0, 1, 0, 0); cx.clearRect(0, 0, cv.width, cv.height);
  cx.setTransform(view.k * d, 0, 0, view.k * d, (r.width / 2 - view.x * view.k) * d, (r.height / 2 - view.y * view.k) * d);
  cx.lineCap = cx.lineJoin = "round";
  const x0 = view.x - r.width / 2 / view.k, x1 = view.x + r.width / 2 / view.k, y0 = view.y - r.height / 2 / view.k, y1 = view.y + r.height / 2 / view.k;
  const layers = [[], [], [], [], []], lim = st.roads === "ramps" ? E.length : G.existing;
  for (const e of E) if (e.i < lim && e.box[2] > x0 && e.box[0] < x1 && e.box[3] > y0 && e.box[1] < y1) layers[grade(cur, e.i)].push(e);
  const scale = Math.max(.8, Math.min(2.4, view.k / .035)) / view.k;
  const path = p => { cx.moveTo(p[0], p[1]); for (let j = 2; j < p.length; j += 2) cx.lineTo(p[j], p[j + 1]); };
  layers.forEach((L, g) => { for (const w of [.7, 1.3, 1.8, 2.2, 3]) { const s = L.filter(e => e.w === w); if (!s.length) continue; cx.beginPath(); s.forEach(e => path(e.p)); cx.strokeStyle = g ? pal.steps[g - 1] : w > 1 ? pal.big : pal.road; cx.lineWidth = (g ? w + 1.2 : w) * scale * (g ? 1 : .8); cx.stroke(); } });
  for (const t of routes) { cx.beginPath(); t.path.forEach(i => path(E[i].p)); cx.setLineDash(t.dash ? [6 / view.k, 6 / view.k] : []); cx.strokeStyle = pal.bg; cx.lineWidth = 7 / view.k; cx.stroke(); cx.strokeStyle = t.dash ? pal.ink : pal.accent; cx.lineWidth = 3.5 / view.k; cx.stroke(); cx.setLineDash([]); }
  const dot = ([x, y], s, t, below) => { cx.beginPath(); cx.arc(x, y, s / view.k, 0, 7); cx.fillStyle = pal.ink; cx.fill(); cx.lineWidth = 2 / view.k; cx.strokeStyle = pal.bg; cx.stroke(); if (t) { cx.font = `600 ${12 / view.k}px "Geist Sans", sans-serif`; cx.lineWidth = 4 / view.k; cx.textAlign = "center"; const yy = y + (below ? 18 : -10) / view.k; cx.strokeText(t, x, yy); cx.fillText(t, x, yy); } };
  for (const g of G.gates) if (!g.new || st.roads === "ramps") dot(toXY(g.at), 3.5);
  dot(toXY(G.center), 6, "Stadium site", true);
  if (st.from != null) dot(nodeXY[st.from], 6, "Start"); if (st.to != null) dot(nodeXY[st.to], 6, "End");
}
function home() { const r = cv.getBoundingClientRect(); const [x, y] = toXY([42.075, -88.0]); view = { x, y, k: Math.min(r.width / 19000, r.height / 15500) }; draw(); }
const world = ev => { const r = cv.getBoundingClientRect(); return [(ev.clientX - r.left - r.width / 2) / view.k + view.x, (ev.clientY - r.top - r.height / 2) / view.k + view.y]; };
function zoom(f, at = [view.x, view.y]) { const k = Math.max(.012, Math.min(1.2, view.k * f)), g = view.k / k; view = { x: at[0] + (view.x - at[0]) * g, y: at[1] + (view.y - at[1]) * g, k }; draw(); }
function nearestEdge([x, y], max) {
  let best = null, bd = max; const gx = Math.floor(x / 400), gy = Math.floor(y / 400), lim = st.roads === "ramps" ? E.length : G.existing, R = Math.ceil(max / 400);
  for (let a = -R; a <= R; a++) for (let b = -R; b <= R; b++) for (const i of grid.get((gx + a) + "," + (gy + b)) || []) { if (i >= lim) continue; const p = E[i].p; for (let j = 0; j + 3 < p.length; j += 2) { const ux = p[j + 2] - p[j], uy = p[j + 3] - p[j + 1], L = ux * ux + uy * uy || 1, t = Math.max(0, Math.min(1, ((x - p[j]) * ux + (y - p[j + 1]) * uy) / L)), dd = Math.hypot(x - p[j] - t * ux, y - p[j + 1] - t * uy); if (dd < bd) { bd = dd; best = i; } } }
  return best;
}
let drag = null;
cv.addEventListener("pointerdown", ev => { drag = { x: ev.clientX, y: ev.clientY, vx: view.x, vy: view.y, moved: false }; cv.setPointerCapture(ev.pointerId); });
cv.addEventListener("pointermove", ev => {
  if (drag) { const dx = ev.clientX - drag.x, dy = ev.clientY - drag.y; if (Math.hypot(dx, dy) > 4) drag.moved = true; if (drag.moved) { view.x = drag.vx - dx / view.k; view.y = drag.vy - dy / view.k; draw(); } $("tip").hidden = true; return; }
  const i = nearestEdge(world(ev), 9 / view.k), t = $("tip"); if (i == null || !cur) { t.hidden = true; return; }
  const e = G.edges, b = ratio(cur.sbase[st.slot * cur.n + i]), g = ratio(cur.sgame[st.slot * cur.n + i]);
  t.replaceChildren(el("div", { style: "font-weight:600" }, G.names[e.name[i]] || "Ramp or side road"), el("div", {}, `${e.lanes[i]} lane${e.lanes[i] > 1 ? "s" : ""}, ${e.mph[i]} mph limit`), el("div", {}, `${clock(cur.start + st.slot * cur.step)}: ${fmt(e.mph[i] / b)} mph on an ordinary day, ${fmt(e.mph[i] / g)} with a game`), el("div", {}, `Fails because of the game in ${cur.new[i]}% of runs`));
  t.hidden = false; const r = cv.getBoundingClientRect(), w = t.offsetWidth; t.style.left = Math.min(ev.clientX - r.left + 12, r.width - w - 4) + "px"; t.style.top = (ev.clientY - r.top + 14) + "px";
});
cv.addEventListener("pointerleave", () => { $("tip").hidden = true; });
cv.addEventListener("pointerup", ev => {
  const was = drag; drag = null; if (!was || was.moved) return;
  const i = nearestEdge(world(ev), 1500); if (i == null) return; const node = G.edges.b[i];
  if (st.from == null || st.to != null) { st.from = node; st.to = null; } else st.to = node;
  $("trip").value = "map"; trip();
});
cv.addEventListener("wheel", ev => { ev.preventDefault(); zoom(Math.exp(-ev.deltaY * .0016), world(ev)); }, { passive: false });
$("zin").onclick = () => zoom(1.5); $("zout").onclick = () => zoom(1 / 1.5); $("zhome").onclick = () => { const [x, y] = toXY(G.center); view = { x, y, k: .12 }; draw(); };

/* ---- the day without and with the game: two maps played through both windows ---- */
const duo = { frames: [], k: 0, timer: null, on: !matchMedia("(prefers-reduced-motion: reduce)").matches };
const SLOW = ["over 70%", "50 to 70%", "30 to 50%", "under 30%"], PLACES = [["I-90", 42.0265, -87.957], ["IL-53", 42.134, -88.047], ["I-294", 42.088, -87.862], ["O'Hare", 41.982, -87.925]];
const level = b => b > 55.58 ? 3 : b > 32 ? 2 : b > 16.47 ? 1 : 0;   // travel time over an empty road's: 1/0.3, 1/0.5, 1/0.7
async function loadDuo() {
  const ms = await Promise.all(["arrival", "departure"].map(p => getMap(`${st.scenario}.${st.roads}.${p}`)));
  duo.frames = ms.flatMap(m => m ? Array.from({ length: m.slots }, (_, s) => ({ m, s, t: m.start + s * m.step })) : []);
  duo.k = Math.min(duo.k, Math.max(0, duo.frames.length - 1)); $("duoslot").max = Math.max(0, duo.frames.length - 1);
  $("duonote").textContent = duo.frames.length ? `Typical conditions: each road at the middle of ${duo.frames[0].m.runs} run${duo.frames[0].m.runs > 1 ? "s" : ""}, half hour by half hour` : "";
  $("duolegend").replaceChildren(el("span", { className: "muted" }, "Speed, share of an empty road's:"), ...SLOW.map((x, i) => { const s = el("span", {}, el("i"), x); s.firstChild.style.setProperty("--c", i ? pal.slow[i - 1] : pal.big); return s; }));
  drawDuo();
}
function paint(c, f, key) {
  const r = c.getBoundingClientRect(), d = devicePixelRatio || 1, g = c.getContext("2d"); if (!r.width) return 0;
  if (c.width !== Math.round(r.width * d)) { c.width = Math.round(r.width * d); c.height = Math.round(r.height * d); }
  const k = r.width / 20300, [x0, y0] = toXY([42.0685, -87.99]), data = f.m[key], off = f.s * f.m.n, lim = st.roads === "ramps" ? E.length : G.existing, e = G.edges;
  g.setTransform(1, 0, 0, 1, 0, 0); g.clearRect(0, 0, c.width, c.height); g.setTransform(k * d, 0, 0, k * d, (r.width / 2 - x0 * k) * d, (r.height / 2 - y0 * k) * d); g.lineCap = g.lineJoin = "round";
  const layers = [[], [], [], []]; let slowed = 0;
  for (const s of E) { if (s.i >= lim || s.w < 1 || s.i >= f.m.n) continue; const v = s.c.startsWith("site") ? 0 : level(data[off + s.i]); layers[v].push(s); if (v > 1) slowed += e.len[s.i] * e.lanes[s.i]; }
  layers.forEach((L, v) => { for (const w of [1.3, 1.8, 2.2, 3]) { const p = L.filter(s => s.w === w); if (!p.length) continue; g.beginPath(); for (const s of p) { g.moveTo(s.p[0], s.p[1]); for (let i = 2; i < s.p.length; i += 2) g.lineTo(s.p[i], s.p[i + 1]); } g.strokeStyle = v ? pal.slow[v - 1] : w > 2.5 ? pal.big : pal.road; g.lineWidth = (v ? w + .5 : w * .8) * .9 / k; g.stroke(); } });
  const text = (t, [x, y], col, bold) => { g.font = `${bold ? 600 : 500} ${11.5 / k}px "Geist Sans", sans-serif`; g.textAlign = "center"; g.lineWidth = 3.5 / k; g.strokeStyle = pal.field; g.strokeText(t, x, y); g.fillStyle = col; g.fillText(t, x, y); };
  for (const [t, la, lo] of PLACES) text(t, toXY([la, lo]), pal.muted);
  const [sx, sy] = toXY(G.center); g.beginPath(); g.arc(sx, sy, 7 / k, 0, 7); g.lineWidth = 2 / k; g.strokeStyle = pal.accent; g.stroke(); text("Stadium", [sx, sy + 21 / k], pal.ink, true);
  return slowed / 1609.34;
}
function drawDuo() {
  const f = duo.frames[duo.k]; if (!f) return;
  const sc = S.scenarios[st.scenario], end = sc.kickoff + S.simulation.game_h, a = paint($("duobase"), f, "sbase"), b = paint($("duogame"), f, "sgame");
  $("duobasev").textContent = `${fmt(a)} lane-miles below half speed`; $("duogamev").textContent = `${fmt(b)} lane-miles below half speed`;
  $("duoslot").value = duo.k; $("duotime").textContent = `${clock(f.t)}, ${f.t < sc.kickoff ? "before the game" : f.t < end ? "during the game" : "after the game"}`;
}
function playDuo(on) {
  duo.on = on; clearInterval(duo.timer); $("duoplay").textContent = on ? "Pause" : "Play"; $("duoplay").setAttribute("aria-pressed", on);
  if (on) duo.timer = setInterval(() => { if (document.hidden || !duo.frames.length) return; duo.k = (duo.k + 1) % duo.frames.length; drawDuo(); }, 900);
}

/* ---- every game day's own pictures, where the page is served beside them ---- */
function days() {
  const r = rowsOf().filter(x => x.pictures), box = $("daysbox"); box.hidden = !!window.EMBED || (!r.length && !S.explorer); if (box.hidden) return;
  $("explorer").hidden = !S.explorer; if (S.explorer) $("explorer").href = S.explorer;
  $("daysnote").textContent = r.length ? `Each picture is one run at its slowest quarter hour before the game, the day without a game at the left; click it to play that day. ${S.explorer ? "Design Explorer sorts and filters them by any assumption or result." : ""}` : "Design Explorer has every game day with its pictures.";
  $("days").replaceChildren(...r.slice().sort((a, b) => a.cars - b.cars).map(x => el("a", { href: `${x.pictures}/traffic.gif`, target: "_blank", rel: "noopener" }, el("img", { src: `${x.pictures}/before.png`, loading: "lazy", alt: `Map of case ${x.case}` }), el("span", {}, el("b", {}, `${fmt(x.cars)} cars`), ` · case ${x.case} · ${x.locks_up ? `locks up at ${clock(x.locks_up_at)}` : `holds at ${fmt(x.speed_share_of_ordinary * 100)}% of ordinary speed`}`))));
}

/* ---- trips: fastest path, road times change every half hour ---- */
function fastest(a, b, speeds, slot0) {
  const e = G.edges, lim = st.roads === "ramps" ? E.length : G.existing, dist = new Float64Array(G.nodes).fill(Infinity), via = new Int32Array(G.nodes).fill(-1), heap = [[0, a]]; dist[a] = 0;
  const push = x => { let i = heap.push(x) - 1; while (i) { const p = (i - 1) >> 1; if (heap[p][0] <= heap[i][0]) break; [heap[p], heap[i]] = [heap[i], heap[p]]; i = p; } };
  const pop = () => { const t = heap[0], l = heap.pop(); if (heap.length) { heap[0] = l; let i = 0; for (;;) { let c = 2 * i + 1; if (c >= heap.length) break; if (c + 1 < heap.length && heap[c + 1][0] < heap[c][0]) c++; if (heap[i][0] <= heap[c][0]) break; [heap[c], heap[i]] = [heap[i], heap[c]]; i = c; } } return t; };
  while (heap.length) {
    const [d, u] = pop(); if (u === b) break; if (d > dist[u]) continue;
    const s = Math.min(cur.slots - 1, slot0 + Math.floor(d / 3600 / cur.step));
    for (const i of adj[u]) { if (i >= lim || G.classes[e.cls[i]].startsWith("site")) continue; const t = d + e.len[i] / (e.mph[i] / 2.237) * ratio(speeds[s * cur.n + i]); if (t < dist[e.b[i]]) { dist[e.b[i]] = t; via[e.b[i]] = i; push([t, e.b[i]]); } }
  }
  const path = []; for (let v = b; via[v] >= 0; v = e.a[via[v]]) path.push(via[v]);
  return { min: dist[b] / 60, path: path.reverse() };
}
function trip() {
  const out = $("tripout"), ch = $("tripchart"); routes = []; ch.replaceChildren();
  if (st.from == null || st.to == null) { out.replaceChildren(el("p", { className: "small" }, st.from == null ? "" : "Now click where the trip ends.")); draw(); return; }
  const a = fastest(st.from, st.to, cur.sbase, st.slot), b = fastest(st.from, st.to, cur.sgame, st.slot);
  if (!isFinite(a.min) || !isFinite(b.min)) { out.replaceChildren(el("p", { className: "small" }, "No route between these two points on this map.")); draw(); return; }
  routes = [{ path: a.path, dash: true }, { path: b.path }];
  const box = (k, v, more) => el("div", {}, el("div", { className: "small muted" }, k), el("div", { className: "v" }, `${more ? "over " : ""}${fmt(v)} min`));
  out.replaceChildren(el("p", { className: "small" }, `Leaving at ${clock(cur.start + st.slot * cur.step)}`), el("div", { className: "trip" }, box("Ordinary day (dashed)", a.min), box("Game day (solid)", b.min - a.min > CAP ? a.min + CAP : b.min, b.min - a.min > CAP)), el("p", { className: "small muted" }, "Typical conditions: the middle of all runs. A bad evening is worse; the table below shows the spread."));
  const all = []; for (let s = 0; s < cur.slots; s++) all.push([cur.start + s * cur.step, fastest(st.from, st.to, cur.sbase, s).min, fastest(st.from, st.to, cur.sgame, s).min]); for (const d of all) d[2] = Math.min(d[2], d[1] + CAP);
  lines(ch, all, `Minutes, by departure time (game day capped at ${CAP} extra)`, ["Ordinary day", "Game day"]); draw();
}

/* ---- small charts ---- */
const NS = "http://www.w3.org/2000/svg", sv = (t, a, ...k) => { const e = document.createElementNS(NS, t); for (const x in a) e.setAttribute(x, a[x]); e.append(...k); return e; };
const nice = m => { const p = 10 ** Math.floor(Math.log10(m || 1)); return [.2, .25, .5, 1, 2, 2.5, 5].map(x => x * p).find(x => m / x <= 5) || 10 * p; };
function frame(W, H, L, B, ymax, xs, xlab) {
  const s = sv("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" }), st_ = nice(ymax), y = v => H - B - v / ymax * (H - B - 14);
  for (let v = 0; v <= ymax; v += st_) s.append(sv("line", { x1: L, x2: W - 4, y1: y(v), y2: y(v), stroke: "var(--theme-border)" }), sv("text", { x: L - 6, y: y(v) + 4, "text-anchor": "end" }, fmt(v)));
  xs.forEach(([x, t]) => s.append(sv("text", { x, y: H - 4, "text-anchor": "middle" }, t)));
  return { s, y };
}
function lines(box, data, title, names) {
  const W = 360, H = 180, L = 34, B = 20, ymax = Math.max(...data.flatMap(d => [d[1], d[2]])) * 1.12, x = i => L + i / (data.length - 1) * (W - L - 12), step = Math.ceil(data.length / 4);
  const { s, y } = frame(W, H, L, B, ymax, data.map((d, i) => [x(i), clock(d[0])]).filter((_, i) => i % step === 0 && i < data.length - 1));
  [[1, "var(--theme-muted-text-color)", "5 4"], [2, "var(--theme-info)", ""]].forEach(([k, c, dash]) => s.append(sv("path", { d: "M" + data.map((d, i) => `${x(i)},${y(d[k])}`).join("L"), fill: "none", stroke: c, "stroke-width": 2, "stroke-dasharray": dash })));
  const v = sv("line", { y1: 8, y2: H - B, stroke: "var(--theme-border-strong)", visibility: "hidden" }), tip = el("div", { className: "tip", hidden: true }); s.append(v);
  s.addEventListener("pointermove", ev => { const r = s.getBoundingClientRect(), i = Math.max(0, Math.min(data.length - 1, Math.round(((ev.clientX - r.left) / r.width * W - L) / (W - L - 12) * (data.length - 1)))), d = data[i]; v.setAttribute("x1", x(i)); v.setAttribute("x2", x(i)); v.setAttribute("visibility", "visible"); tip.textContent = `${clock(d[0])}: ${fmt(d[1])} min ordinary, ${fmt(d[2])} min game`; tip.hidden = false; tip.style.left = Math.min(r.width - 170, x(i) / W * r.width + 8) + "px"; tip.style.top = "28px"; });
  s.addEventListener("pointerleave", () => { v.setAttribute("visibility", "hidden"); tip.hidden = true; });
  box.replaceChildren(el("p", { className: "small", style: "font-weight:500" }, title), s, tip);
}
function inflow() {
  const s0 = S.series[`${st.scenario}.${st.roads}`], box = $("inflow"); if (!s0) return box.replaceChildren();
  const roll = a => a.map((_, i) => i < 3 ? null : a[i] + a[i - 1] + a[i - 2] + a[i - 3]), [lo, md, hi] = s0.in_per_quarter.map(roll), W = 560, H = 230, L = 44, B = 20, n = md.length, kick = S.scenarios[st.scenario].kickoff;
  const cap = (S.gate_lanes + (st.roads === "ramps" ? S.ramp_lanes : 0)) * q(rowsOf().map(r => r.gate_rate), .5), ymax = Math.max(cap, ...hi.slice(3)) * 1.1, x = i => L + (i - 3) / (n - 4) * (W - L - 8), at = i => s0.start + (i + 1) / 4;
  const ticks = []; for (let i = 3; i < n; i++) if (Math.abs(at(i) - Math.round(at(i))) < .01) ticks.push([x(i), clock(at(i)).replace(":00", "")]);
  const { s, y } = frame(W, H, L, B, ymax, ticks), idx = [...Array(n).keys()].slice(3);
  s.append(sv("path", { d: "M" + idx.map(i => `${x(i)},${y(hi[i])}`).join("L") + "L" + idx.slice().reverse().map(i => `${x(i)},${y(lo[i])}`).join("L") + "Z", fill: "var(--theme-info)", opacity: .18 }), sv("path", { d: "M" + idx.map(i => `${x(i)},${y(md[i])}`).join("L"), fill: "none", stroke: "var(--theme-info)", "stroke-width": 2 }));
  s.append(sv("line", { x1: L, x2: W - 8, y1: y(cap), y2: y(cap), stroke: "var(--theme-app)", "stroke-dasharray": "5 4" }), sv("text", { x: L + 4, y: y(cap) - 5 }, `All gate lanes full: ${fmt(cap)} an hour`));
  const kx = L + ((kick - s0.start) * 4 - 1 - 3) / (n - 4) * (W - L - 8); s.append(sv("line", { x1: kx, x2: kx, y1: 14, y2: H - B, stroke: "var(--theme-border-strong)" }), sv("text", { x: kx - 4, y: 12, "text-anchor": "end" }, "Kickoff"));
  box.replaceChildren(s); $("innote").textContent = "Cars parked in the past hour: the middle run, and the band most runs fall in.";
}
function strip(vals, max) {
  const W = 170, H = 22, s = sv("svg", { viewBox: `0 0 ${W} ${H}`, style: "width:170px", role: "img", "aria-label": `${vals.length} runs from ${fmt(Math.min(...vals))} to ${fmt(Math.max(...vals))} minutes` }), x = v => 4 + Math.max(0, v) / max * (W - 8);
  s.append(sv("line", { x1: 4, x2: W - 4, y1: 11, y2: 11, stroke: "var(--theme-border)" })); vals.forEach(v => s.append(sv("circle", { cx: x(v), cy: 11, r: 3.5, fill: "var(--theme-info)", opacity: .35 }))); s.append(sv("line", { x1: x(q(vals, .5)), x2: x(q(vals, .5)), y1: 2, y2: 20, stroke: "var(--theme-app)", "stroke-width": 2 })); return s;
}
const table = (id, head, rows) => $(id).replaceChildren(el("thead", {}, el("tr", {}, ...head.map(h => el("th", { className: h[1] ? "n" : "" }, h[0])))), el("tbody", {}, ...rows.map(r => el("tr", {}, ...r.map((c, i) => el("td", { className: head[i][1] ? "n" : "" }, c ?? "–"))))));

/* ---- text and tables ---- */
function tiles() {
  const r = rowsOf(), sc = S.scenarios[st.scenario], T = [], add = (k, v, s) => T.push(el("div", { className: "tile" }, el("div", { className: "k" }, k), el("div", { className: "v" }, v), el("div", { className: "r" }, s)));
  const pct = v => `${fmt(v * 100)}%`, hrs = v => isFinite(v) && v != null ? `${fmt(v, 1)} h` : "over 3 h", m = k => q(r.map(x => x[k]), .5);
  if (st.phase === "arrival") {
    const lim = S.limits[`${st.scenario}.${st.roads}`], L = lim.locked;
    add("Cars a game can bring before the area locks up", lim.at ? `${fmt(lim.at)}` : L ? `under ${fmt(lim.locked_min)}` : `over ${fmt(lim.held_max)}`, lim.at ? `splits ${lim.runs - lim.wrong} of ${lim.runs} runs correctly` : `${lim.runs} run${lim.runs > 1 ? "s" : ""}`);
    add("Cars the game brings", fmt(m("cars")), spread(r, "cars", fmt));
    add("Runs where the area locks up", `${L} of ${r.length}`, L ? `first around ${clock(Math.min(...r.filter(x => x.locks_up).map(x => x.locks_up_at)))}` : "none");
    add("Most cars parked in one hour, any run", fmt(Math.max(...r.map(x => x.peak_hour_into_lots))), `middle run ${fmt(m("peak_hour_into_lots"))}`);
    $("lead").textContent = `${sc.label}: ` + (lim.at ? `the roads can take a game of about ${fmt(lim.at)} cars on top of everyday traffic. Above that, traffic across the whole area falls below half its ordinary speed. Depending on the assumptions, the game brings ${fmt(Math.min(...r.map(x => x.cars)))} to ${fmt(Math.max(...r.map(x => x.cars)))} cars, and traffic locks up in ${L} of ${r.length} runs.` : L ? `traffic across the area locked up in every run tried, the smallest bringing ${fmt(lim.locked_min)} cars.` : `traffic across the area kept moving in every run tried, up to ${fmt(lim.held_max)} cars a game.`);
  } else {
    add("Time until 90% of cars have left the lots", hrs(m("lots_empty_90_hours_after_game")), spread(r, "lots_empty_90_hours_after_game", hrs));
    add("Arlington Heights to O'Hare, worst added time", `${capped(m("extra_min_after_ah_ohare"))} min`, spread(r, "extra_min_after_ah_ohare", v => `${capped(v)} min`));
    add("Delay added to everyone else", `${fmt(m("others_extra_hours_after"))} h`, `vehicle-hours; ${spread(r, "others_extra_hours_after", fmt)}`);
    add("Stretches of main road that start failing", fmt(m("roads_failing_after_game")), spread(r, "roads_failing_after_game", fmt));
    $("lead").textContent = `${sc.label}: after the game about ${fmt(m("cars"))} cars leave the lots. In the typical run it takes ${hrs(m("lots_empty_90_hours_after_game"))} until 90% of them are out of the gates.`;
  }
  if (S.roads.length > 1 && st.roads === "ramps") $("lead").textContent += " This is with four lanes of new direct ramps between IL-53 and the lots, an illustration and not anyone's proposal.";
  $("tiles").replaceChildren(...T);
}
function probes() {
  const r = rowsOf(), k = st.phase === "arrival" ? "extra_min_" : "extra_min_after_";
  $("probenote").textContent = `Added minutes in the worst quarter hour to leave, one dot per run, from 0 to ${CAP}. Runs at the right edge added ${CAP} minutes or more, mostly because traffic locked up. The line marks the middle run.`;
  table("probes", [["Trip"], ["Middle run", 1], ["Most runs", 1], ["Every run"]], S.probes.map(p => { const v = r.map(x => x[k + p.id]); return [p.label, `${capped(q(v, .5))} min`, `${capped(q(v, .1))} to ${capped(q(v, .9))}`, strip(v.map(x => Math.min(x, CAP)), CAP)]; }));
}
function threshold() {
  const box = $("threshold"), nets = S.roads, all = S.rows.filter(r => r.scenario === st.scenario), W = 1180, H = 300, L = 44, B = 34, x0 = 0, x1 = Math.max(...all.map(r => r.cars)) * 1.04, x = v => L + (v - x0) / (x1 - x0) * (W - L - 10), ymax = 1.05;
  const s = sv("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Cars per game against area speed; the table of every run holds the same values" }), y = v => H - B - v / ymax * (H - B - 10), st_ = nice(x1);
  for (const v of [0, .25, .5, .75, 1]) s.append(sv("line", { x1: L, x2: W - 4, y1: y(v), y2: y(v), stroke: v === .5 ? "var(--theme-app)" : "var(--theme-border)", "stroke-dasharray": v === .5 ? "5 4" : "" }), sv("text", { x: L - 6, y: y(v) + 4, "text-anchor": "end" }, v * 100 + "%"));
  s.append(sv("text", { x: W - 6, y: y(.5) - 6, "text-anchor": "end" }, "Below this line for half an hour: locked up")); for (let v = st_; v < x1; v += st_) s.append(sv("text", { x: x(v), y: H - 16, "text-anchor": "middle" }, fmt(v))); s.append(sv("text", { x: (L + W) / 2, y: H - 1, "text-anchor": "middle" }, "Cars the game brings"));
  for (const n of nets) { const t = S.limits[`${st.scenario}.${n}`]?.at; if (t) s.append(sv("line", { x1: x(t), x2: x(t), y1: 10, y2: H - B, stroke: n === "ramps" ? "var(--c-ramps)" : "var(--c-today)", "stroke-width": 1.5 }), sv("text", { x: x(t) + 5, y: n === "ramps" ? 34 : 20 }, `Limit ${n === "ramps" ? "with new ramps" : "of today's roads"}: ${fmt(t)}`)); }
  const tip = el("div", { className: "tip", hidden: true }), col = { existing: "var(--c-today)", ramps: "var(--c-ramps)" };
  for (const r of all) { const X = x(r.cars), Y = y(Math.min(r.speed_share_of_ordinary, 1.03)), m = r.roads === "ramps" ? sv("path", { d: `M${X},${Y - 6}L${X + 6},${Y + 5}L${X - 6},${Y + 5}Z`, fill: col.ramps, stroke: "var(--theme-panel-bg)", "stroke-width": 1.5 }) : sv("circle", { cx: X, cy: Y, r: 5, fill: col.existing, stroke: "var(--theme-panel-bg)", "stroke-width": 1.5 }); m.addEventListener("pointerenter", () => { tip.textContent = `${ROADS[r.roads]}, case ${r.case}: ${fmt(r.cars)} cars, ${fmt(r.busiest_hour_cars)} in the busiest hour, ${fmt(r.speed_share_of_ordinary * 100)}% of ordinary speed at worst, ${fmt(r.missed_kickoff_share * 100)}% not parked by kickoff`; tip.hidden = false; const k = s.getBoundingClientRect().width / W; tip.style.left = Math.min(X * k + 10, W * k - 230) + "px"; tip.style.top = Y * k + 10 + "px"; }); m.addEventListener("pointerleave", () => { tip.hidden = true; }); s.append(m); }
  const key = el("div", { className: "legend" }, ...nets.map(n => { const k = sv("svg", { viewBox: "0 0 12 12", style: "width:12px;height:12px" }); k.append(n === "ramps" ? sv("path", { d: "M6,1L11,11L1,11Z", fill: col.ramps }) : sv("circle", { cx: 6, cy: 6, r: 5, fill: col.existing })); return el("span", {}, k, ROADS[n]); }));
  box.replaceChildren(...(nets.length > 1 ? [key] : []), s, tip);
}
function drivers() {
  const d = S.drivers[st.scenario], n = rowsOf(st.scenario, "existing").length;
  if (!d || n < 12) { $("drivenote").textContent = `Needs at least 12 runs of a scenario; this one has ${n}.`; $("drivers").replaceChildren(); return; }
  $("drivenote").textContent = "Rank correlation across the runs on today's roads: +1 means the result always rises with the assumption, 0 means no link.";
  const ks = Object.keys(d.measures), sig = 2 / Math.sqrt(n);
  const cell = v => { if (v == null) return "–"; const s = sv("svg", { viewBox: "0 0 110 16", style: "width:110px;display:inline-block;vertical-align:middle" }), w = Math.abs(v) * 34; s.append(sv("line", { x1: 38, x2: 38, y1: 0, y2: 16, stroke: "var(--theme-border-strong)" }), sv("rect", { x: v < 0 ? 38 - w : 38, y: 4, width: w, height: 8, rx: 2, fill: "var(--theme-info)", opacity: Math.abs(v) < sig ? .3 : 1 }), sv("text", { x: 108, y: 12, "text-anchor": "end" }, (v > 0 ? "+" : "") + v.toFixed(2))); return s; };
  table("drivers", [["Assumption"], ...ks.map(k => [d.measures[k]])], d.rows.slice().sort((a, b) => Math.abs(b[ks[0]] || 0) - Math.abs(a[ks[0]] || 0)).map(r => [S.parameters[r.id].label, ...ks.map(k => cell(r[k]))]));
}
function fixedText() {
  const P = S.parameters, f = (k, v) => k.endsWith("share") ? fmt(v * 100) + "%" : fmt(v, Number.isInteger(v) || v > 100 ? 0 : 2);
  table("sampled", [["Sampled"], ["Range", 1]], Object.entries(P).map(([k, p]) => [p.label, p.range[0] === p.range[1] ? f(k, p.range[0]) : `${f(k, p.range[0])} to ${f(k, p.range[1])}`]));
  table("fixed", [["Fixed"], ["Value"]], [["Where fans come from", "Population within 100 miles, thinning with distance"], ["Parking on the site", `${S.gate_lanes} gate lanes on Euclid, Wilke and Rohlwing`], ["Parking off the site", "Streets 0.4 to 1.2 miles from the stadium, by their length"], ["Ride-hail", "Drops off and picks up on the public road at a gate"], ["Game length", `${S.simulation.game_h} hours`], ["Signals, ordinary day", "Timed for the evening peak"], ["Signals, game day", "Within 2 miles, retimed for fans, as police control would"], ["Where the map cannot carry today's counts", "Capacity is raised until it can"], ["Everyday drivers", "Same trips on both days; some reroute"], ["Transit", "Only through the share arriving by car"], ["Weather, crashes, road works", "None"], ["Other events on the site", "None"], ["Trucks", "Each takes the room of 2 cars, by the share of trucks the state counted on the road"], ["Tollway directions", "The Tollway's own split in its morning and evening peak hours; half each way elsewhere"]]);
  const c = S.calibration, rows = []; const add = (a, b) => rows.push([a, b]);
  for (const [s, v] of Object.entries(S.counts_check)) add(`Simulated ordinary day against counts, ${S.scenarios[s].label.split(",")[0]} at ${clock(v.hour)}`, `${fmt(v.total_ratio * 100)}% of counted cars; R² ${v.r2.toFixed(2)}; ${fmt(v.geh_under_5 * 100)}% of ${v.roads} roads within GEH 5 (85% is the usual target)`);
  for (const [s, v] of Object.entries(S.counts_check)) if (v.ramps) add(`The same on the ${v.ramps.roads} counted freeway ramps`, `${fmt(v.ramps.total_ratio * 100)}% of counted cars; ${fmt(v.ramps.geh_under_5 * 100)}% within GEH 5`);
  for (const [s, v] of Object.entries(S.tollway_check || {})) {
    for (const x of v.speed) add(`Ordinary ${S.scenarios[s].label.split(",")[0].split(" ")[0]} evening, ${x.road} ${x.way}, 4 to 7 PM`, `${fmt(x.model_mph)} mph over ${fmt(x.miles)} miles in the model; the Tollway measured ${x.measured_mph} mph on its section in 2024`);
    if (v.volume.length) add(`Cars in the evening peak hour at ${v.volume.length} points on the tollways, each direction`, `${fmt(v.volume_ratio * 100)}% of the Tollway's 2024 counts in total; within 10% at ${v.volume_within_10} of the ${v.volume.length} points`);
  }
  if (S.dropped) add("Runs left out because their ordinary day jammed on its own", fmt(S.dropped));
  if (c) add("Roads left out of the fit and then predicted", `${fmt(c.held_out.total_ratio * 100)}% of counted cars; R² ${c.held_out.r2.toFixed(2)}; ${fmt(c.held_out.geh_under_5 * 100)}% within GEH 5`);
  for (const b of S.benchmark || []) add(b.case, `${fmt(b.simulated)} cars an hour, manual says ${fmt(b.manual)} (${b.error > 0 ? "+" : ""}${fmt(b.error * 100, 1)}%)`);
  table("checks", [["Check"], ["Result"]], rows);
  $("limits").replaceChildren(...["How many minutes a locked-up evening would cost: past that point real drivers turn back, stay home or are sent elsewhere. Read it as \"this does not work\", not as a forecast.", "Delay at a single intersection, or turn lanes to build: signal plans and turning counts are not public, so signals are approximated.", "Residential streets one by one: few of them are counted, and roads without counts are predicted far less well.", "Whether real fans would arrive earlier, give up, or take the train when traffic is this bad. The model keeps the planned numbers.", "Where cars that park off the site really end up: they are spread over the streets within walking distance, since no inventory of lots exists, and the walk to the stadium is not modeled.", "What the Bears' own study assumes: it has not been published, so nothing here is calibrated to it.", "What any road project would cost."].map(t => el("li", {}, t)));
  const cap = S.capacity; if (cap) {
    const s = Object.values(cap.scenarios)[0];
    $("capnote").textContent = `Each of the streets below was listed as most overloaded in a public report of May 2026. That report divided all arriving cars, not the busiest hour's, by one hour of capacity; gave every street the same 700 cars an hour; and left out everyday traffic. The last column repeats its sum with real lanes, its own busiest-hour share and everyday traffic. Above 1.0 is over capacity.`;
    table("report", [["Street"], ["Lanes each way", 1], ["Capacity in report", 1], ["Capacity by lanes", 1], ["Ratio in report", 1], ["Ratio redone", 1]], cap.report_check.map(r => [r.street, r.lanes_each_way.toFixed(1), fmt(r.report_capacity), fmt(r.capacity), r.report_ratio.toFixed(2), r.total_ratio.toFixed(2)]));
  }
  const keys = Object.keys(S.rows[0]); table("runs", keys.map(k => [k.replaceAll("_", " "), typeof S.rows[0][k] === "number"]), S.rows.map(r => keys.map(k => typeof r[k] === "number" ? String(Math.round(r[k] * 1000) / 1000) : r[k] ?? "–")));
}
function legend() {
  const fail = st.layer === "new" || st.layer === "base", t = fail ? ["10 to 35% of runs", "35 to 65%", "65 to 90%", "Nearly every run"] : ["2 to 3 times the free-flow time", "3 to 5 times", "5 to 10 times", "Over 10 times"];
  const head = { new: "Fails for at least half an hour only when there is a game:", base: "Fails for at least half an hour on an ordinary day:", sgame: "Typical game day:", sbase: "Typical ordinary day:" }[st.layer];
  $("legend").replaceChildren(el("span", { className: "muted" }, head), ...t.map((x, i) => { const s = el("span", {}, el("i"), x); s.firstChild.style.setProperty("--c", pal.steps[i]); return s; }));
}
async function render() {
  for (const id of ["roads", "phase"]) for (const b of $(id).children) b.setAttribute("aria-pressed", b.dataset.v === st[id]);
  cur = await getMap(`${st.scenario}.${st.roads}.${st.phase}`);
  if (!cur) { $("lead").textContent = "No finished run of this combination yet."; $("tiles").replaceChildren(); draw(); return; }
  $("slot").max = cur.slots - 1; st.slot = Math.min(st.slot, cur.slots - 1); $("slot").value = st.slot; $("slotv").textContent = clock(cur.start + st.slot * cur.step);
  tiles(); legend(); threshold(); probes(); inflow(); drivers(); trip(); days(); await loadDuo();
}
async function main() {
  [S, G] = await Promise.all(["study.json", "geo.json"].map(json));
  if (window.EMBED) for (const a of document.querySelectorAll("a[download]")) a.hidden = !(a.getAttribute("href") in window.EMBED) || !!a.addEventListener("click", async ev => { ev.preventDefault(); const u = URL.createObjectURL(new Blob([await raw(a.getAttribute("href"))])); el("a", { href: u, download: a.getAttribute("href") }).click(); });
  $("stamp").textContent = `${S.rows.length}${S.expected > S.units ? ` of ${S.expected}` : ""} runs, ${S.made}`;
  if (S.code) $("stamp").append(" · ", el("a", { href: S.code, target: "_blank", rel: "noopener" }, "the code it ran"));
  st.scenario = Object.keys(S.scenarios)[0]; st.roads = S.roads.includes("existing") ? "existing" : S.roads[0];
  $("scenario").append(...Object.entries(S.scenarios).map(([k, v]) => el("option", { value: k }, v.label))); $("roads").append(...S.roads.map(r => { const b = el("button", { type: "button" }, ROADS[r]); b.dataset.v = r; return b; })); $("roads").hidden = S.roads.length < 2;
  $("trip").append(...S.probes.map(p => el("option", { value: p.id }, p.label)), el("option", { value: "map" }, "Picked on the map"));
  palette(); buildGeo();
  const pick = id => { const p = S.probes.find(x => x.id === id); if (!p) { st.from = st.to = null; } else [st.from, st.to] = [p.from, p.to].map(x => G.edges.b[nearestBig(toXY(x))]); trip(); };
  const nearestBig = ([x, y]) => { let b = 0, bd = 1e9; for (const e of E) { if (e.i >= G.existing || e.w < 1.2 || e.c.includes("link")) continue; const d = Math.hypot((e.box[0] + e.box[2]) / 2 - x, (e.box[1] + e.box[3]) / 2 - y); if (d < bd) { bd = d; b = e.i; } } return b; };
  $("scenario").onchange = e => { st.scenario = e.target.value; render(); }; $("layer").onchange = e => { st.layer = e.target.value; legend(); draw(); };
  for (const id of ["roads", "phase"]) $(id).onclick = e => { if (e.target.dataset.v) { st[id] = e.target.dataset.v; if (id === "phase") st.slot = st.phase === "arrival" ? 5 : 2; render(); } };
  $("slot").oninput = e => { st.slot = +e.target.value; $("slotv").textContent = clock(cur.start + st.slot * cur.step); trip(); }; $("trip").onchange = e => pick(e.target.value);
  const modes = ["", "light", "dark"], label = () => { $("theme").textContent = "Theme: " + (document.documentElement.dataset.theme || "device"); };
  $("theme").onclick = () => { const r = document.documentElement, n = modes[(modes.indexOf(r.dataset.theme || "") + 1) % 3]; if (n) r.dataset.theme = n; else delete r.dataset.theme; try { n ? localStorage.setItem("theme", n) : localStorage.removeItem("theme"); } catch {} label(); palette(); legend(); draw(); loadDuo(); }; label();
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { palette(); legend(); draw(); loadDuo(); }); addEventListener("resize", () => { draw(); drawDuo(); });
  $("duoplay").onclick = () => playDuo(!duo.on); $("duoslot").oninput = e => { duo.k = +e.target.value; playDuo(false); drawDuo(); }; playDuo(duo.on);
  fixedText(); home(); st.slot = 5; await render(); pick(S.probes[0].id);
}
main().catch(e => { $("lead").textContent = "The results could not be read: " + e.message; throw e; });
