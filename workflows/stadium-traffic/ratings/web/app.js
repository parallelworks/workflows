"use strict";
const $ = id => document.getElementById(id);
const el = (t, a = {}, ...kids) => { const e = document.createElement(t); for (const k in a) k in e ? e[k] = a[k] : e.setAttribute(k, a[k]); e.append(...kids.filter(k => k != null)); return e; };
const sv = (t, a = {}, ...kids) => { const e = document.createElementNS("http://www.w3.org/2000/svg", t); for (const k in a) e.setAttribute(k, a[k]); e.append(...kids.filter(k => k != null)); return e; };
const fmt = (n, d = 0) => n == null || !isFinite(n) ? "–" : n.toLocaleString("en-US", { maximumFractionDigits: d, minimumFractionDigits: d });
const GRADES = "ABCDEF";
/* a rating row: index, grade, delay, v/c, v/c low, v/c high, grade low, grade high, entering, from the site, caution, status, worst movement, the even_seed_los column */
const worst = r => r[7] || r[1], rank = r => GRADES.indexOf(worst(r) || "");
const span = r => r[6] && r[7] && r[6] !== r[7] ? `${r[6]} to ${r[7]}` : r[1];
const vc = r => r[4] != null && r[5] != null && fmt(r[4], 2) !== fmt(r[5], 2) ? `${fmt(r[4], 2)} to ${fmt(r[5], 2)}` : fmt(r[5] ?? r[3], 2);
const peakOf = r => Math.max(r[3] ?? 0, r[5] ?? 0);
const badge = (g, text) => el("span", { className: g ? `grade g-${g}` : "grade none" }, text ?? g ?? "not rated");
let S, D = {}, st = { scenario: null, case: null, hour: "worst", pick: null };

/* stadium-ratings.html carries its data inside; the served page fetches it */
const raw = async f => { const e = window.EMBED?.[f]; if (e == null) return new Uint8Array(await (await fetch(f + "?" + Date.now())).arrayBuffer()); const b = atob(e), u = new Uint8Array(b.length); for (let i = 0; i < b.length; i++) u[i] = b.charCodeAt(i); return new Uint8Array(await new Response(new Blob([u]).stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer()); };
const json = async f => JSON.parse(new TextDecoder().decode(await raw(f)));
const unitOf = (s = st.scenario, c = st.case) => S.units.find(u => u.scenario === s && u.case === c);
const scenario = (id = st.scenario) => S.scenarios.find(s => s.id === id);
const hourName = h => S.hours[h]?.label || h;

async function fileOf(s, c) {
  const k = `${s}.${c}`;
  if (D[k] !== undefined) return D[k];
  if (S.files[k]) return D[k] = await json(S.files[k]);
  /* without the tool's tables: the worst hour of each intersection, from the case's own summary */
  const u = unitOf(s, c);
  if (!u?.worst) return D[k] = null;
  const rate = {};
  S.map.intersections.forEach((x, i) => { const w = u.worst[x.name]; if (w) (rate[w.hour] ||= []).push([i, w.los, w.delay_s, w.v_c, null, null, null, null, null, null, null, "rated", null, null]); });
  return D[k] = { rate, moves: {}, ramps: {}, segments: {}, runs: {}, cautions: [], queues: [], intervals: u.intervals || null, summary: true };
}

function rowsOf(file, hour) {
  if (!file) return [];
  if (hour !== "worst") return (file.rate[hour] || []).map(r => ({ r, hour }));
  const best = new Map();
  for (const h in file.rate) for (const r of file.rate[h]) {
    const k = [r[1] ? rank(r) : -1, r[2] ?? 0], b = best.get(r[0]);
    if (!b || k[0] > b.k[0] || (k[0] === b.k[0] && k[1] > b.k[1])) best.set(r[0], { r, hour: h, k });
  }
  return [...best.values()];
}

/* ---- every case ---- */
function drawMatrix() {
  const t = $("matrix"), scs = S.scenarios.filter(s => S.units.some(u => u.scenario === s.id)), cs = S.cases.filter(c => S.units.some(u => u.case === c.id));
  const most = Math.max(1, ...S.units.map(u => u.numbers?.intersections_at_e_or_f || 0));
  t.replaceChildren(el("thead", {}, el("tr", {}, el("th", {}, "Scenario"), ...cs.map(c => el("th", {}, c.label)))),
    el("tbody", {}, ...scs.map(s => el("tr", {}, el("td", {}, s.label), ...cs.map(c => {
      const u = unitOf(s.id, c.id);
      if (!u) return el("td", { className: "muted" }, "not in this run");
      if (!u.done) return el("td", { className: "muted" }, "did not finish");
      const n = u.numbers, b = el("button", { type: "button", title: "Show this case below" },
        el("span", {}, `${n.intersections_at_e_or_f} of ${n.intersections_rated}`), el("span", { className: "muted small" }, `${n.intersections_at_f} at F`),
        el("span", { className: "bar2", style: `width:${4 * n.intersections_at_e_or_f / most}rem` }));
      b.setAttribute("aria-pressed", String(st.scenario === s.id && st.case === c.id));
      b.addEventListener("click", () => { st.scenario = s.id; st.case = c.id; st.hour = "worst"; st.pick = null; filters(); draw(); });
      return el("td", {}, b);
    })))));
  $("matrixnote").textContent = "Intersections at grade E or F in their worst hour, of those rated, and how many of them at F. An hour the tool gives several ratings for counts with its worst. Pick a cell to see that case below.";
}

function filters() {
  const scs = S.scenarios.filter(s => S.units.some(u => u.scenario === s.id && u.done));
  $("scenario").replaceChildren(...scs.map(s => el("option", { value: s.id, selected: s.id === st.scenario }, s.label)));
  $("case").replaceChildren(...S.cases.filter(c => S.units.some(u => u.case === c.id)).map(c => {
    const b = el("button", { type: "button", disabled: !unitOf(st.scenario, c.id)?.done }, c.label);
    b.setAttribute("aria-pressed", String(c.id === st.case));
    b.addEventListener("click", () => { st.case = c.id; st.pick = null; filters(); draw(); });
    return b;
  }));
  const sc = scenario(), hours = S.merged ? sc.hours : [];
  if (st.hour !== "worst" && !hours.includes(st.hour)) st.hour = "worst";
  $("hour").replaceChildren(el("option", { value: "worst", selected: st.hour === "worst" }, "Each intersection's worst hour"),
    ...hours.map(h => el("option", { value: h, selected: h === st.hour }, hourName(h))));
}

/* ---- the map ---- */
const roads = {};
function streets(box, plan) {
  const g = S.map.streets, H = S.map.height, groups = { minor: [], major: [], plan: [] };
  const MAJOR = new Set(["motorway", "trunk", "primary", "secondary", "tertiary", "motorway_link", "trunk_link", "primary_link"]);
  for (let i = 0; i < g.shape.length; i++) {
    const s = g.shape[i]; let x = 0, y = 0, d = "", inside = false;
    for (let j = 0; j < s.length; j += 2) { x += s[j]; y += s[j + 1]; d += (j ? "L" : "M") + x + " " + (H - y); if (x >= box[0] && x <= box[2] && H - y >= box[1] && H - y <= box[3]) inside = true; }
    /* 1: a street of the plan, open only with it; 2: a street the plan removes */
    if (inside && g.proposed[i] !== (plan ? 2 : 1)) groups[g.proposed[i] === 1 ? "plan" : MAJOR.has(g.classes[g.cls[i]]) ? "major" : "minor"].push(d);
  }
  return groups;
}
function drawMap(rows, file) {
  const m = S.map, H = m.height, pts = [...m.intersections, ...m.ramps].map(p => [p.xy[0], H - p.xy[1]]);
  let x0 = Math.min(...pts.map(p => p[0])), x1 = Math.max(...pts.map(p => p[0])), y0 = Math.min(...pts.map(p => p[1])), y1 = Math.max(...pts.map(p => p[1]));
  const pad = Math.max(200, 0.1 * Math.max(x1 - x0, y1 - y0)); x0 -= pad; x1 += pad; y0 -= pad; y1 += pad;
  const svg = $("map"), W = x1 - x0, r = W / 62;
  svg.setAttribute("viewBox", `${x0} ${y0} ${W} ${y1 - y0}`);
  const plan = scenario().network === "proposed", road = roads[plan] ||= streets([x0, y0, x1, y1], plan);
  const line = (cls, w, d, dash) => sv("path", { class: cls, d: d.join(""), "stroke-width": w, "vector-effect": "non-scaling-stroke", ...(dash ? { "stroke-dasharray": dash } : {}) });
  const by = new Map(rows.map(x => [x.r[0], x]));
  const order = m.intersections.map((x, i) => i).sort((a, b) => (by.get(a)?.r[1] ? rank(by.get(a).r) : -1) - (by.get(b)?.r[1] ? rank(by.get(b).r) : -1));
  svg.replaceChildren(line("minor", 0.7, road.minor), line("major", 1.6, road.major), ...(plan ? [line("plan", 1.4, road.plan, "4 3")] : []),
    ...order.map(i => {
      const p = m.intersections[i], x = by.get(i), g = x?.r[1] ? worst(x.r) : null;
      const s = sv("g", { class: `spot ${g ? "g-" + g : "none"}${st.pick === i ? " on" : ""}`, tabindex: 0, role: "button", "aria-label": `${p.name}: ${g ? "grade " + span(x.r) : "not rated"}` },
        sv("circle", { cx: p.xy[0], cy: H - p.xy[1], r: g ? r * (0.8 + 0.07 * GRADES.indexOf(g)) : r * 0.55, "stroke-width": st.pick === i ? 3 : 1.2, "vector-effect": "non-scaling-stroke" }),
        g ? sv("text", { x: p.xy[0], y: H - p.xy[1], "font-size": r * 1.05 }, g) : null);
      const tip = $("tip");
      s.addEventListener("pointermove", e => { const b = $("mapbox").getBoundingClientRect(); tip.hidden = false;
        tip.textContent = `${p.name}: ` + (g ? `grade ${span(x.r)}, ${fmt(x.r[2])} s of delay, v/c ${vc(x.r)}` + (st.hour === "worst" ? `, in ${hourName(x.hour)}` : "") : (x?.r[11] || "not rated"));
        tip.style.left = Math.min(e.clientX - b.left + 12, b.width - 230) + "px"; tip.style.top = e.clientY - b.top + 14 + "px"; });
      s.addEventListener("pointerleave", () => { tip.hidden = true; });
      const pick = () => { st.pick = i; draw(); };
      s.addEventListener("click", pick); s.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } });
      return s;
    }));
  $("mapnote").textContent = st.hour === "worst" ? "Each intersection in its own worst hour" : hourName(st.hour);
  $("legend").replaceChildren(...[["A", "A or B"], ["C", "C"], ["D", "D"], ["E", "E"], ["F", "F: over capacity"]].map(([g, t]) => el("span", { className: `g-${g}` }, el("i"), t)),
    ...(plan ? [el("span", {}, el("i", { className: "line" }), "The plan's new streets")] : []));
}

/* ---- tables ---- */
const th = (...names) => el("thead", {}, el("tr", {}, ...names.map(n => el("th", { className: n.startsWith("#") ? "n" : "" }, n.replace(/^#/, "")))));
const td = (v, n) => el("td", n ? { className: "n" } : {}, v);

function drawTiles(rows, file) {
  const rated = rows.filter(x => x.r[1]), u = unitOf(), ef = rated.filter(x => rank(x.r) >= 4), f = rated.filter(x => rank(x.r) === 5);
  const hi = rated.reduce((a, x) => !a || peakOf(x.r) > peakOf(a.r) ? x : a, null);
  let q = null;
  const hours = st.hour === "worst" ? Object.keys(file.moves) : [st.hour];
  for (const h of hours) for (const i in file.moves[h] || {}) for (const g of file.moves[h][i]) if (g[8] != null && (!q || g[8] > q.v)) q = { v: g[8], name: S.map.intersections[i].name, g };
  const runs = Object.values(file.runs), loose = runs.filter(x => !x[1]).length;
  const tile = (k, v, r) => el("div", { className: "tile" }, el("div", { className: "k" }, k), el("div", { className: "v" }, v), el("div", { className: "r" }, r));
  $("tiles").replaceChildren(
    tile("At grade E or F", `${ef.length} of ${rated.length}`, "rated intersections"),
    tile("At grade F", String(f.length), "demand over capacity, or over 80 s of delay at a signal"),
    tile("Highest volume to capacity", hi ? fmt(peakOf(hi.r), 2) : "–", hi ? S.map.intersections[hi.r[0]].name : ""),
    file.summary ? tile("Longest 95% queue", u?.numbers ? fmt(u.numbers.longest_queue_ft) + " ft" : "–", "any hour")
      : tile("Longest 95% queue", q ? fmt(q.v) + " ft" : "–", q ? `${q.name}, ${q.g[0]} ${q.g[1]}` : ""),
    file.summary ? tile("Hours that did not settle", u?.numbers ? String(u.numbers.hours_not_settled) : "–", "low and high values shown")
      : tile("Hours that did not settle", `${loose} of ${runs.length}`, loose ? "low and high values shown" : "every hour settled"),
    tile("Vehicle trips to the site", u?.vehicle_trips_in ? fmt(u.vehicle_trips_in) : "None", u?.vehicle_trips_in ? "over the whole game day" : "no game in this scenario"));
}

function drawRates(rows, file, base) {
  const sorted = rows.slice().sort((a, b) => (b.r[1] ? rank(b.r) : -1) - (a.r[1] ? rank(a.r) : -1) || (b.r[2] ?? 0) - (a.r[2] ?? 0));
  const baseRow = x => base?.rate[x.hour]?.find(r => r[0] === x.r[0]);
  const sc = scenario(), worstView = st.hour === "worst";
  $("rates").replaceChildren(th("Intersection", "Grade", ...(base ? [`In ${scenario(sc.compare_to).label}`] : []), "#Delay, s", "#Volume to capacity", "#Entering, veh/h", "#From the site, veh/h", ...(worstView ? ["Hour"] : []), "Note"),
    el("tbody", {}, ...sorted.map(x => {
      const r = x.r, b = baseRow(x), note = r[10] != null ? file.cautions[r[10]] : "";
      const tr = el("tr", { className: "pick" + (st.pick === r[0] ? " on" : "") },
        td(S.map.intersections[r[0]].name), td(r[1] ? badge(worst(r), span(r)) : badge(null, r[11] || "not rated")),
        ...(base ? [td(b?.[1] ? badge(worst(b), span(b)) : badge(null, "–"))] : []),
        td(fmt(r[2]), 1), td(r[1] ? vc(r) : "–", 1), td(fmt(r[8]), 1), td(fmt(r[9]), 1), ...(worstView ? [td(hourName(x.hour))] : []),
        el("td", { className: "small muted", title: note || "" }, note ? (note.length > 70 ? note.slice(0, 68) + "…" : note) : ""));
      tr.addEventListener("click", () => { st.pick = r[0]; draw(); });
      return tr;
    })));
  const runs = Object.values(file.runs), loose = runs.filter(x => !x[1]).length;
  $("ratenote").textContent = (file.summary ? "The tool's full tables are not on this page, because a case of the run did not finish: this is each intersection's worst hour, from the case's own summary. "
    : "Grades are the Highway Capacity Manual's level of service. " + (loose ? `For ${loose} of this case's ${runs.length} hours the tool's table gives a low and a high value in place of one: both are shown. ` : ""))
    + "Sorted from the worst. Pick a row for its movements.";
}

function drawOne(rows, file) {
  const x = rows.find(x => x.r[0] === st.pick);
  if (!x) { $("onename").textContent = "One intersection"; $("onenote").textContent = "Pick an intersection on the map or in the table."; $("moves").replaceChildren(); return; }
  const r = x.r, p = S.map.intersections[r[0]], groups = file.moves[x.hour]?.[r[0]] || [];
  $("onename").textContent = p.name;
  $("onenote").textContent = [hourName(x.hour), r[1] ? `grade ${span(r)}, ${fmt(r[2])} s of delay` : (r[11] || "not rated"), p.control.replace(/_/g, " "),
    r[13] && r[13] !== r[1] ? `the table's even_seed_los column reads ${r[13]}` : "", r[10] != null ? file.cautions[r[10]] : ""].filter(Boolean).join(". ") + ".";
  $("moves").replaceChildren(...(groups.length ? [th("Approach", "Movement", "#Lanes", "#Volume, veh/h", "#Capacity", "#v/c", "#Delay, s", "Grade", "#95% queue, ft", "#Storage, ft"),
    el("tbody", {}, ...groups.map(g => el("tr", {}, td(g[0]), td(g[1]), td(fmt(g[2]), 1), td(fmt(g[3]), 1), td(fmt(g[4]), 1), td(fmt(g[5], 2), 1), td(fmt(g[6]), 1), td(g[7] ? badge(g[7]) : "–"), td(fmt(g[8]), 1), td(fmt(g[9]), 1))))] : []));
}

function drawQueues(file) {
  const q = file.intervals, box = $("queuechart");
  box.replaceChildren(); $("queues").replaceChildren();
  if (!q || !q.clock.length) { $("queuenote").textContent = scenario().game ? "This case has no 15-minute intervals on this page." : "No game in this scenario, so nothing is run in 15-minute intervals."; return; }
  const W = 640, Hh = 190, L = 46, B = 26, n = q.clock.length, max = Math.max(1, ...q.waiting), s = sv("svg", { viewBox: `0 0 ${W} ${Hh}`, role: "img", "aria-label": "Vehicles in queue when each 15-minute interval ends" });
  const y = v => Hh - B - v / max * (Hh - B - 12), bw = (W - L - 6) / n;
  for (const v of [0, max / 2, max]) s.append(sv("line", { x1: L, x2: W - 4, y1: y(v), y2: y(v) }), sv("text", { x: L - 6, y: y(v) + 4, "text-anchor": "end" }, fmt(v)));
  q.waiting.forEach((v, i) => { const b = sv("rect", { x: L + i * bw + 1, y: y(v), width: Math.max(1, bw - 2), height: Hh - B - y(v) }); b.append(sv("title", {}, `${q.clock[i]}: ${fmt(v)} vehicles in queue`)); s.append(b); });
  for (let i = 0; i < n; i += Math.max(1, Math.round(n / 8))) s.append(sv("text", { x: L + i * bw + bw / 2, y: Hh - 8, "text-anchor": "middle" }, q.clock[i]));
  box.append(s);
  const peak = q.waiting.indexOf(Math.max(...q.waiting)), last = q.waiting[n - 1];
  $("queuenote").textContent = `Vehicles in queue at the study intersections when each 15-minute interval ends, summed over the tool's interval table. Peak: ${fmt(q.waiting[peak])} at ${q.clock[peak]}. `
    + `Last interval, ${q.clock[n - 1]}: ${last > 0.5 ? fmt(last) : "none"}.`;
  /* the lane groups whose queue lasted longest first: those never cleared, then the latest to clear */
  const open = g => g[5] === "not cleared", byEnd = file.queues.slice().sort((a, b) => open(b) - open(a) || String(b[5] || "").localeCompare(String(a[5] || "")) || (b[3] ?? 0) - (a[3] ?? 0));
  if (byEnd.length) $("queues").replaceChildren(th("Lane group", "Cleared by", "#Largest queue, veh", "At", "Grade at worst", "#95% queue, ft", "Reaches"),
    el("tbody", {}, ...byEnd.slice(0, 15).map(g => el("tr", {}, td(`${g[0]}, ${g[1]} ${g[2]}`), td(g[5] || "–"), td(fmt(g[3]), 1), td(g[4] || "–"), td(g[7] ? badge(g[7]) : "–"), td(fmt(g[6]), 1), td(g[8] || "")))));
}

function drawRamps(file) {
  const pickHour = table => { if (st.hour !== "worst") return (table[st.hour] || []).map(r => ({ r, hour: st.hour }));
    const best = new Map(); for (const h in table) for (const r of table[h]) { const k = typeof r[0] === "number" ? r[2] ?? 0 : r[3] ?? 0, b = best.get(r[0]); if (!b || k > b.k) best.set(r[0], { r, hour: h, k }); } return [...best.values()]; };
  const rs = pickHour(file.ramps), ss = pickHour(file.segments), wv = st.hour === "worst";
  $("ramps").replaceChildren(...(rs.length ? [th("Ramp", "#Ramp, veh/h", "#Ramp v/c", "#Freeway, veh/h", "#Freeway v/c", "#From the site", ...(wv ? ["Hour"] : [])),
    el("tbody", {}, ...rs.sort((a, b) => (b.r[2] ?? 0) - (a.r[2] ?? 0)).map(x => el("tr", {}, td(S.map.ramps[x.r[0]].name), td(fmt(x.r[1]), 1), td(fmt(x.r[2], 2), 1), td(fmt(x.r[3]), 1), td(fmt(x.r[4], 2), 1), td(fmt(x.r[5]), 1), ...(wv ? [td(hourName(x.hour))] : []))))] : []));
  $("segments").replaceChildren(...(ss.length ? [th("Freeway segment", "Grade", "#Density, pc/mi/lane", "#v/c", "#From the site", ...(wv ? ["Hour"] : [])),
    el("tbody", {}, ...ss.map(x => el("tr", {}, td(x.r[0]), td(x.r[1] ? badge(x.r[1]) : badge(null, x.r[5] || "–")), td(fmt(x.r[2], 1), 1), td(fmt(x.r[3], 2), 1), td(fmt(x.r[4]), 1), ...(wv ? [td(hourName(x.hour))] : []))))] : []));
  $("rampnote").textContent = file.summary ? "Ramps and freeway segments are in the tool's tables, which this run did not produce." : rs.length || ss.length
    ? "A ratio over 1.00 is over capacity." + (file.ramp_methods?.length ? ` Ramps, as the tool's table states its method: ${file.ramp_methods.join("; ")}.` : "") + (wv ? " Each in its own busiest hour." : "")
    : "No ramp or freeway counts for this hour.";
}

async function draw() {
  const file = await fileOf(st.scenario, st.case), sc = scenario();
  if (!file) return;
  const base = sc.compare_to && unitOf(sc.compare_to, st.case)?.done && S.merged ? await fileOf(sc.compare_to, st.case) : null;
  const rows = rowsOf(file, st.hour);
  drawMatrix(); drawTiles(rows, file); drawMap(rows, file); drawRates(rows, file, base); drawOne(rows, file); drawQueues(file); drawRamps(file);
}

async function start() {
  S = await json("study.json");
  document.title = `Stadium ratings: ${S.title}`;
  $("stamp").textContent = [S.title, S.variant !== "none" ? S.variant_label : "", S.tool, S.run, S.made].filter(Boolean).join(" · ");
  $("credit").textContent = S.credit || "";
  const done = S.units.filter(u => u.done), first = done.find(u => scenario(u.scenario).game) || done[0];
  $("lead").textContent = `${done.length} of ${S.units.length} cases of this run finished. A case is one scenario with one demand case. The grades are levels of service, A to F, as the traffic-study tool rates each study intersection hour by hour.`
    + (S.variant !== "none" ? ` This run uses a sensitivity file: ${S.variant_label}.` : "") + (S.part ? " It covers part of the study only." : "") + (S.intervals ? "" : " It rates the hours only: the game days were not run in 15-minute intervals.");
  if (!first) { $("matrixnote").textContent = "No case finished."; drawMatrix(); return; }
  st.scenario = first.scenario; st.case = first.case;
  if (S.explorer) { $("explorer").href = S.explorer; $("explorer").hidden = false; }
  $("scenario").addEventListener("change", e => { st.scenario = e.target.value; if (!unitOf()?.done) st.case = S.units.find(u => u.scenario === st.scenario && u.done).case; st.pick = null; filters(); draw(); });
  $("hour").addEventListener("change", e => { st.hour = e.target.value; draw(); });
  const themes = ["device", "light", "dark"], tb = $("theme");
  const show = () => { tb.textContent = "Theme: " + (document.documentElement.dataset.theme || "device"); };
  tb.addEventListener("click", () => { const t = themes[(themes.indexOf(document.documentElement.dataset.theme || "device") + 1) % 3];
    if (t === "device") { delete document.documentElement.dataset.theme; try { localStorage.removeItem("theme"); } catch {} } else { document.documentElement.dataset.theme = t; try { localStorage.setItem("theme", t); } catch {} } show(); });
  show();
  $("limits").replaceChildren(...[
    "No engineer has checked or sealed these ratings, and they are not the output of the programs agencies ask for in a filed study.",
    "Read the study's own documentation, in the tool's repository, before quoting a number from this page. The notes beside the intersections are the tool's own.",
    "An hour can carry a low and a high value in place of one. The page shows both.",
    "These are ratings of single intersections and ramps. How a jam spreads from road to road across the area is the simulation's question (general-sumo).",
  ].map(t => el("li", {}, t)));
  const files = $("files");
  if (window.EMBED) files.textContent = S.merged ? "This one-file copy carries the ratings only. The tool's report and its tables are in the run's tables folder." : "The tool wrote no tables: a case of the run did not finish.";
  else if (S.merged) files.replaceChildren(...(S.whole ? [] : [el("a", { href: "tables/READ-FIRST.txt" }, "READ-FIRST.txt"), " · "]), ...(S.report ? [el("a", { href: S.report, download: "" }, S.intervals ? "report.docx" : "report.docx (hours only)"), " · "] : []), ...S.tables.flatMap((t, i) => [i ? " · " : "", el("a", { href: "tables/" + t, download: "" }, t)]),
    " · ", el("a", { href: "stadium-ratings.html", download: "" }, "this page in one file"));
  else files.textContent = "The tool wrote no tables: a case of the run did not finish.";
  filters(); draw();
}
start().catch(e => { $("lead").textContent = "The page could not read its data: " + e.message; });
