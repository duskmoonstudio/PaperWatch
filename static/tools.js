/* Paper Watch — selection, background jobs, citation map, writing studio, reports.
   Loaded after the main script; uses its helpers ($, api, esc, toast, fmt, watches, papers, render). */

let view = "library";
try { view = localStorage.getItem("pw_view") || "library"; } catch (e) {}
const SEL = new Set((() => { try { return JSON.parse(localStorage.getItem("pw_sel") || "[]"); } catch (e) { return []; } })());

// ================================================================ navigation + selection
function showView(v) { view = v; render(); }
function markNav() {
  try { localStorage.setItem("pw_view", view); } catch (e) {}
  document.querySelectorAll(".navitem[data-v]").forEach(b => b.classList.toggle("active", b.dataset.v === view));
  if (view !== "library") document.querySelectorAll(".navitem[data-w]").forEach(b => b.classList.remove("active"));
  updateSelBar();
}
function renderTool(v) {
  return {map: renderMap, write: renderWrite, reports: renderReports, research: renderResearch, search: renderSearch,
          import: renderImport, about: renderAbout}[v]();
}

function saveSel() { try { localStorage.setItem("pw_sel", JSON.stringify([...SEL])); } catch (e) {} updateSelBar(); }
function toggleSel(id, on) { on ? SEL.add(id) : SEL.delete(id); saveSel(); }
function clearSel() { SEL.clear(); saveSel(); document.querySelectorAll(".sel").forEach(c => c.checked = false); }
function selectShown() { (papers || []).forEach(p => SEL.add(p.id)); saveSel(); document.querySelectorAll(".sel").forEach(c => c.checked = true); }
function updateSelBar() {
  let bar = document.getElementById("selbar");
  if (!bar) { bar = document.createElement("div"); bar.id = "selbar"; bar.className = "selbar"; bar.setAttribute("role", "region"); bar.setAttribute("aria-label", "Selected papers"); document.body.appendChild(bar); }
  bar.classList.toggle("show", SEL.size > 0 && view === "library");
  bar.innerHTML = `<span>${SEL.size} selected</span>
    <button onclick="selectShown()">+ all shown</button>
    <button onclick="openReportDlg('sel')">Report</button>
    <button onclick="writeFromSel()">Write</button>
    <button onclick="mapFromSel()">Map</button>
    <button onclick="clearSel()">Clear</button>`;
}
function writeFromSel() { WR.src = "sel"; showView("write"); }
function mapFromSel() { MAP.src = "sel"; showView("map"); }

function sourceOptions() {
  const o = [];
  if (SEL.size) o.push(`<option value="sel">Selected papers (${SEL.size})</option>`);
  o.push(`<option value="all">All papers</option>`);
  watches.forEach(w => o.push(`<option value="w${w.id}">${esc(w.name)} (${w.count})</option>`));
  return o.join("");
}
function sourceBody(v) {
  if (v === "sel") return {paper_ids: [...SEL]};
  if (v && v.startsWith("w")) return {watch: +v.slice(1)};
  return {};
}
function dlg(id, inner, width) {
  let d = document.getElementById(id);
  if (!d) { d = document.createElement("dialog"); d.id = id; document.body.appendChild(d); }
  if (width) d.style.width = width;
  d.innerHTML = inner;
  if (!d.open) d.showModal();
  return d;
}

// ================================================================ background jobs
function runJob(label, startPromise) {
  let bar = document.getElementById("jobbar");
  if (!bar) { bar = document.createElement("div"); bar.id = "jobbar"; bar.className = "jobbar"; bar.setAttribute("role", "status"); bar.setAttribute("aria-live", "polite"); document.body.appendChild(bar); }
  const el = document.createElement("div");
  el.className = "job";
  el.innerHTML = `<span class="spin"></span><div><b>${esc(label)}</b><span class="jmsg">Starting…</span></div>`;
  bar.appendChild(el);
  return new Promise(async (resolve, reject) => {
    let jid;
    try { const r = await startPromise; jid = r.job; if (!jid) throw new Error(r.msg || "Could not start"); }
    catch (e) { el.remove(); toast(String(e.message || e)); return reject(e); }
    const tick = async () => {
      let j;
      try { j = await api(`/api/jobs/${jid}`); } catch (e) { return setTimeout(tick, 2500); }
      el.querySelector(".jmsg").textContent = j.msg;
      if (j.status === "running") return setTimeout(tick, 1500);
      el.remove();
      if (j.status === "done") resolve(j.result);
      else { toast(j.error || "Failed"); reject(new Error(j.error)); }
    };
    tick();
  });
}

// ================================================================ reports
async function renderReports() {
  const reps = await api("/api/reports");
  $("#main").innerHTML = `
    <div class="head"><div><h1>Reports</h1>
      <div class="sub">LaTeX and PDF reports: comparison table of your extracted details, per-paper summaries, an optional synthesis, and BibTeX references.</div></div>
      <div class="actions"><button class="btn primary" onclick="openReportDlg()">New report</button></div></div>
    <div style="margin-top:18px">${reps.length ? reps.map(r => `
      <div class="panel rep"><div class="grow"><div class="t">${esc(r.title)}</div>
        <div class="m">${fmt(r.created)} · ${(r.paper_ids || []).length} papers${r.has_pdf ? "" : ` · <span style="color:var(--bad)">PDF not compiled</span>`}</div>
        ${!r.has_pdf && r.log ? `<details><summary class="hint" style="cursor:pointer">LaTeX log</summary><pre class="log">${esc(r.log)}</pre></details>` : ""}</div>
        ${r.has_pdf ? `<a class="btn primary small" target="_blank" href="/reports/${r.id}/pdf">Open PDF</a>` : ""}
        <a class="btn small" href="/reports/${r.id}/tex">.tex</a>
        <a class="btn small" href="/reports/${r.id}/bib">.bib</a>
        <a class="btn small" href="/reports/${r.id}/zip" title="All sources — upload to Overleaf">.zip</a>
        <button class="btn small ghost danger" onclick="delReport(${r.id})" title="Remove">✕</button></div>`).join("")
      : `<div class="empty">No reports yet. Tick papers in the library (or choose a whole watch) and create a report.</div>`}</div>`;
}
async function openReportDlg(src) {
  let styles = [];
  try { styles = await api("/api/styles"); } catch (e) {}
  dlg("repDlg", `<form method="dialog" onsubmit="return false"><div class="dlg-h">New report</div><div class="dlg-b">
    <label class="f">Papers</label><select class="in" id="rSrc">${sourceOptions()}</select>
    <label class="f">Title</label><input class="in" id="rTitle" placeholder="e.g. Literature update — November 2026">
    <label class="f" for="rStyle">Journal style</label>
    <select class="in" id="rStyle"><option value="">Standard report (author–year)</option>
      ${styles.map(s => `<option value="${s.id}">${esc(s.name)}</option>`).join("")}</select>
    <div class="hint">The synthesis is written the way that journal writes, with its citation style and its .bst file if you added one. The report keeps a readable layout (wide comparison tables don't fit a journal's two-column page).</div>
    <label class="f" style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="rSyn" checked> Include a synthesis relating the studies</label>
    <div class="hint">Themes, agreements, contradictions and open questions, with citations. Uses the LLM; without it you get the comparison table and per-paper summaries.</div>
    <label class="f" style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="rVision" checked> Follow my vision for the paper <span class="hint">(set in the Writing studio)</span></label>
    <label class="f">Focus of the synthesis <span class="hint">(optional)</span></label>
    <input class="in" id="rFocus" placeholder="e.g. how the methods compare and where the results disagree">
  </div><div class="dlg-f"><button class="btn" onclick="this.closest('dialog').close()">Cancel</button>
    <button class="btn primary" onclick="makeReport()">Create report</button></div></form>`);
  if (src === "sel" && SEL.size) $("#rSrc").value = "sel";
  else if (current !== "all" && view === "library") $("#rSrc").value = "w" + current;
}
async function makeReport() {
  const body = {...sourceBody($("#rSrc").value), title: $("#rTitle").value.trim(), synthesis: $("#rSyn").checked, focus: $("#rFocus").value.trim(),
                style_id: $("#rStyle").value === "" ? null : +$("#rStyle").value, use_vision: $("#rVision").checked};
  $("#repDlg").close();
  try {
    const r = await runJob("Building report", api("/api/reports", {method: "POST", body}));
    toast((r.has_pdf ? "Report ready" : "Report built, but the PDF did not compile (is LaTeX installed? the .tex and .zip are there)")
          + (r.no_synthesis ? `. Made without the AI synthesis: ${r.no_synthesis}` : ""), r.no_synthesis ? 9000 : 4000);
    view = "reports"; render();
  } catch (e) {}
}
async function delReport(id) {
  if (!confirm("Remove this report from the list? (Files stay in the data folder.)")) return;
  await api(`/api/reports/${id}`, {method: "DELETE"}); render();
}

// ================================================================ citation map
const MAP = {src: "all", mode: "network", early: true, late: true, data: null};
let SIM = null, DRAG = null, ANIM = 0;
const KC = {library: "lib", earlier: "early", later: "late", similar: "sim"};
const KLABEL = {library: "In your library", earlier: "Earlier work — cited by several of your papers",
                later: "Later work — cites several of your papers", similar: "Similar work"};

async function renderMap() {
  if (MAP.src === "sel" && !SEL.size) MAP.src = "all";
  $("#main").innerHTML = `
    <div class="head"><div><h1>Citation map</h1><div class="sub" id="mapSub">Loading…</div></div>
      <div class="actions"><button class="btn primary" onclick="updateCitations()">↻ Update citations</button></div></div>
    <div class="ctl">
      <select class="in" id="mSrc" aria-label="Papers to show">${sourceOptions()}</select>
      <div class="seg" id="mMode" role="group" aria-label="Layout"><button data-m="network">Network</button><button data-m="timeline">Timeline</button></div>
      <label><input type="checkbox" id="mEarly" ${MAP.early ? "checked" : ""}> <span class="dot" style="background:var(--c-early)"></span>Earlier work</label>
      <label><input type="checkbox" id="mLate" ${MAP.late ? "checked" : ""}> <span class="dot" style="background:var(--c-late)"></span>Later work</label>
      <span class="hint">Drag to pan · scroll to zoom · click a paper</span>
    </div>
    <div class="mapwrap">
      <div class="panel mapbox" id="mapbox"><svg id="msvg" role="group" aria-label="Citation network. Use Tab to move between papers and Enter to see details; the list beside the map has the same information."></svg><div class="maptip" id="mtip"></div>
        <div class="legend"><span><i style="background:var(--c-lib)"></i>Your papers</span><span><i style="background:var(--c-early)"></i>Earlier</span><span><i style="background:var(--c-late)"></i>Later</span><span>→ cites</span><a href="#" onclick="SIM&&(SIM.userMoved=false,fitView());return false">Fit</a></div></div>
      <div class="panel side" id="mside" tabindex="-1" aria-live="polite"></div>
    </div>`;
  $("#mSrc").value = MAP.src;
  $("#mSrc").onchange = e => { MAP.src = e.target.value; loadMap(); };
  document.querySelectorAll("#mMode button").forEach(b => {
    b.classList.toggle("on", b.dataset.m === MAP.mode);
    b.onclick = () => { MAP.mode = b.dataset.m; if (SIM) { SIM.userMoved = false; SIM.view = {x: 0, y: 0, k: 1}; applyView(); } document.querySelectorAll("#mMode button").forEach(x => x.classList.toggle("on", x === b)); layoutMap(); };
  });
  $("#mEarly").onchange = e => { MAP.early = e.target.checked; drawMap(); };
  $("#mLate").onchange = e => { MAP.late = e.target.checked; drawMap(); };
  SIM = null;
  loadMap();
}

async function loadMap() {
  const b = sourceBody(MAP.src), p = new URLSearchParams({suggest: 20});
  if (b.watch) p.set("watch", b.watch);
  if (b.paper_ids) p.set("ids", b.paper_ids.join(","));
  MAP.data = await api("/api/graph?" + p);
  const d = MAP.data;
  $("#mapSub").innerHTML = d.total
    ? `${d.total} papers · citation data for ${d.enriched}` + (d.enriched < d.total ? ` — click <b>Update citations</b> to fetch the rest` : "")
    : "No papers yet";
  drawMap();
}

async function updateCitations() {
  const b = sourceBody(MAP.src);
  try {
    const r = await runJob("Updating citation network", api("/api/graph/update", {method: "POST", body: {watch: b.watch}}));
    toast(`Citation data updated for ${r.updated} papers`);
    if (view === "map") loadMap();
  } catch (e) {}
}

function shortLabel(n) {
  const a = (n.authors || [])[0] || "";
  return `${a.split(" ").pop()}${n.year ? " " + n.year : ""}`;
}

function drawMap() {
  const svg = $("#msvg");
  if (!svg || !MAP.data) return;
  const d = MAP.data;
  const ns = d.nodes.filter(n => n.kind === "library" || (n.kind === "earlier" && MAP.early) || (n.kind === "later" && MAP.late));
  const ids = new Set(ns.map(n => n.id));
  const W = svg.clientWidth || 800, H = svg.clientHeight || 600;
  const prev = SIM ? SIM.idx : new Map();
  const nodes = ns.map(n => {
    const o = prev.get(n.id);
    return Object.assign({}, n, {
      x: o ? o.x : W / 2 + (Math.random() - .5) * W * .6, y: o ? o.y : H / 2 + (Math.random() - .5) * H * .6,
      vx: 0, vy: 0, r: 5 + 2.6 * Math.log10(1 + (n.cited_by || 0)) + (n.kind === "library" ? 2 : 0)});
  });
  const idx = new Map(nodes.map(n => [n.id, n]));
  const edges = d.edges.filter(e => ids.has(e.from) && ids.has(e.to)).map(e => ({s: idx.get(e.from), t: idx.get(e.to)}));
  const years = nodes.map(n => n.year).filter(Boolean);
  SIM = {nodes, edges, idx, W, H, ymin: years.length ? Math.min(...years) : 0, ymax: years.length ? Math.max(...years) : 0,
         view: SIM ? SIM.view : {x: 0, y: 0, k: 1}};
  buildSvg();
  layoutMap();
  renderSide(null);
}

function tx(year) { const {W, ymin, ymax} = SIM; return 70 + (year - ymin) / Math.max(1, ymax - ymin) * (W - 140); }

function buildSvg() {
  const svg = $("#msvg"), NS = "http://www.w3.org/2000/svg";
  svg.innerHTML = `<defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto">
    <path d="M0,0 L10,5 L0,10 z" fill="var(--muted)"/></marker></defs><g id="vp"><g id="axis" class="axis"></g><g id="eg"></g><g id="ng"></g></g>`;
  const eg = svg.querySelector("#eg"), ng = svg.querySelector("#ng");
  SIM.edges.forEach(e => {
    const l = document.createElementNS(NS, "line");
    l.setAttribute("class", "edge"); l.setAttribute("marker-end", "url(#arr)");
    eg.appendChild(l); e.el = l;
  });
  SIM.nodes.forEach(n => {
    const g = document.createElementNS(NS, "g");
    g.setAttribute("class", `node ${n.kind}${n.pid && SEL.has(n.pid) ? " selected" : ""}`);
    const c = document.createElementNS(NS, "circle"); c.setAttribute("r", n.r); g.appendChild(c);
    const t = document.createElementNS(NS, "text"); t.setAttribute("text-anchor", "middle"); t.setAttribute("dy", n.r + 12);
    t.textContent = shortLabel(n); g.appendChild(t);
    g.setAttribute("tabindex", "0"); g.setAttribute("role", "button");
    g.setAttribute("aria-label", `${n.title}, ${n.year || "year unknown"} — ${KLABEL[n.kind]}`);
    g.addEventListener("keydown", ev => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); focusNode(n); $("#mside")?.focus(); } });
    g.addEventListener("pointerdown", ev => { ev.stopPropagation(); DRAG = {n, moved: false}; });
    g.addEventListener("mouseenter", ev => showTip(ev, n));
    g.addEventListener("mouseleave", () => { const tp = $("#mtip"); if (tp) tp.style.display = "none"; });
    ng.appendChild(g); n.el = g;
  });
  applyView();
  bindPanZoom();
}

function showTip(ev, n) {
  const tp = $("#mtip"), box = $("#mapbox").getBoundingClientRect();
  tp.innerHTML = `<b>${esc(n.title)}</b><br>${esc((n.authors || []).join(", "))}${n.year ? " · " + n.year : ""}${n.hits ? `<br>${n.kind === "earlier" ? "cited by" : "cites"} ${n.hits} of your papers` : ""}`;
  tp.style.display = "block";
  tp.style.left = Math.min(ev.clientX - box.left + 12, box.width - 310) + "px";
  tp.style.top = (ev.clientY - box.top + 12) + "px";
}

function layoutMap() {
  if (!SIM) return;
  drawAxis();
  let alpha = 1;
  const token = ++ANIM;
  const frame = () => {
    if (token !== ANIM || !document.getElementById("msvg")) return;
    for (let i = 0; i < 3; i++) { tick(alpha); alpha *= 0.985; }
    paint();
    if (alpha > 0.02) requestAnimationFrame(frame);
    else if (!SIM.userMoved) fitView();
  };
  requestAnimationFrame(frame);
}

function tick(alpha) {
  const {nodes, edges, W, H} = SIM, tl = MAP.mode === "timeline";
  for (let i = 0; i < nodes.length; i++) {
    const a = nodes[i];
    for (let j = i + 1; j < nodes.length; j++) {
      const b = nodes[j];
      let dx = a.x - b.x, dy = a.y - b.y, d2 = dx * dx + dy * dy + 0.01;
      if (d2 > 640000) continue;
      const d = Math.sqrt(d2), min = a.r + b.r + 22;
      let f = 4000 * alpha / d2;
      if (d < min) f += (min - d) * 0.08;
      dx /= d; dy /= d;
      a.vx += dx * f * (tl ? 0.3 : 1); a.vy += dy * f; b.vx -= dx * f * (tl ? 0.3 : 1); b.vy -= dy * f;
    }
  }
  edges.forEach(e => {
    const dx = e.t.x - e.s.x, dy = e.t.y - e.s.y, d = Math.hypot(dx, dy) || 1, k = (d - 140) / d * 0.03 * alpha;
    if (!tl) { e.s.vx += dx * k; e.t.vx -= dx * k; }
    e.s.vy += dy * k; e.t.vy -= dy * k;
  });
  nodes.forEach(n => {
    if (tl && n.year) n.vx += (tx(n.year) - n.x) * 0.25 * alpha;
    else n.vx += (W / 2 - n.x) * 0.006 * alpha;
    n.vy += (H / 2 - 30 - n.y) * 0.006 * alpha;
    if (n.fx != null) { n.x = n.fx; n.y = n.fy; n.vx = n.vy = 0; return; }
    n.vx *= 0.6; n.vy *= 0.6; n.x += n.vx; n.y += n.vy;
  });
}

function paint() {
  SIM.edges.forEach(e => {
    const dx = e.t.x - e.s.x, dy = e.t.y - e.s.y, d = Math.hypot(dx, dy) || 1, ux = dx / d, uy = dy / d;
    e.el.setAttribute("x1", e.s.x + ux * e.s.r); e.el.setAttribute("y1", e.s.y + uy * e.s.r);
    e.el.setAttribute("x2", e.t.x - ux * (e.t.r + 2)); e.el.setAttribute("y2", e.t.y - uy * (e.t.r + 2));
  });
  SIM.nodes.forEach(n => n.el.setAttribute("transform", `translate(${n.x.toFixed(1)},${n.y.toFixed(1)})`));
}

function drawAxis() {
  const ax = $("#axis");
  if (!ax) return;
  if (MAP.mode !== "timeline" || !SIM.ymax) { ax.innerHTML = ""; return; }
  const span = Math.max(1, SIM.ymax - SIM.ymin), step = span > 40 ? 10 : span > 16 ? 5 : span > 6 ? 2 : 1;
  let h = "";
  for (let y = Math.ceil(SIM.ymin / step) * step; y <= SIM.ymax; y += step)
    h += `<line x1="${tx(y)}" x2="${tx(y)}" y1="-3000" y2="${SIM.H - 78}"/><text x="${tx(y)}" y="${SIM.H - 64}" text-anchor="middle">${y}</text>`;
  ax.innerHTML = h;
}

function fitView() {
  if (!SIM || !SIM.nodes.length) return;
  const xs = SIM.nodes.map(n => n.x), ys = SIM.nodes.map(n => n.y), pad = 60;
  const x0 = Math.min(...xs) - pad, x1 = Math.max(...xs) + pad, y0 = Math.min(...ys) - pad, y1 = Math.max(...ys) + pad + 20;
  const k = Math.max(0.3, Math.min(1.8, SIM.W / (x1 - x0), (SIM.H - 50) / (y1 - y0)));
  SIM.view = {k, x: (SIM.W - (x0 + x1) * k) / 2, y: (SIM.H - 50 - (y0 + y1) * k) / 2};
  const vp = $("#vp"); if (vp) { vp.style.transition = "transform .4s"; applyView(); setTimeout(() => vp.style.transition = "", 450); }
}
function applyView() { const v = SIM.view; $("#vp").setAttribute("transform", `translate(${v.x},${v.y}) scale(${v.k})`); }

function bindPanZoom() {
  const svg = $("#msvg");
  svg.onwheel = ev => {
    ev.preventDefault();
    const r = svg.getBoundingClientRect(), v = SIM.view;
    const k2 = Math.min(4, Math.max(0.25, v.k * (ev.deltaY < 0 ? 1.12 : 1 / 1.12)));
    const mx = ev.clientX - r.left, my = ev.clientY - r.top;
    v.x = mx - (mx - v.x) * k2 / v.k; v.y = my - (my - v.y) * k2 / v.k; v.k = k2; SIM.userMoved = true;
    applyView();
  };
  svg.onpointerdown = ev => {
    if (DRAG) return;
    DRAG = {pan: true, sx: ev.clientX, sy: ev.clientY, vx: SIM.view.x, vy: SIM.view.y, moved: false};
    $("#mapbox").classList.add("drag");
  };
  window.onpointermove = ev => {
    if (!DRAG || !SIM) return;
    if (DRAG.pan) {
      SIM.view.x = DRAG.vx + ev.clientX - DRAG.sx; SIM.view.y = DRAG.vy + ev.clientY - DRAG.sy;
      if (Math.abs(ev.clientX - DRAG.sx) + Math.abs(ev.clientY - DRAG.sy) > 3) DRAG.moved = SIM.userMoved = true;
      applyView();
    } else {
      const r = svg.getBoundingClientRect(), v = SIM.view;
      DRAG.n.fx = DRAG.n.x = (ev.clientX - r.left - v.x) / v.k;
      DRAG.n.fy = DRAG.n.y = (ev.clientY - r.top - v.y) / v.k;
      DRAG.moved = true; paint();
    }
  };
  window.onpointerup = () => {
    if (!DRAG) return;
    const mb = $("#mapbox"); if (mb) mb.classList.remove("drag");
    if (!DRAG.pan) { const n = DRAG.n; n.fx = n.fy = null; if (!DRAG.moved) focusNode(n); }
    else if (!DRAG.moved) focusNode(null);
    DRAG = null;
  };
}

function focusNode(n) {
  if (!SIM) return;
  const nb = new Set();
  if (n) { nb.add(n.id); SIM.edges.forEach(e => { if (e.s === n) nb.add(e.t.id); if (e.t === n) nb.add(e.s.id); }); }
  SIM.nodes.forEach(m => { m.el.classList.toggle("dim", !!n && !nb.has(m.id)); m.el.classList.toggle("focus", !!n && m.id === n.id); });
  SIM.edges.forEach(e => { const on = !!n && (e.s === n || e.t === n); e.el.classList.toggle("hi", on); e.el.classList.toggle("dim", !!n && !on); });
  renderSide(n);
}
function focusId(id) { const n = SIM && SIM.idx.get(id); if (n) focusNode(n); }

function addBtn(id) {
  return `<select class="in" aria-label="Add this paper to a watch" style="width:auto;padding:3px 6px;font-size:12px;margin-top:4px" onchange="addWork('${id}', this)">
    <option value="">＋ Add to watch…</option>${watches.map(w => `<option value="${w.id}">${esc(w.name)}</option>`).join("")}</select>`;
}
async function addWork(id, el) {
  if (!el.value) return;
  el.disabled = true;
  const r = await api("/api/graph/add", {method: "POST", body: {work_id: id, watch_id: +el.value}});
  if (!r.ok) { toast(r.msg); el.disabled = false; el.value = ""; return; }
  toast("Added — downloading and summarising");
  runJob("Adding paper", Promise.resolve({job: r.job})).then(() => { if (view === "map") loadMap(); loadWatches(); }).catch(() => {});
}
function toggleSelFromMap(pid) {
  SEL.has(pid) ? SEL.delete(pid) : SEL.add(pid); saveSel();
  const n = SIM.nodes.find(m => m.pid === pid);
  if (n) { n.el.classList.toggle("selected", SEL.has(pid)); renderSide(n); }
}
function openInLibrary(wid, title) { view = "library"; current = wid; filter = "all"; q = title; render(); }

function renderSide(n) {
  const side = $("#mside");
  if (!side || !MAP.data) return;
  if (n) {
    const cites = SIM.edges.filter(e => e.s === n).map(e => e.t), citedBy = SIM.edges.filter(e => e.t === n).map(e => e.s);
    const link = m => `<div class="sugg"><span class="dot" style="background:var(--c-${KC[m.kind]})"></span><span class="t" onclick="focusId('${m.id}')">${esc(m.title)}</span><div class="m">${esc(shortLabel(m))}</div></div>`;
    side.innerHTML = `<div class="hint"><span class="dot" style="background:var(--c-${KC[n.kind]})"></span>${KLABEL[n.kind]}</div>
      <h2 class="side-title">${esc(n.title)}</h2>
      <div class="meta">${esc((n.authors || []).join(", "))}${n.year ? " · " + n.year : ""}<br>${esc(n.venue || "")}${n.cited_by ? ` · cited ${n.cited_by}×` : ""}</div>
      ${n.summary ? `<p style="font-size:13px">${esc(n.summary)}</p>` : ""}
      <div class="card-actions">${n.doi ? `<a class="btn small" target="_blank" href="https://doi.org/${esc(n.doi)}">Publisher ↗</a>` : ""}
        ${n.kind === "library"
          ? `<button class="btn small" onclick="toggleSelFromMap(${n.pid})">${SEL.has(n.pid) ? "Unselect" : "Select"}</button>
             <button class="btn small" onclick='openInLibrary(${n.watch_id}, ${JSON.stringify(n.title).replace(/'/g, "&#39;")})'>Open in library</button>`
          : addBtn(n.id)}</div>
      ${cites.length ? `<h2 class="h4">Cites (${cites.length})</h2>${cites.map(link).join("")}` : ""}
      ${citedBy.length ? `<h2 class="h4">Cited by (${citedBy.length})</h2>${citedBy.map(link).join("")}` : ""}
      <p><button class="btn small ghost" onclick="focusNode(null)">← All suggestions</button></p>`;
    return;
  }
  const d = MAP.data;
  const item = m => `<div class="sugg"><span class="t" onclick="focusId('${m.id}')">${esc(m.title)}</span>
    <div class="m">${esc(shortLabel(m))}${m.venue ? " · " + esc(m.venue) : ""} · ${m.kind === "similar" ? "related" : (m.kind === "earlier" ? "cited by " : "cites ") + m.hits + " of yours"}</div>${addBtn(m.id)}</div>`;
  const early = d.nodes.filter(x => x.kind === "earlier"), late = d.nodes.filter(x => x.kind === "later");
  side.innerHTML = `
    <h2 class="h4" style="margin-top:0"><span class="dot" style="background:var(--c-early)"></span>Earlier work your papers build on</h2>
    ${early.map(item).join("") || '<div class="hint">None yet — click Update citations.</div>'}
    <h2 class="h4"><span class="dot" style="background:var(--c-late)"></span>Later work citing your papers</h2>
    ${late.map(item).join("") || '<div class="hint">None yet.</div>'}
    ${(d.similar || []).length ? `<h2 class="h4"><span class="dot" style="background:var(--c-sim)"></span>Similar work</h2>${d.similar.slice(0, 10).map(item).join("")}` : ""}`;
}

// ================================================================ writing studio
const KINDS = ["Introduction", "Literature review", "Discussion vs literature", "Related-work paragraph", "Abstract", "Conclusions", "Custom"];
const NEEDS_NOTES = ["Discussion vs literature", "Abstract", "Conclusions", "Custom"];
const WR = {src: null, draft: null, tab: "pdf", style: 0, form: null};

const VISION_HINT = "e.g.\n- Storyline: start from the practical problem, show what current approaches can't explain, then build the case for our approach.\n- Key message: the one result readers should remember.\n- Emphasise physical mechanisms over empirical fits (or the other way round).\n- Tone: confident but measured; short sentences; active voice.\n- Avoid: 'novel', 'for the first time', long lists of citations.";
async function renderWrite() {
  const [drafts, styles, vis] = await Promise.all([api("/api/drafts"), api("/api/styles"), api("/api/writing/vision")]);
  WR.vision = vis.vision || "";
  if (!WR.src || (WR.src === "sel" && !SEL.size)) WR.src = SEL.size ? "sel" : "all";
  $("#main").innerHTML = `
    <div class="head"><div><h1>Writing studio</h1>
      <div class="sub">Relates the chosen studies, then drafts journal-style LaTeX that cites only papers in your library.</div></div></div>
    <div class="studio" style="margin-top:16px">
      <div>
        <div class="panel">
          <label class="f" style="margin-top:0">Write</label>
          <select class="in" id="wKind">${KINDS.map(k => `<option>${k}</option>`).join("")}</select>
          <label class="f">From papers</label><select class="in" id="wSrc">${sourceOptions()}</select>
          <label class="f">Style</label>
          <div class="row"><select class="in" id="wStyleSel">${styles.map(s => `<option value="${s.id}">${esc(s.name)}</option>`).join("")}</select>
            <button class="btn" style="flex:none" onclick="openStyleDlg()">Styles…</button></div>
          <label class="f">Your study, results and emphasis</label>
          <textarea class="in" id="wNotes" style="min-height:140px" placeholder="e.g. We study &lt;system&gt; under &lt;conditions&gt; using &lt;methods&gt;. Main result: &lt;finding, with numbers&gt;, which differs from earlier work in &lt;how&gt;. Emphasise &lt;what matters most&gt;."></textarea>
          <div class="hint">Needed for discussion, abstract and conclusions; optional for introductions and reviews (it sets the angle).</div>
          <details class="vision" ${WR.vision ? "" : "open"}>
            <summary><b>My vision for the paper</b> <span class="hint">${WR.vision ? "· saved ✓" : "(optional)"}</span></summary>
            <div class="hint" style="margin:4px 0 6px">How you want your paper to read: the storyline, the key message, what to emphasise, tone, structure, words to avoid. Every draft and report follows it, on top of the journal's style.</div>
            <textarea class="in" id="wVision" style="min-height:150px" placeholder="${VISION_HINT}">${esc(WR.vision)}</textarea>
            <button class="btn small" style="margin-top:6px" onclick="saveVision()">Save my vision</button>
          </details>
          <label class="f" style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="wUseVision" ${WR.useVision === false ? "" : "checked"}> Follow my vision in this draft</label>
          <label class="f">Length</label>
          <select class="in" id="wWords"><option value="250">~250 words</option><option value="500">~500 words</option><option value="900" selected>~900 words</option><option value="1500">~1500 words</option><option value="2500">~2500 words</option></select>
          <label class="f">Draft title <span class="hint">(optional)</span></label><input class="in" id="wTitleIn">
          <button class="btn primary" style="width:100%;justify-content:center;margin-top:14px" onclick="generateDraft()">Relate studies &amp; write</button>
          <div class="note-ai">Check every sentence against the papers before use. JFM requires AI-generated text to be declared in the Acknowledgements.</div>
        </div>
        <div class="panel draftlist" style="margin-top:14px;padding:10px">
          <div class="sect" style="padding-top:4px">Drafts</div>
          ${drafts.map(d => `<div class="d" data-id="${d.id}" onclick="openDraft(${d.id})">${esc(d.title)}<small>${esc(d.kind)} · ${(d.paper_ids || []).length} papers · ${fmt(d.created)}</small></div>`).join("")
            || '<div class="hint" style="padding:6px 10px">No drafts yet.</div>'}
        </div>
      </div>
      <div id="draftView"><div class="panel empty">Choose papers and a section, describe your study, then click <b>Relate studies &amp; write</b>.</div></div>
    </div>`;
  $("#wSrc").value = WR.src;
  $("#wSrc").onchange = e => WR.src = e.target.value;
  if (styles.find(s => s.id === WR.style)) $("#wStyleSel").value = WR.style;
  $("#wStyleSel").onchange = e => WR.style = +e.target.value;
  if (WR.form) { $("#wKind").value = WR.form.kind; $("#wNotes").value = WR.form.notes; $("#wWords").value = WR.form.words; $("#wTitleIn").value = WR.form.title; }
  if (!styles.find(s => s.id === WR.style)) WR.style = 0;
  const target = WR.draft && drafts.find(d => d.id === WR.draft) ? WR.draft : (drafts[0] || {}).id;
  if (target) openDraft(target);
}

async function saveVision(quiet) {
  WR.vision = $("#wVision").value;
  await api("/api/writing/vision", {method: "PUT", body: {vision: WR.vision}});
  if (!quiet) { toast(WR.vision.trim() ? "Vision saved — drafts and reports will follow it" : "Vision cleared"); }
  const h = document.querySelector(".vision summary .hint"); if (h) h.textContent = WR.vision.trim() ? "· saved ✓" : "(optional)";
}
async function generateDraft() {
  WR.form = {kind: $("#wKind").value, notes: $("#wNotes").value, words: $("#wWords").value, title: $("#wTitleIn").value};
  WR.style = +$("#wStyleSel").value;
  WR.useVision = $("#wUseVision").checked;
  if ($("#wVision").value.trim() !== (WR.vision || "").trim()) await saveVision(true);   // unsaved edits count
  const body = {...sourceBody($("#wSrc").value), kind: WR.form.kind, notes: WR.form.notes.trim(), words: +WR.form.words,
                title: WR.form.title.trim(), style_id: WR.style, use_vision: WR.useVision};
  if (NEEDS_NOTES.includes(body.kind) && !body.notes) return toast("Describe your study and results in the notes for this section type");
  try {
    const r = await runJob("Writing: " + body.kind, api("/api/drafts", {method: "POST", body}));
    WR.draft = r.draft_id; WR.tab = "pdf";
    if (view === "write") render();
  } catch (e) {}
}

async function openDraft(id) {
  WR.draft = id;
  document.querySelectorAll(".draftlist .d").forEach(el => el.classList.toggle("on", +el.dataset.id === id));
  const d = await api(`/api/drafts/${id}`), box = $("#draftView");
  if (!box) return;
  const tabs = [["pdf", "PDF preview"], ["text", "LaTeX"], ["plan", "How the studies relate"], ["refs", "Citation keys"]];
  box.innerHTML = `<div class="panel" style="padding:16px 18px">
    <div class="head"><div><h2 style="font-family:var(--serif);font-size:22px;margin:0 0 6px">${esc(d.title)}</h2>
      <div class="sub">${esc(d.kind)} · ${d.keys.length} papers · ${fmt(d.created)}</div></div>
      <div class="actions"><a class="btn small" href="/drafts/${id}/body">body.tex</a><a class="btn small" href="/drafts/${id}/bib">refs.bib</a>
        <a class="btn small" href="/drafts/${id}/zip" title="All sources — upload to Overleaf">.zip</a>
        <button class="btn small ghost danger" onclick="delDraft(${id})" title="Delete">✕</button></div></div>
    ${(d.warnings || []).length ? `<div class="warn">${d.warnings.map(w => `<div>⚠ ${esc(w)}</div>`).join("")}</div>` : ""}
    <div class="tabs" style="margin:10px 0 12px;display:inline-flex">${tabs.map(([k, l]) => `<button class="tab ${WR.tab === k ? "active" : ""}" onclick="WR.tab='${k}';openDraft(${id})">${l}</button>`).join("")}</div>
    <div id="dtab"></div></div>`;
  const t = $("#dtab");
  if (WR.tab === "pdf") {
    t.innerHTML = d.has_pdf ? `<iframe class="pdfview" title="PDF preview of ${esc(d.title)}" src="/drafts/${id}/pdf#view=FitH&t=${Date.now()}"></iframe>`
      : `<div class="empty">No PDF — LaTeX isn't installed on this computer or the text has an error (see warnings). The .zip still compiles on Overleaf.</div>`;
  } else if (WR.tab === "text") {
    t.innerHTML = `<textarea class="texed" id="texed" aria-label="LaTeX source of the draft" spellcheck="false"></textarea>
      <div style="margin-top:8px;display:flex;gap:10px;align-items:center"><button class="btn primary" onclick="saveDraft(${id})">Save &amp; recompile</button>
      <span class="hint">Cite with \\citet{key} / \\citep{key} — keys are on the Citation keys tab.</span></div>`;
    $("#texed").value = d.latex || "";
  } else if (WR.tab === "plan") {
    t.innerHTML = planHtml(d.plan || {});
  } else {
    t.innerHTML = d.keys.map(k => `<div class="sugg"><span class="key">${esc(k.key)}</span> ${esc(k.title)} <span class="m">(${esc(k.year)})</span></div>`).join("");
  }
}

function planHtml(p) {
  const ks = a => `<div class="keys">${(a || []).map(k => `<span class="key">${esc(k)}</span>`).join("")}</div>`;
  let h = "";
  if ((p.themes || []).length) h += `<h2 class="h4">Themes</h2>` + p.themes.map(t => `<div class="theme"><b>${esc(t.title)}</b><div>${esc(t.summary)}</div>${ks(t.keys)}</div>`).join("");
  if ((p.lineage || []).length) h += `<h2 class="h4">Lineage</h2><ul class="find">${p.lineage.map(l => `<li><span class="key">${esc(l.from)}</span> → <span class="key">${esc(l.to)}</span> ${esc(l.relation)}</li>`).join("")}</ul>`;
  if ((p.agreements || []).length) h += `<h2 class="h4">Agreements</h2><ul class="find">${p.agreements.map(a => `<li>${esc(a.claim)} ${ks(a.keys)}</li>`).join("")}</ul>`;
  if ((p.contradictions || []).length) h += `<h2 class="h4">Contradictions</h2><ul class="find">${p.contradictions.map(c => `<li><b>${esc(c.issue)}</b>${c.possible_reasons ? ` — <i>${esc(c.possible_reasons)}</i>` : ""} ${ks(c.keys)}</li>`).join("")}</ul>`;
  if ((p.gaps || []).length) h += `<h2 class="h4">Open questions</h2><ul class="find">${p.gaps.map(g => `<li>${esc(g)}</li>`).join("")}</ul>`;
  if ((p.narrative || []).length) h += `<h2 class="h4">Narrative outline</h2><ol class="find">${p.narrative.map(n => `<li>${esc(n)}</li>`).join("")}</ol>`;
  return h || `<div class="empty">No relationship map for this draft.</div>`;
}

async function saveDraft(id) {
  const r = await api(`/api/drafts/${id}`, {method: "PUT", body: {latex: $("#texed").value}});
  toast(r.has_pdf ? "Saved and recompiled" : "Saved — PDF did not compile");
  openDraft(id);
}
async function delDraft(id) {
  if (!confirm("Delete this draft?")) return;
  await api(`/api/drafts/${id}`, {method: "DELETE"});
  WR.draft = null; render();
}

// ---------------------------------------------------------------- style profiles
let STYLE_J = "jfm";
let JNAME = {jfm: "Journal of Fluid Mechanics", pof: "Physics of Fluids"};
const DETAIL_HINT = "e.g.\nfigure captions (numbering, capitalisation, sub-figure labels)\ntable titles\nsection heading style\nhow units and uncertainties are written\nreference list format";
function savedDetails(j) { try { return localStorage.getItem("pw_details_" + j) || ""; } catch (e) { return ""; } }
async function openStyleDlg(selectId) {
  const [styles, corpusAll, journals] = await Promise.all([api("/api/styles"), api("/api/styles/corpus"), api("/api/journals")]);
  JNAME = Object.fromEntries(Object.entries(corpusAll).map(([k, v]) => [k, v.name]));
  if (!corpusAll[STYLE_J]) STYLE_J = "jfm";
  const corpus = corpusAll[STYLE_J], jr = journals.find(j => j.key === STYLE_J) || {files: []};
  const sid = selectId != null ? selectId : WR.style || 0;
  const cur = styles.find(s => s.id === sid) || styles[0];
  dlg("styleDlg", `<form method="dialog" onsubmit="return false"><div class="dlg-h">Writing styles</div><div class="dlg-b">
    <div class="theme" style="margin-top:0"><b>Learn the style from real papers in</b>
      <div class="row" style="margin-top:6px;align-items:center">
        <select class="in" id="stJournal" aria-label="Journal" onchange="if (this.value === '+') { openJournalDlg(); } else { STYLE_J = this.value; openStyleDlg(); }">
          ${Object.entries(JNAME).map(([k, n]) => `<option value="${k}" ${k === STYLE_J ? "selected" : ""}>${esc(n)}</option>`).join("")}
          <option value="+">＋ Add a journal…</option></select>
        ${jr.builtin ? "" : `<button class="btn small" style="flex:none" onclick="openJournalDlg(${jr.id})">Journal settings</button>`}</div>
      <div class="hint" style="margin:6px 0 8px">Reads up to 12 papers and studies how they are written — section structure, how introductions build the argument, how prior work is woven into sentences, notation, cross-referencing, tense and hedging — and writes a style guide you can edit.</div>
      <div>${corpus.library.length} ${esc(JNAME[STYLE_J])} papers with PDFs in your library · <b id="corpN">${corpus.uploaded.length}</b> uploaded PDFs</div>
      <label class="f" for="stDetails">Also study these details <span class="hint">(one per line, optional)</span></label>
      <textarea class="in" id="stDetails" style="min-height:92px" placeholder="${DETAIL_HINT}">${esc(savedDetails(STYLE_J))}</textarea>
      <div class="hint">Anything visible in the text: caption wording and numbering, table titles, heading style, units, how equations are introduced. Fonts and page layout come from the journal's LaTeX template (below).</div>
      <div class="row" style="margin-top:8px;align-items:center">
        <label class="btn" style="flex:none">Upload sample PDFs<input type="file" accept="application/pdf" multiple hidden onchange="uploadCorpus(this)"></label>
        <input class="in" id="stNewName" aria-label="Name for the learned style" value="${esc(JNAME[STYLE_J])} (learned)">
        <button class="btn primary" style="flex:none" onclick="analyseStyle()">Analyse</button></div>
      <div class="tmpl"><b>LaTeX template files</b> <span class="hint">(.cls, .bst, .sty from the journal's "Guide for authors" page — optional)</span>
        <div>${jr.files.length ? jr.files.map(f => `<span class="key">${esc(f)} <button class="linkbtn" aria-label="Remove ${esc(f)}" onclick="delTemplate('${STYLE_J}','${esc(f)}')">✕</button></span>`).join(" ") : `<span class="hint">none — a standard layout is used</span>`}
        <label class="btn small" style="margin-left:6px">Add files<input type="file" accept=".cls,.bst,.sty,.clo,.bbx,.cbx" multiple hidden onchange="uploadTemplate(this)"></label></div></div>
    </div>
    <label class="f">Style</label>
    <select class="in" id="stSel" onchange="openStyleDlg(+this.value)">${styles.map(s => `<option value="${s.id}" ${s.id === cur.id ? "selected" : ""}>${esc(s.name)}</option>`).join("")}</select>
    <label class="f">Name</label><input class="in" id="stName" value="${esc(cur.name)}">
    <label class="f">Style guide <span class="hint">(this exact text is given to the writer — edit freely)</span></label>
    <textarea class="in stylebox" id="stGuide" spellcheck="false"></textarea>
    ${cur.details ? `<div class="hint">Details studied: ${esc(cur.details.split("\n").join("; "))}</div>` : ""}
    ${cur.sources && cur.sources.length ? `<div class="hint">Learned from: ${cur.sources.map(esc).join("; ")}</div>` : ""}
  </div><div class="dlg-f">
    ${cur.id > 0 ? `<button class="btn danger" style="margin-right:auto" onclick="delStyle(${cur.id})">Delete</button>` : `<span class="hint" style="margin-right:auto">Saving a baseline creates an editable copy.</span>`}
    <button class="btn" onclick="this.closest('dialog').close()">Close</button>
    <button class="btn primary" onclick="saveStyle(${cur.id})">Save</button></div></form>`, "min(860px,95vw)");
  $("#stGuide").value = cur.guide || "";
  $("#stDetails").oninput = e => { try { localStorage.setItem("pw_details_" + STYLE_J, e.target.value); } catch (x) {} };
}
async function uploadTemplate(input) {
  const fd = new FormData();
  [...input.files].forEach(f => fd.append("files", f));
  const r = await fetch(`/api/journals/${STYLE_J}/files`, {method: "POST", body: fd}).then(r => r.json());
  toast(`${r.saved.length} template file(s) added` + (r.skipped.length ? ` · skipped ${r.skipped.join(", ")} (only .cls .bst .sty .clo .bbx .cbx)` : ""), 5000);
  openStyleDlg();
}
async function delTemplate(key, name) {
  await api(`/api/journals/${key}/files/${encodeURIComponent(name)}`, {method: "DELETE"});
  openStyleDlg();
}

// ---------------------------------------------------------------- journals you add
async function openJournalDlg(jid) {
  const all = await api("/api/journals");
  const j = all.find(x => x.id === jid && !x.builtin) || {citations: "authoryear", spelling: "British"};
  const radio = (name, val, label) => `<label><input type="radio" name="${name}" value="${val}" ${j[name] === val ? "checked" : ""}> ${label}</label>`;
  dlg("journalDlg", `<form method="dialog" onsubmit="return false"><div class="dlg-h">${j.id ? "Journal settings" : "Add a journal"}</div><div class="dlg-b">
    <label class="f" for="jnName">Journal name</label>
    <input class="in" id="jnName" value="${esc(j.name || "")}" placeholder="e.g. Journal of Applied Physics">
    <label class="f" for="jnMatch">How the name appears on papers in your library <span class="hint">(finds sample papers; blank = same as above)</span></label>
    <input class="in" id="jnMatch" value="${esc(j.match && j.match !== j.name ? j.match : "")}" placeholder="e.g. Applied Physics">
    <div class="row">
      <fieldset class="opt"><legend class="f">Citations</legend>${radio("citations", "authoryear", "Author–year (Smith et al., 2020)")}${radio("citations", "numbered", "Numbered [1]")}</fieldset>
      <fieldset class="opt"><legend class="f">Spelling</legend>${radio("spelling", "British", "British")}${radio("spelling", "American", "American")}</fieldset></div>
    <label class="f" for="jnReq">Rules from the journal's "Guide for authors" <span class="hint">(optional — paste them)</span></label>
    <textarea class="in" id="jnReq" style="min-height:120px" placeholder="e.g.\n- Abstract of at most 200 words; 1–7 keywords.\n- Highlights: 3–5 bullet points, each ≤ 85 characters.\n- Figure captions: 'Fig. 1.' followed by a title; units in square brackets.">${esc(j.requirements || "")}</textarea>
    <div class="row">
      <div><label class="f" for="jnClass">LaTeX document class <span class="hint">(optional)</span></label>
        <input class="in" id="jnClass" value="${esc(j.doc_class || "")}" placeholder="e.g. elsarticle"></div>
      <div><label class="f" for="jnOpts">Class options</label>
        <input class="in" id="jnOpts" value="${esc(j.class_options || "")}" placeholder="e.g. preprint,12pt"></div></div>
    <div class="hint">Drafts then use the journal's own layout. Elsevier journals: <code>elsarticle</code>; AIP: <code>revtex4-2</code> with <code>aip</code>; Springer: <code>svjour3</code>. Classes not in MiKTeX/TeX Live can be added as files in Writing styles. If the class doesn't compile, Paper Watch falls back to a plain layout and says so.</div>
  </div><div class="dlg-f">
    ${j.id ? `<button class="btn danger" style="margin-right:auto" onclick="delJournal(${j.id})">Delete journal</button>` : ""}
    <button class="btn" onclick="this.closest('dialog').close(); openStyleDlg()">Cancel</button>
    <button class="btn primary" onclick="saveJournal(${j.id || 0})">${j.id ? "Save" : "Add journal"}</button></div></form>`, "min(720px,95vw)");
}
async function saveJournal(id) {
  const body = {name: $("#jnName").value.trim(), match: $("#jnMatch").value.trim() || $("#jnName").value.trim(),
                citations: (document.querySelector("input[name=citations]:checked") || {}).value,
                spelling: (document.querySelector("input[name=spelling]:checked") || {}).value,
                requirements: $("#jnReq").value, doc_class: $("#jnClass").value.trim(), class_options: $("#jnOpts").value.trim()};
  if (!body.name) return toast("Give the journal's name");
  const r = await api(id ? `/api/journals/${id}` : "/api/journals", {method: id ? "PUT" : "POST", body});
  $("#journalDlg").close();
  STYLE_J = r.key;
  toast(id ? "Journal saved" : `${r.name} added. Upload a few of its papers and click Analyse to learn its style.`, 6000);
  if (!id) WR.style = r.baseline_style;
  openStyleDlg(id ? null : r.baseline_style);
  if (view === "write") render();
}
async function delJournal(id) {
  if (!confirm("Delete this journal and the styles learned for it? Drafts already written are kept.")) return;
  await api(`/api/journals/${id}`, {method: "DELETE"});
  $("#journalDlg").close(); STYLE_J = "jfm"; WR.style = 0; openStyleDlg(0);
  if (view === "write") render();
}
async function uploadCorpus(input) {
  const fd = new FormData();
  [...input.files].forEach(f => fd.append("files", f));
  const r = await fetch("/api/styles/upload?journal=" + STYLE_J, {method: "POST", body: fd}).then(r => r.json());
  $("#corpN").textContent = r.total;
  toast(`${r.saved} PDFs added`);
}
async function analyseStyle() {
  const name = $("#stNewName").value.trim() || `${JNAME[STYLE_J]} (learned)`;
  try { localStorage.setItem("pw_details_" + STYLE_J, $("#stDetails").value); } catch (e) {}
  $("#styleDlg").close();
  try {
    const details = savedDetails(STYLE_J).split("\n").map(x => x.trim()).filter(Boolean);
    const r = await runJob(`Learning ${JNAME[STYLE_J]} style`, api("/api/styles/analyse", {method: "POST", body: {name, journal: STYLE_J, details}}));
    WR.style = r.style_id;
    toast(`Style learned from ${r.analysed} papers`);
    if (view === "write") render();
    openStyleDlg(r.style_id);
  } catch (e) {}
}
async function saveStyle(id) {
  const s = await api(`/api/styles/${id}`, {method: "PUT", body: {name: $("#stName").value.trim(), guide: $("#stGuide").value}});
  WR.style = s.id; toast("Style saved");
  openStyleDlg(s.id);
  if (view === "write") { const sel = $("#wStyleSel"); if (sel) render(); }
}
async function delStyle(id) {
  if (!confirm("Delete this style?")) return;
  await api(`/api/styles/${id}`, {method: "DELETE"});
  WR.style = 0; $("#styleDlg").close(); if (view === "write") render();
}


// ================================================================ markdown (research summaries)
function md(src) {
  const inline = t => esc(t).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/(^|\W)\*(?!\s)(.+?)\*(?=\W|$)/g, "$1<i>$2</i>")
    .replace(/`([^`]+)`/g, "<code>$1</code>");
  const lines = String(src || "").split("\n"), out = [];
  let list = null, table = [];
  const flushList = () => { if (list) { out.push(`</${list}>`); list = null; } };
  const flushTable = () => {
    if (!table.length) return;
    const rows = table.filter(r => !/^\s*\|?\s*:?-{2,}/.test(r)).map(r => r.trim().replace(/^\||\|$/g, "").split("|").map(c => inline(c.trim())));
    out.push(`<table class="mdt">${rows.map((r, i) => `<tr>${r.map(c => i ? `<td>${c}</td>` : `<th>${c}</th>`).join("")}</tr>`).join("")}</table>`);
    table = [];
  };
  for (const l of lines) {
    if (/^\s*\|/.test(l)) { flushList(); table.push(l); continue; }
    flushTable();
    let m;
    if ((m = l.match(/^(#{1,4})\s+(.*)/))) { flushList(); out.push(`<h${Math.min(5, m[1].length + 2)}>${inline(m[2])}</h${Math.min(5, m[1].length + 2)}>`); }
    else if ((m = l.match(/^\s*[-*•]\s+(.*)/))) { if (list !== "ul") { flushList(); out.push("<ul>"); list = "ul"; } out.push(`<li>${inline(m[1])}</li>`); }
    else if ((m = l.match(/^\s*\d+[.)]\s+(.*)/))) { if (list !== "ol") { flushList(); out.push("<ol>"); list = "ol"; } out.push(`<li>${inline(m[1])}</li>`); }
    else if (!l.trim()) flushList();
    else { flushList(); out.push(`<p>${inline(l)}</p>`); }
  }
  flushList(); flushTable();
  return out.join("");
}

function checklistHtml(p) {
  const cl = (p.extraction || {}).checklist || [];
  if (!cl.length) return "";
  const found = cl.filter(c => c.found), miss = cl.filter(c => !c.found);
  return `<h3 class="h4">Your checklist — ${found.length} of ${cl.length} found</h3>
    <ul class="cl">${found.map(c => `<li class="yes"><b>${esc(c.item)}</b>${c.detail ? ": " + esc(c.detail) : ""}</li>`).join("")}</ul>
    ${miss.length ? `<details><summary class="hint" style="cursor:pointer">Not reported (${miss.length})</summary><ul class="cl">${miss.map(c => `<li class="no">${esc(c.item)}</li>`).join("")}</ul></details>` : ""}`;
}

async function researchSummary(pid) {
  try {
    await runJob("Research summary", api(`/api/papers/${pid}/research_summary`, {method: "POST"}));
    await loadPapers();
    const card = $("#p" + pid);
    if (card) { card.classList.add("open"); $("#rs" + pid)?.scrollIntoView({behavior: "smooth", block: "start"}); }
  } catch (e) {}
}

// ================================================================ settings helpers
async function organiseLibrary() {
  await saveSettings();
  try { const r = await runJob("Filing PDFs", api("/api/library/organise", {method: "POST"})); toast(`${r.moved} PDFs filed in ${r.folder}`); } catch (e) {}
}
async function showQuartiles() {
  const q = await api("/api/quartiles");
  $("#qStatus").innerHTML = q.loaded ? `Loaded: ${q.journals.toLocaleString()} journals (updated ${esc(q.updated)})`
    : `<span style="color:var(--warn)">Not loaded — Q1 badges and Q1 ranking need this list.</span>`;
}
async function quartileDownload() {
  $("#qStatus").textContent = "Downloading…";
  const r = await api("/api/quartiles/download", {method: "POST"});
  if (!r.ok) toast(r.msg);
  showQuartiles();
}
async function quartileUpload(input) {
  const fd = new FormData(); fd.append("file", input.files[0]);
  const r = await fetch("/api/quartiles/upload", {method: "POST", body: fd}).then(r => r.json());
  toast(r.ok ? `Quartiles loaded for ${r.journals.toLocaleString()} journals` : r.msg);
  showQuartiles();
}

// ================================================================ my research
let ME = null;
let ME_DRAFT = null;                       // text typed in "Your study" but not saved yet
async function renderResearch() {
  ME = await api("/api/research");
  const pf = ME.profile;
  if (ME_DRAFT !== null && ME_DRAFT !== (ME.study || "")) setTimeout(() => { const t = $("#meStudy"); if (t) t.value = ME_DRAFT; }, 0);
  $("#main").innerHTML = `
    <div class="head"><div><h1>My research</h1>
      <div class="sub">Describe your study in your own words. The agent turns it into a checklist of what to look for in papers, then uses it to judge relevance and to read and summarise every paper for you.</div></div></div>
    <div class="panel" style="padding:16px 18px;margin-top:16px">
      <label class="f" style="margin-top:0">Your study</label>
      <textarea class="in" id="meStudy" style="min-height:220px" oninput="ME_DRAFT = this.value" placeholder="Write everything that matters: the problem and why it matters, the system or material you study, conditions and parameter ranges, experimental or numerical methods (instruments, techniques, models, software), what you have found so far, what you are trying to explain, and which kinds of papers you need (comparison data, methods, mechanisms, validation cases)…">${esc(ME.study || "")}</textarea>
      <div style="display:flex;gap:8px;margin-top:10px;align-items:center">
        <button class="btn primary" onclick="buildChecklist()">${pf ? "Rebuild checklist from this text" : "Build checklist"}</button>
        <button class="btn" onclick="saveStudyText()">Save text only</button>
        ${ME.updated ? `<span class="hint">Last saved ${fmt(ME.updated)}</span>` : ""}</div>
    </div>
    <div id="meProfile">${pf ? profileEditor(pf) : `<div class="empty">No checklist yet. Write about your study above and click <b>Build checklist</b>.</div>`}</div>`;
}

function profileEditor(pf) {
  const pri = v => ["high", "medium", "low"].map(x => `<option ${x === (v || "medium") ? "selected" : ""}>${x}</option>`).join("");
  return `<div class="panel" style="padding:16px 18px;margin-top:16px">
    <h2 class="h4" style="margin-top:0">Research focus (used to judge relevance)</h2>
    <textarea class="in" id="meFocus" aria-label="Research focus" style="min-height:80px">${esc(pf.focus || "")}</textarea>
    <h2 class="h4">What to check for in each paper</h2>
    <table class="cltab" id="meCl"><tr><th style="width:112px">Priority</th><th style="width:20%">Item</th><th>What to look for</th><th style="width:28%">Why it matters</th><th><span class="sr-only">Remove</span></th></tr>
      ${(pf.checklist || []).map((c, i) => `<tr><td><select class="in" aria-label="Priority, item ${i + 1}">${pri(c.priority)}</select></td>
        <td><input class="in" aria-label="Item ${i + 1}" value="${esc(c.item)}"></td><td><textarea class="in" aria-label="What to look for, item ${i + 1}">${esc(c.look_for)}</textarea></td>
        <td><textarea class="in" aria-label="Why it matters, item ${i + 1}">${esc(c.why)}</textarea></td><td><button class="btn small ghost" aria-label="Remove item ${i + 1}" onclick="this.closest('tr').remove()">✕</button></td></tr>`).join("")}
    </table>
    <button class="btn small" style="margin-top:6px" onclick="addClRow()">＋ Add item</button>
    <div class="row" style="margin-top:6px">
      <div><h2 class="h4">Comparison-table columns <span class="hint">(extracted from every paper)</span></h2>
        <textarea class="in" id="meFields" aria-label="Comparison-table columns, comma separated">${esc((pf.fields || []).join(", "))}</textarea></div>
      <div><h2 class="h4">Search keywords</h2><textarea class="in" id="meKw" aria-label="Search keywords, comma separated">${esc((pf.keywords || []).join(", "))}</textarea>
        <button class="btn small" style="margin-top:6px" onclick="searchFromProfile()">⌕ Search all journals with these</button></div>
    </div>
    <h2 class="h4">How to judge relevance</h2><textarea class="in" id="meRules" aria-label="How to judge relevance">${esc(pf.relevance_rules || "")}</textarea>
    <div style="display:flex;gap:8px;margin-top:14px;flex-wrap:wrap">
      <button class="btn primary" onclick="saveProfile()">Save changes</button>
      <button class="btn" onclick="reapplyChecklist()">Re-read existing papers with this checklist</button>
      <span class="hint" style="align-self:center">New papers are read with the checklist automatically.</span></div>
  </div>`;
}
function addClRow() {
  const tr = document.createElement("tr");
  tr.innerHTML = `<td><select class="in" aria-label="Priority, new item"><option>high</option><option selected>medium</option><option>low</option></select></td>
    <td><input class="in" aria-label="New item"></td><td><textarea class="in" aria-label="What to look for, new item"></textarea></td><td><textarea class="in" aria-label="Why it matters, new item"></textarea></td>
    <td><button class="btn small ghost" aria-label="Remove new item" onclick="this.closest('tr').remove()">✕</button></td>`;
  $("#meCl").appendChild(tr);
}
function readProfile() {
  const split = s => s.split(",").map(x => x.trim()).filter(Boolean);
  const checklist = [...document.querySelectorAll("#meCl tr")].slice(1).map(tr => {
    const f = tr.querySelectorAll("select, input, textarea");
    return {priority: f[0].value, item: f[1].value.trim(), look_for: f[2].value.trim(), why: f[3].value.trim()};
  }).filter(c => c.item);
  return {focus: $("#meFocus").value.trim(), checklist, fields: split($("#meFields").value),
          keywords: split($("#meKw").value), relevance_rules: $("#meRules").value.trim()};
}
async function saveStudyText() { await api("/api/research", {method: "PUT", body: {study: $("#meStudy").value}}); ME_DRAFT = null; toast("Saved"); }
async function saveProfile() {
  await api("/api/research", {method: "PUT", body: {study: $("#meStudy").value, profile: readProfile()}});
  ME_DRAFT = null;
  toast("Checklist saved");
}
async function buildChecklist() {
  const study = $("#meStudy").value.trim();
  if (study.length < 40) return toast("Write a few sentences about your study first");
  try { await runJob("Building your checklist", api("/api/research/build", {method: "POST", body: {study}})); ME_DRAFT = null; if (view === "research") render(); } catch (e) {}
}
async function reapplyChecklist() {
  if (!confirm("Re-read every paper in all watches with this checklist? This uses API credits (one call per paper).")) return;
  await saveProfile();
  runJob("Re-reading papers", api("/api/research/reapply", {method: "POST"})).then(() => toast("All papers re-read")).catch(() => {});
}
function searchFromProfile() {
  SR.query = readProfile().keywords.slice(0, 3).join(" ");
  showView("search");
}

// ================================================================ search all journals
const SR = {query: "", data: null, picked: new Set()};
async function renderSearch() {
  const [last, me] = await Promise.all([api("/api/search/last"), api("/api/research")]);
  if (last && last.items && !SR.data) SR.data = last;
  const s = await api("/api/settings"), yNow = new Date().getFullYear(), d = SR.data || {};
  const kw = ((me.profile || {}).keywords || []);
  if (!SR.query) SR.query = d.query || kw.slice(0, 3).join(" ");
  $("#main").innerHTML = `
    <div class="head"><div><h1>Search all journals</h1>
      <div class="sub">Topic search across all journals (OpenAlex), scored against your research and weighted toward recent studies and Q1 journals.</div></div></div>
    <div class="panel" style="padding:14px 16px;margin-top:16px">
      <div class="row" style="align-items:flex-end;flex-wrap:wrap">
        <div style="flex:3;min-width:260px"><label class="f" style="margin-top:0">Search for</label><input class="in" id="srQ" value="${esc(SR.query)}" placeholder="your topic in a few words, e.g. fatigue of composite laminates"></div>
        <div style="flex:1;min-width:90px"><label class="f" style="margin-top:0">From year</label><input class="in" id="srYF" inputmode="numeric" maxlength="4" value="${d.year_from || yNow - 10}"></div>
        <div style="flex:1;min-width:90px"><label class="f" style="margin-top:0">To year</label><input class="in" id="srYT" inputmode="numeric" maxlength="4" value="${d.year_to || yNow}"></div>
        <div style="flex:none"><button class="btn primary" onclick="runSearch()">Search</button></div>
      </div>
      ${kw.length ? `<div class="chips">${kw.map(k => `<span class="chip" style="cursor:pointer" onclick="srQ.value='${esc(k).replace(/'/g, "\\'")}'">${esc(k)}</span>`).join("")}</div>` : ""}
      <div class="ctl" style="margin:12px 0 0">
        <label><input type="checkbox" id="srQ1" ${d.q1_only ? "checked" : ""}> Q1 journals only</label>
        <label><input type="checkbox" id="srScore" checked> Score relevance with AI ${me.profile ? "against my research" : ""} <span class="hint">(without AI, your search words decide)</span></label>
        <span>Weight on recent: <b id="srWRv">${d.w_recency ?? s.weight_recency}</b>%</span>
        <input type="range" id="srWR" aria-label="Weight on recent studies, percent" min="0" max="60" value="${d.w_recency ?? s.weight_recency}" oninput="srWRv.textContent=this.value;rerank()">
        <span>on Q1: <b id="srWQv">${d.w_q1 ?? s.weight_q1}</b>%</span>
        <input type="range" id="srWQ" aria-label="Weight on Q1 journals, percent" min="0" max="60" value="${d.w_q1 ?? s.weight_q1}" oninput="srWQv.textContent=this.value;rerank()">
      </div>
    </div>
    <div id="srRes" style="margin-top:14px"></div>
    <div class="selbar" id="srBar"></div>`;
  drawResults();
}

function rerank() {
  const d = SR.data;
  if (!d) return;
  const wr = +$("#srWR").value / 100, wq = +$("#srWQ").value / 100, span = Math.max(1, d.year_to - d.year_from);
  d.items.forEach(it => {
    it.recency = Math.min(1, Math.max(0, ((it.year || d.year_from) - d.year_from) / span));
    it.final = Math.round(1000 * ((1 - wr - wq) * it.rel / 10 + wr * it.recency + wq * it.qscore)) / 10;
  });
  d.items.sort((a, b) => b.final - a.final);
  drawResults();
}

function drawResults() {
  const box = $("#srRes"), d = SR.data;
  if (!box) return;
  if (!d || !d.items) { box.innerHTML = `<div class="empty">Type a topic and years, then Search.</div>`; return; }
  const key = it => it.doi || it.openalex_id;
  box.innerHTML = `<div class="hint" style="margin-bottom:8px">${d.items.length} results for “${esc(d.query)}”, ${d.year_from}–${d.year_to}${d.q1_only ? ", Q1 only" : ""} · searched ${esc(d.date)}
      ${d.quartiles_loaded ? "" : ` · <span style="color:var(--warn)">journal quartiles not loaded — add them in Settings for Q1 ranking</span>`}
      <button class="btn small" style="margin-left:8px" onclick="exportSearchList(false)" title="A CSV with each paper's DOI and download links. On the institute computer: Import → Download papers from a list.">Download list (CSV) of all ${d.items.length}</button></div>` +
    d.items.map(it => `<div class="card sr ${SR.picked.has(key(it)) ? "picked" : ""}">
      <div class="card-top">
        <input type="checkbox" class="sel" aria-label="Select: ${esc(it.title)}" ${SR.picked.has(key(it)) ? "checked" : ""} ${it.in_library ? "disabled title='Already in your library'" : ""} onchange="pickResult('${esc(key(it))}', this.checked)">
        <div class="score ${it.final >= 70 ? "hi" : it.final >= 45 ? "mid" : ""}" role="img" aria-label="Overall score ${Math.round(it.final)} out of 100" title="Overall score out of 100: relevance, recency and journal quartile">${Math.round(it.final)}</div>
        <div style="flex:1;min-width:0">
          <h2 class="title"><button class="title-btn" aria-expanded="false" onclick="const c=this.closest('.card');c.classList.toggle('open');this.setAttribute('aria-expanded',c.classList.contains('open'))">${esc(it.title)}</button></h2>
          <div class="meta">${esc((it.authors || []).slice(0, 3).join(", "))}${(it.authors || []).length > 3 ? " et al." : ""} · ${it.year || ""} · ${esc(it.journal)}</div>
          <div style="margin-top:6px">${it.quartile ? `<span class="pill q${it.quartile === "Q1" ? "1" : ""}">${it.quartile}</span>` : ""}
            <span class="pill wait">relevance ${it.rel.toFixed(1)}/10 (${esc(it.rel_source)})</span><span class="pill wait">cited ${it.cited_by}×</span>
            ${it.in_library ? `<span class="pill full">in library</span>` : ""}
            ${it.doi ? `<a class="hint" href="https://doi.org/${esc(it.doi)}" target="_blank">doi ↗</a>` : ""}</div>
        </div></div>
      <div class="details"><p class="summary">${esc(it.abstract || "No abstract available.")}</p></div>
    </div>`).join("");
  updateSrBar();
}
function pickResult(k, on) { on ? SR.picked.add(k) : SR.picked.delete(k); updateSrBar(); }
function updateSrBar() {
  const bar = $("#srBar");
  if (!bar) return;
  bar.classList.toggle("show", SR.picked.size > 0);
  bar.innerHTML = `<span>${SR.picked.size} selected</span>
    <select id="srW" aria-label="Watch to add the papers to" style="background:rgba(255,255,255,.12);color:inherit;border:0;border-radius:7px;padding:6px">
      ${watches.map(w => `<option value="${w.id}" style="color:#000">${esc(w.name)}</option>`).join("")}</select>
    <button onclick="addPicked()">Add, download &amp; read</button><button onclick="exportSearchList(true)" title="Download these on another computer">Download list (CSV)</button><button onclick="SR.picked.clear();drawResults()">Clear</button>`;
}
async function exportSearchList(selectedOnly) {
  const dois = selectedOnly ? [...SR.picked].filter(k => k.startsWith("10.")) : [];
  const r = await fetch("/api/search/download-list.csv", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({dois})});
  if (!r.ok) return toast("Could not make the list");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(await r.blob());
  a.download = (r.headers.get("Content-Disposition") || "").match(/filename="([^"]+)"/)?.[1] || "Download list.csv";
  document.body.appendChild(a); a.click(); a.remove();
  toast("Download list saved (in your Downloads folder). On the institute computer: Import → Download papers from a list.", 8000);
}
async function runSearch() {
  SR.query = $("#srQ").value.trim();
  const body = {query: SR.query, year_from: $("#srYF").value, year_to: $("#srYT").value, q1_only: $("#srQ1").checked,
                score: $("#srScore").checked, w_recency: +$("#srWR").value, w_q1: +$("#srWQ").value};
  if (!body.query) return toast("Type what to search for");
  if (!/^\d{4}$/.test(body.year_from) || !/^\d{4}$/.test(body.year_to)) return toast("Years must be 4 digits");
  try {
    await runJob("Searching", api("/api/search", {method: "POST", body}));
    SR.data = await api("/api/search/last"); SR.picked.clear();
    if (view === "search") render();
  } catch (e) {}
}
async function addPicked() {
  if (!watches.length) return toast("Create a watch first — added papers go into a watch");
  const r = await api("/api/search/add", {method: "POST", body: {keys: [...SR.picked], watch_id: +$("#srW").value}});
  toast(`${r.added} papers added — downloading and reading.` + (r.added > 10 && r.plan ? " " + r.plan : ""), r.added > 10 ? 12000 : 4000);
  SR.data.items.forEach(it => { if (SR.picked.has(it.doi || it.openalex_id)) it.in_library = true; });
  SR.picked.clear();
  if (r.job) runJob("Reading added papers", Promise.resolve({job: r.job})).then(() => { SR.data = null; loadWatches(); if (view === "search") render(); }).catch(() => {});
  drawResults();
}

// ================================================================ accessibility + ease of use
const TAB_HELP = {
  all: "Every relevant paper in this view",
  unread: "Papers you haven't opened yet",
  starred: "Papers you starred",
  nopdf: "Papers the app couldn't download — get the list with links, and drop the PDFs in the inbox",
  filtered: "Papers judged off-topic during screening — check nothing important was dropped",
};

// Tie every visible label to its field, and name any field that still has no label.
let _lblN = 0;
function a11yFix(root = document) {
  root.querySelectorAll("label.f:not([for])").forEach(l => {
    if (l.querySelector("input,select,textarea")) return;
    const sib = l.nextElementSibling;
    const ctl = !sib ? null : sib.matches("input,select,textarea") ? sib : sib.querySelector("input:not([type=hidden]):not([type=file]),select,textarea");
    if (ctl) { if (!ctl.id) ctl.id = "fld" + (++_lblN); l.htmlFor = ctl.id; }
  });
  root.querySelectorAll("input:not([type=hidden]):not([type=file]),select,textarea").forEach(c => {
    if ((c.labels && c.labels.length) || c.getAttribute("aria-label") || c.getAttribute("aria-labelledby")) return;
    const name = c.placeholder || c.title;
    if (name) c.setAttribute("aria-label", name.replace(/\s*\(\s*\/\s*\)\s*$/, ""));
  });
  root.querySelectorAll("dialog:not([aria-labelledby])").forEach(d => {
    const h = d.querySelector(".dlg-h");
    if (h) { if (!h.id) h.id = "dlgh" + (++_lblN); d.setAttribute("aria-labelledby", h.id); }
  });
}
let _a11yT = 0;
new MutationObserver(() => { clearTimeout(_a11yT); _a11yT = setTimeout(a11yFix, 30); })
  .observe(document.documentElement, {childList: true, subtree: true});

// Mobile menu
function openNav(on) {
  $("#sidenav").classList.toggle("open", on);
  $("#scrim").classList.toggle("show", on);
  $("#menuBtn").setAttribute("aria-expanded", on);
  if (on) $("#sidenav .navitem")?.focus(); else if (matchMedia("(max-width:820px)").matches) $("#menuBtn").focus();
}
document.addEventListener("click", e => {
  if (e.target.closest("#sidenav .navitem") && matchMedia("(max-width:820px)").matches) openNav(false);
});

// Text size (remembered on this computer)
const SIZES = [0.9, 1, 1.1, 1.25, 1.4];
let sizeIdx = 1;
try { sizeIdx = +(localStorage.getItem("pw_size") ?? 1); } catch (e) {}
function textSize(step) {
  sizeIdx = step === 0 ? 1 : Math.min(SIZES.length - 1, Math.max(0, sizeIdx + step));
  document.documentElement.style.zoom = SIZES[sizeIdx];
  try { localStorage.setItem("pw_size", sizeIdx); } catch (e) {}
  if (step !== undefined) toast(`Text size ${Math.round(SIZES[sizeIdx] * 100)}%`);
}
document.documentElement.style.zoom = SIZES[sizeIdx] || 1;

// Keyboard: "/" jumps to search, Escape closes menus
document.addEventListener("keydown", e => {
  const typing = e.target.closest("input,textarea,select,[contenteditable]");
  if (e.key === "/" && !typing) {
    const box = $("#q") || $("#srQ");
    if (box) { e.preventDefault(); box.focus(); }
  }
  if (e.key === "Escape") {
    document.querySelectorAll(".menu-pop.show").forEach(m => { m.classList.remove("show"); m.previousElementSibling?.setAttribute("aria-expanded", "false"); m.previousElementSibling?.focus(); });
    if ($("#sidenav")?.classList.contains("open")) openNav(false);
  }
});

// Getting started: shows what is left to set up, with a button for each step
async function setupSteps() {
  const [s, me, qs] = await Promise.all([api("/api/settings"), api("/api/research"), api("/api/quartiles")]);
  const hasKey = s.backend === "anthropic" ? !!s.anthropic_api_key : s.backend === "ollama" ? !!s.ollama_model : true;
  const sy = await api("/api/sync/status");
  if (s.role === "downloader") return [
    {done: !!s.email, t: "Add your email", d: "Needed to find PDFs. This computer finds and downloads; no AI is used here.", b: "Open Settings", go: "openSettings()"},
    {done: watches.length > 0, t: "Create a watch", d: "Pick the journals to follow, years and keywords (keywords stand in for AI screening here).", b: "New watch", go: "openWatchDlg()"},
    {done: watches.some(w => w.last_checked), t: "Run the first check", d: "Finds and downloads papers through your institute's access.", b: "Check now",
     go: watches.length ? `selectWatch(${watches[0].id});runNow(${watches[0].id})` : "openWatchDlg()"},
    {done: !!sy.last_sync, t: "Set a sync folder", d: "A USB drive or cloud folder shared with your AI computer.", b: "Open Settings", go: "openSettings()"},
  ];
  if (s.role === "reader") return [
    {done: hasKey, t: "Set up the AI model", d: "Choose Ollama and a model in Settings (free, runs on this computer).", b: "Open Settings", go: "openSettings()"},
    {done: !!sy.last_sync, t: "Sync with the institute computer", d: "Set the same sync folder as on the institute computer; papers and PDFs arrive here.", b: "Open Settings", go: "openSettings()"},
    {done: !!(me.profile && me.profile.checklist), t: "Describe your research", d: "The agent builds a checklist of what to look for in every paper.", b: "My research", go: "showView('research')"},
    {done: watches.some(w => (w.count || 0) > 0), t: "Read the papers", d: "Screens and reads everything that arrived — or let it happen automatically after each sync.", b: "Read now", go: "processNow()"},
  ];
  return [
    {done: !!s.email && hasKey, t: "Add your email and an AI model", d: "Email finds PDFs; the AI model (free Ollama, or Claude) reads and summarises papers.", b: "Open Settings", go: "openSettings()"},
    {done: !!(me.profile && me.profile.checklist), t: "Describe your research", d: "The agent builds a checklist of what to look for in every paper.", b: "My research", go: "showView('research')"},
    {done: watches.length > 0, t: "Create a watch", d: "Pick the journals to follow and how often to check them.", b: "New watch", go: "openWatchDlg()"},
    {done: watches.some(w => w.last_checked), t: "Run the first check", d: "Finds, downloads and reads the papers. Later checks run on schedule.", b: "Check now",
     go: watches.length ? `selectWatch(${watches[0].id});runNow(${watches[0].id})` : "openWatchDlg()"},
    {done: qs.loaded, t: "Load journal rankings (optional)", d: "Shows Q1–Q4 badges and favours Q1 journals in rankings.", b: "Open Settings", go: "openSettings()", optional: true},
  ];
}
async function injectSetup() {
  try { if (localStorage.getItem("pw_setup_hidden") === "1" && watches.length) return; } catch (e) {}
  const main = $("#main");
  if (!main || view !== "library" || current !== "all") return;
  const steps = await setupSteps();
  const need = steps.filter(x => !x.optional), left = need.filter(x => !x.done).length;
  if (!left && watches.length && steps.every(x => x.done)) return;
  const box = document.createElement("section");
  box.className = "panel setup";
  box.setAttribute("aria-labelledby", "setupH");
  box.innerHTML = `<div class="setup-h"><h2 id="setupH">Getting started</h2>
      <span class="hint">${need.length - left} of ${need.length} steps done</span>
      ${watches.length ? `<button class="btn small ghost" style="margin-left:auto" onclick="hideSetup(this)">Hide</button>` : ""}</div>
    <ol class="steps">${steps.map(x => `<li class="${x.done ? "done" : ""}">
      <span class="tick" aria-hidden="true">${x.done ? "✓" : ""}</span>
      <div class="grow"><b>${x.t}</b>${x.done ? '<span class="sr-only"> (done)</span>' : ""}<div class="hint">${x.d}</div></div>
      ${x.done ? "" : `<button class="btn small ${x === steps.find(y => !y.done) ? "primary" : ""}" onclick="${x.go}">${x.b}</button>`}</li>`).join("")}</ol>`;
  const old = main.querySelector(".setup");
  if (old) old.replaceWith(box); else main.insertBefore(box, main.querySelector(".toolbar") || main.firstChild.nextSibling);
}
function hideSetup(btn) {
  try { localStorage.setItem("pw_setup_hidden", "1"); } catch (e) {}
  btn.closest(".setup").remove();
}


// ================================================================ desktop app (window + tray)
let DESKTOP = false, PICKER = false;
fetch("/api/desktop").then(r => r.ok ? r.json() : null).then(d => {
  DESKTOP = !!(d && d.desktop); PICKER = !!(d && d.picker);
  document.documentElement.classList.toggle("desktop", DESKTOP);
  document.documentElement.classList.toggle("nativewin", PICKER);    // native "Choose folder…" available
  window.DESK_INFO = d || {};
}).catch(() => {});
function showWindowHint() {
  const h = $("#windowHint"), d = window.DESK_INFO || {};
  if (!h || !d.desktop) return;
  if (!h.dataset.base) h.dataset.base = h.innerHTML;
  const now = d.window === "webview" ? "Paper Watch's own window" : d.window === "app" ? "an Edge/Chrome app window" : "";
  h.innerHTML = h.dataset.base + (now ? ` Now using: <b>${now}</b>.` : "") +
    (d.own_window_possible === false ? ` <span style="color:var(--warn)">The WebView2 component or the window library is missing on this
      computer, so the Edge/Chrome window is used. Run “Paper Watch - troubleshoot” from the Start menu for details.</span>` : "");
}
// In the desktop app, PDFs open in the computer's own PDF viewer.
document.addEventListener("click", async e => {
  const a = e.target.closest('a[href^="/pdf/"]');
  if (!a || !DESKTOP) return;
  e.preventDefault();
  const r = await fetch("/api/desktop/open_pdf/" + a.getAttribute("href").split("/")[2], {method: "POST"});
  if (!r.ok) toast("PDF not found on disk");
});
async function openPdfFolder() {
  const r = await api("/api/desktop/open_folder", {method: "POST"});
  toast("Opened " + r.folder);
}


// ================================================================ import a folder of PDFs
const IMP = {folder: "", recursive: true, llm: true, data: null, sel: new Set(), uploading: false};
const IMP_STATUS = {
  identified: ["full", "Identified"], partial: ["abs", "From first page"], unidentified: ["abs", "Not identified"],
  no_text: ["none", "Scanned image"], attach: ["full", "Adds a missing PDF"], duplicate: ["wait", "Already have it"],
  error: ["none", "Can't open"]};
const IMP_OK = ["identified", "partial", "unidentified", "no_text", "attach"];

async function renderImport() {
  if (!IMP.data) {
    const last = await api("/api/import/last");
    if (last && last.items) { IMP.data = last; IMP.folder = IMP.folder || last.folder; IMP.sel = new Set(last.items.filter(x => IMP_OK.includes(x.status)).map(x => x.hash)); }
  }
  $("#main").innerHTML = `
    <div class="head"><div><h1>Import my PDFs</h1>
      <div class="sub">Bring a folder of papers you already have into Paper Watch. Each PDF is identified (title, authors, journal, year),
      filed in your PDF library, read against your checklist, and linked into the citation map — just like downloaded papers.</div></div></div>
    <section class="panel imp" aria-labelledby="dlH">
      <h2 class="imp-h" id="dlH">Download papers from a list (CSV)</h2>
      <div class="hint" style="margin-bottom:8px">Found papers on a computer without journal access? Use the <b>Download list (CSV)</b> it made
        (from a watch's ⋯ menu or from Search all journals) here, on the institute computer: the papers are added and downloaded through
        the institute's access. DOI lists exported from Scopus, Web of Science or Zotero work too.</div>
      <label class="btn">Choose the CSV file…<input type="file" accept=".csv,text/csv" hidden onchange="dlPreview(this)"></label>
      <div id="dlBox"></div>
    </section>
    <h2 class="imp-h" style="margin:22px 0 4px">Or import a folder of PDFs you already have</h2>
    <section class="panel imp" aria-labelledby="impH1">
      <h2 class="imp-h" id="impH1"><span class="num" aria-hidden="true">1</span> Choose the folder</h2>
      <div class="row" style="align-items:center;flex-wrap:wrap">
        <input class="in" id="impFolder" style="flex:3;min-width:240px" aria-label="Folder with your PDFs" placeholder="Folder path, e.g. D:\\Papers\\My topic" value="${esc(IMP.folder)}">
        <button class="btn win-only" style="flex:none" onclick="pickFolder()">Choose folder…</button>
        <label class="btn web-only" style="flex:none">Upload a folder<input type="file" webkitdirectory multiple hidden onchange="uploadFolder(this)"></label>
      </div>
      <div class="ctl" style="margin:10px 0 0">
        <label><input type="checkbox" id="impRec" ${IMP.recursive ? "checked" : ""}> Include sub-folders</label>
        <label><input type="checkbox" id="impLlm" ${IMP.llm ? "checked" : ""}> If a PDF has no DOI, let the model read its first page to identify it</label>
      </div>
      <div style="display:flex;gap:10px;align-items:center;margin-top:12px">
        <button class="btn primary" onclick="scanFolder()">Find and identify PDFs</button>
        <span class="hint" id="impUp">Nothing changes in your library until you press Import. Your original files are never modified.</span>
      </div>
    </section>
    <div id="impRes"></div>`;
  drawImport();
}

// ---------------------------------------------------------------- download lists
function dlistDlg(wid) {
  const w = watches.find(x => x.id === wid);
  dlg("dlistDlg", `<form method="dialog" onsubmit="return false"><div class="dlg-h">Download list (CSV)</div><div class="dlg-b">
    <p>A spreadsheet of the papers in <b>${esc(w.name)}</b> with each one's DOI, title, authors, journal, year, relevance, the keywords it
      matched, its DOI link, likely direct PDF links (open-access copies first) and its abstract.</p>
    <p>Take it to a computer with journal access (the institute), open Paper Watch there, and use
      <b>Import → Download papers from a list</b>: the papers are downloaded and filed for you. It also opens in Excel.</p>
  </div><div class="dlg-f">
    <a class="btn" href="/api/watches/${wid}/download-list.csv?which=all" onclick="this.closest('dialog').close()">All relevant papers</a>
    <a class="btn primary" href="/api/watches/${wid}/download-list.csv" onclick="this.closest('dialog').close()">Papers without a PDF</a>
  </div></form>`, "min(600px,95vw)");
}
let DL = null;
async function dlPreview(input) {
  const f = input.files[0];
  if (!f) return;
  const fd = new FormData(); fd.append("file", f);
  const r = await fetch("/api/dlist/preview", {method: "POST", body: fd}).then(r => r.json());
  input.value = "";
  if (!r.ok) { $("#dlBox").innerHTML = `<div class="warn">${esc(r.msg)}</div>`; return; }
  DL = r;
  const reader = ROLE === "reader";
  $("#dlBox").innerHTML = `
    <div style="margin-top:12px"><b>${r.count}</b> papers in the list${r.have_pdf ? ` · ${r.have_pdf} already have a PDF here` : ""}${r.with_links ? ` · ${r.with_links} with PDF links` : ""}</div>
    <ul class="hint" style="margin:6px 0 10px">${r.sample.map(s => `<li>${esc(s.title)}${s.year ? ` (${esc(s.year)})` : ""}</li>`).join("")}${r.count > r.sample.length ? `<li>… and ${r.count - r.sample.length} more</li>` : ""}</ul>
    <div class="row" style="align-items:flex-end">
      <div><label class="f" for="dlWatch">Add them to</label>
        <select class="in" id="dlWatch" onchange="$('#dlNameBox').style.display = this.value ? 'none' : ''">
          <option value="">A new watch</option>${watches.map(w => `<option value="${w.id}">${esc(w.name)}</option>`).join("")}</select></div>
      <div id="dlNameBox"><label class="f" for="dlName">Its name</label><input class="in" id="dlName" value="${esc(r.name)}"></div></div>
    <label class="f" style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="dlNow" ${reader ? "disabled" : "checked"}>
      Download them now through this computer's journal access</label>
    ${reader ? `<div class="hint">This computer is set to <b>Reading only</b>, so it doesn't download. Use the list on the institute computer.</div>` : ""}
    <div class="hint"><b>Safe downloading:</b> ${esc(r.plan || "")} Papers that can't be downloaded are added to the manual-download list.
      You can change these limits in Settings → Safe downloading.</div>
    <div style="display:flex;gap:8px;margin-top:10px"><button class="btn primary" onclick="dlImport()">Add${reader ? "" : " and download"}</button>
      <button class="btn" id="dlStop" style="display:none" onclick="api('/api/dlist/stop', {method: 'POST'}); this.disabled = true; this.textContent = 'Stopping…'">Stop downloading</button></div>`;
}
async function dlImport() {
  const body = {watch_id: $("#dlWatch").value || null, name: $("#dlName").value.trim(), download: $("#dlNow").checked};
  $("#dlStop").style.display = body.download ? "" : "none";
  try {
    const r = await runJob("Downloading papers from the list", api("/api/dlist/import", {method: "POST", body}));
    const msg = `${r.added} papers added` + (body.download ? ` · ${r.downloaded} downloaded` + (r.failed ? ` · ${r.failed} couldn't be downloaded (see Needs PDF)` : "") + (r.held ? ` · ${r.held} held back for later (${(r.held_why || []).join("; ")}). Import the same list again later, or click Check now on the watch, to get them` : "") + (r.stopped ? " · stopped" : "") : "");
    $("#dlBox").innerHTML = `<div class="rel" style="margin-top:12px">${msg}. <button class="btn small" onclick="selectWatch(${r.watch_id})">Open the watch</button></div>`;
    toast(msg, 8000);
    loadWatches();
  } catch (e) { toast("The list could not be imported"); $("#dlStop").style.display = "none"; }
}

function drawImport() {
  const box = $("#impRes"), d = IMP.data;
  if (!box) return;
  if (!d || !d.items) { box.innerHTML = ""; return; }
  const c = d.counts || {}, uploaded = /import_uploads/.test(d.folder || "");
  const pill = s => `<span class="pill ${IMP_STATUS[s][0]}">${IMP_STATUS[s][1]}</span>`;
  const n = IMP.sel.size;
  box.innerHTML = `
    <section class="panel imp" aria-labelledby="impH2">
      <h2 class="imp-h" id="impH2"><span class="num" aria-hidden="true">2</span> Check what was found</h2>
      <div class="hint" style="margin-bottom:8px">${d.items.length} PDFs in ${esc(uploaded ? "the uploaded folder" : d.folder)}${d.recursive ? " (with sub-folders)" : ""}</div>
      <div class="chips">${Object.keys(IMP_STATUS).filter(k => c[k]).map(k => `${pill(k)}<span class="hint" style="margin-right:10px">${c[k]}</span>`).join("")}</div>
      <div style="display:flex;gap:8px;margin:10px 0">
        <button class="btn small" onclick="impSelect(true)">Select all importable</button>
        <button class="btn small" onclick="impSelect(false)">Select none</button></div>
      <div class="imptable" role="table" aria-label="PDFs found">
        ${d.items.map(x => {
          const ok = IMP_OK.includes(x.status) && x.hash;
          const who = (x.authors || []).slice(0, 3).join(", ") + ((x.authors || []).length > 3 ? " et al." : "");
          return `<div class="improw ${ok ? "" : "off"}" role="row">
            <input type="checkbox" class="sel" ${ok ? "" : "disabled"} ${IMP.sel.has(x.hash) ? "checked" : ""} aria-label="Import ${esc(x.title || x.name)}" onchange="impToggle('${x.hash}', this.checked)">
            <div style="flex:1;min-width:0"><div class="t">${esc(x.title || x.name)}</div>
              <div class="m">${[who, x.year, x.journal].filter(Boolean).map(esc).join(" · ") || "&nbsp;"}</div>
              <div class="m">${pill(x.status)} ${esc(x.how || "")}${x.doi ? ` · doi ${esc(x.doi)}` : ""} · <span title="${esc(x.file)}">📄 ${esc(x.rel || x.name)}</span></div></div>
          </div>`; }).join("")}
      </div>
    </section>
    <section class="panel imp" aria-labelledby="impH3">
      <h2 class="imp-h" id="impH3"><span class="num" aria-hidden="true">3</span> Import</h2>
      <div class="row" style="flex-wrap:wrap">
        <div style="min-width:220px"><label class="f" for="impW">Add the papers to</label>
          <select class="in" id="impW" onchange="$('#impNewBox').style.display = this.value === 'new' ? '' : 'none'">
            <option value="new">A new collection…</option>${watches.map(w => `<option value="${w.id}">${esc(w.name)}</option>`).join("")}</select></div>
        <div id="impNewBox" style="min-width:220px"><label class="f" for="impNew">Collection name</label>
          <input class="in" id="impNew" value="My collected papers"></div>
      </div>
      <fieldset class="opt"><legend class="f">Where to keep the PDFs</legend>
        <label><input type="radio" name="impMode" value="copy" checked> Copy them into my PDF library with readable names <span class="hint">(originals stay untouched — recommended)</span></label>
        ${uploaded ? "" : `<label><input type="radio" name="impMode" value="keep"> Leave them where they are <span class="hint">(don't move or rename; the app just points to them)</span></label>`}
      </fieldset>
      <label class="f" style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="impRead" checked> Read each paper against my research checklist now
        <span class="hint">(one API call per paper — ${n} selected)</span></label>
      ${uploaded ? "" : `<label class="f" style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="impFollow"> Keep watching this folder
        <span class="hint">— PDFs you add to it later are imported automatically at each daily check</span></label>`}
      <button class="btn primary" style="margin-top:14px" ${n ? "" : "disabled"} onclick="runImport()">Import ${n} paper${n === 1 ? "" : "s"}</button>
    </section>`;
}
function impToggle(h, on) { on ? IMP.sel.add(h) : IMP.sel.delete(h); drawImport(); }
function impSelect(all) {
  IMP.sel = new Set(all ? IMP.data.items.filter(x => IMP_OK.includes(x.status)).map(x => x.hash) : []);
  drawImport();
}
async function pickFolder() {
  let folder = "";
  if (window.pywebview && window.pywebview.api) folder = await window.pywebview.api.pick_folder();
  else if (PICKER) folder = (await api("/api/desktop/pick_folder", {method: "POST"})).folder;
  else return toast("Type or paste the folder path");
  if (folder) { $("#impFolder").value = folder; IMP.folder = folder; }
}
// The native folder dialog exists only inside the desktop window (not in a browser tab).
window.addEventListener("pywebviewready", () => document.documentElement.classList.add("nativewin"));
async function scanFolder(folder) {
  IMP.folder = folder || $("#impFolder").value.trim();
  IMP.recursive = $("#impRec").checked; IMP.llm = $("#impLlm").checked;
  if (!IMP.folder) return toast("Type or choose a folder first");
  try {
    await runJob("Identifying PDFs", api("/api/import/scan", {method: "POST", body: {folder: IMP.folder, recursive: IMP.recursive, use_llm: IMP.llm}}));
    IMP.data = null; IMP.sel = new Set();
    if (view === "import") render();
  } catch (e) {}
}
async function uploadFolder(input) {
  const files = [...input.files].filter(f => /\.pdf$/i.test(f.name));
  if (!files.length) return toast("No PDFs in that folder");
  const batch = "b" + Date.now(), status = $("#impUp");
  let folder = "", done = 0;
  for (let i = 0; i < files.length; i += 6) {
    const fd = new FormData();
    files.slice(i, i + 6).forEach(f => { fd.append("files", f); fd.append("paths", f.webkitRelativePath || f.name); });
    const r = await fetch(`/api/import/upload?batch=${batch}`, {method: "POST", body: fd}).then(r => r.json());
    folder = r.folder; done += r.saved;
    status.textContent = `Uploading… ${done} of ${files.length} PDFs`;
  }
  status.textContent = `${done} PDFs uploaded.`;
  $("#impFolder").value = "";
  scanFolder(folder);
}
async function runImport() {
  const sel = $("#impW").value, body = {
    hashes: [...IMP.sel], mode: (document.querySelector("input[name=impMode]:checked") || {}).value || "copy",
    read: $("#impRead").checked, watch_folder: !!($("#impFollow") && $("#impFollow").checked)};
  if (sel === "new") { body.new_name = $("#impNew").value.trim() || "My collected papers"; } else body.watch_id = +sel;
  try {
    const r = await api("/api/import/run", {method: "POST", body});
    const res = await runJob(`Importing ${IMP.sel.size} papers`, Promise.resolve({job: r.job}));
    toast(`${res.added} papers imported` + (res.attached ? `, ${res.attached} missing PDF${res.attached > 1 ? "s" : ""} added` : ""));
    IMP.data = null; IMP.sel = new Set();
    selectWatch(r.watch_id);
  } catch (e) {}
}


// ================================================================ two computers: roles, sync, Ollama
const ROLE_LABEL = {all: "", downloader: "Institute mode — finds & downloads", reader: "AI mode — reads & writes"};
let AI_SET = false;                        // an AI model is configured on this computer
async function refreshRole() {
  try {
    const st = await api("/api/sync/status");
    const hadAi = AI_SET; AI_SET = !!st.ai_set;
    if (hadAi !== AI_SET && view === "library" && typeof loadPapers === "function") loadPapers();
    const changed = ROLE !== (st.role || "all");
    ROLE = st.role || "all";
    let box = $("#roleBox");
    if (!box) { box = document.createElement("div"); box.id = "roleBox"; $(".side-foot").prepend(box); }
    box.innerHTML = (ROLE_LABEL[ROLE] ? `<div class="rolebadge ${ROLE}">${ROLE_LABEL[ROLE]}</div>` : "") +
      (st.folder ? `<button class="btn small" style="width:100%;justify-content:center;margin:6px 0 2px" onclick="syncNow()">⇅ Sync now</button>
        <div class="hint" style="padding:0 4px">${st.available ? (st.last_sync ? "Last sync " + fmt(st.last_sync) : "Not synced yet") : "Sync folder not available"}</div>` : "");
    if (changed) render();
  } catch (e) {}
}
window.addEventListener("DOMContentLoaded", refreshRole);
setInterval(refreshRole, 60000);

async function syncNow() {
  try {
    const r = await runJob("Syncing", api("/api/sync", {method: "POST"}));
    const bits = [r.papers_new && `${r.papers_new} new papers`, r.pdfs_in && `${r.pdfs_in} PDFs received`,
                  r.papers_updated && `${r.papers_updated} updated`, r.papers_out && `${r.papers_out} sent`, r.read && `${r.read} read`].filter(Boolean);
    toast("Synced" + (bits.length ? ": " + bits.join(", ") : " — nothing new"), 5000);
    refreshRole(); render();
  } catch (e) {}
}
async function processNow() {
  try {
    const r = await runJob("Reading new papers", api("/api/process", {method: "POST", body: {}}));
    toast(`${r.read} papers read, ${r.screened} screened (${r.filtered} filtered out)`, 5000);
    render();
  } catch (e) {}
}
async function showSyncStatus() {
  const st = await api("/api/sync/status"), el = $("#syncStatus");
  if (!el) return;
  const ls = st.last_stats || {};
  el.textContent = !st.folder ? "No sync folder yet." : !st.available ? "Folder not found — plug in the drive / check the cloud folder."
    : st.last_sync ? `Last sync ${fmt(st.last_sync)} — ${ls.papers_new || 0} received, ${ls.papers_out || 0} sent` : "Not synced yet.";
}
async function pickSyncFolder() {
  const r = await api("/api/desktop/pick_folder", {method: "POST"});
  if (r.folder) $("#s_sync_folder").value = r.folder;
}

let OLL = {model: "", screen: "", write: ""};
function setModelOptions(models) {
  for (const [id, cur] of [["#s_ollama_model", OLL.model], ["#s_ollama_screen_model", OLL.screen], ["#s_ollama_write_model", OLL.write]]) {
    const el = $(id), names = models.map(m => m.name);
    if (cur && !names.includes(cur)) names.unshift(cur);
    el.innerHTML = (id.includes("screen") || id.includes("write") ? `<option value="">Same as reading model</option>` : (names.length ? "" : `<option value="">— click “Find models” —</option>`)) +
      names.map(n => { const m = models.find(x => x.name === n); return `<option value="${esc(n)}">${esc(n)}${m ? ` (${m.size_gb} GB)` : " (not found in Ollama)"}</option>`; }).join("");
    el.value = cur || "";
  }
}
async function loadOllamaModels(noisy) {
  OLL.model = $("#s_ollama_model").value || OLL.model; OLL.screen = $("#s_ollama_screen_model").value || OLL.screen;
  OLL.write = $("#s_ollama_write_model").value || OLL.write;
  const r = await api("/api/ollama/models?url=" + encodeURIComponent($("#s_ollama_url").value || ""));
  const st = $("#olStatus");
  if (!r.ok) { st.innerHTML = `<span style="color:var(--bad)">${esc(r.msg)}</span> — is Ollama running? Install it from ollama.com.`; setModelOptions([]); return; }
  setModelOptions(r.models);
  st.innerHTML = r.models.length ? `Ollama is running with ${r.models.length} model${r.models.length > 1 ? "s" : ""}.`
    : `Ollama is running but has no models yet — open a terminal and run <code>ollama pull qwen2.5:14b</code>, then click Find models.`;
  if (noisy) toast(r.models.length ? "Models found" : "No models yet");
}
async function testOllama() {
  const st = $("#olStatus"), model = $("#s_ollama_model").value;
  if (!model) return toast("Choose a model first");
  st.textContent = `Testing ${model}… (the first run loads the model into memory; this can take a minute)`;
  const r = await api("/api/ollama/test", {method: "POST", body: {url: $("#s_ollama_url").value, model, ctx: +$("#s_ollama_ctx").value}});
  st.innerHTML = r.ok ? `<span style="color:var(--good)">✓ ${esc(model)} answered in ${r.seconds} s.</span>`
                      : `<span style="color:var(--bad)">${esc(r.msg)}</span>`;
}


// One-click sync folder in Google Drive / OneDrive / Dropbox
async function showCloudFolders() {
  const box = $("#cloudPick");
  if (!box) return;
  let c = [];
  try { c = await api("/api/sync/candidates"); } catch (e) {}
  const cur = ($("#s_sync_folder").value || "").toLowerCase();
  box.innerHTML = c.length
    ? `<div class="hint" style="margin-bottom:6px">Found on this computer — one click sets it up:</div>` + c.map((x, i) => `
        <div class="cloudrow"><span class="cloudico" aria-hidden="true">${x.name.startsWith("Google") ? "▲" : x.name.startsWith("OneDrive") ? "☁" : "◆"}</span>
          <div style="flex:1;min-width:0"><b>${esc(x.name)}</b> <span class="hint">${esc(x.note || x.base)}</span>
            <div class="hint" style="word-break:break-all">${esc(x.folder)}${x.exists ? " — already exists" : ""}</div></div>
          ${cur === x.folder.toLowerCase() ? `<span class="pill full">In use</span>`
            : `<button class="btn small" onclick="useCloud(${i})">Use this</button>`}</div>`).join("")
    : `<div class="hint">No Google Drive found. Install <b>Google Drive for desktop</b> (google.com/drive/download), sign in with the same
       account on both computers, then <a href="#" onclick="showCloudFolders();return false">look again</a>. Or type a folder / USB drive path below.</div>`;
  CLOUD = c;
}
let CLOUD = [];
async function useCloud(i) {
  const r = await api("/api/sync/use", {method: "POST", body: {folder: CLOUD[i].folder}});
  if (!r.ok) return toast(r.msg);
  $("#s_sync_folder").value = r.folder;
  toast(`Sync folder: ${r.folder} — choose the same on your other computer`, 6000);
  showCloudFolders(); showSyncStatus(); refreshRole();
}


// ================================================================ phone access
let REMOTE = false;
fetch("/api/phone/me").then(r => r.ok ? r.json() : null).then(d => {
  REMOTE = !!(d && d.remote);
  document.documentElement.classList.toggle("remote", REMOTE);
  if (REMOTE && window.isSecureContext && "serviceWorker" in navigator)
    navigator.serviceWorker.register("/sw.js").catch(() => {});      // lets Android install it as an app
}).catch(() => {});

async function showPhone() {
  const box = $("#phoneInfo");
  if (!box) return;
  let st;
  try { st = await api("/api/phone/status"); } catch (e) { box.innerHTML = ""; return; }
  $("#phoneOn").checked = st.on;
  $("#pinState").textContent = st.pin_set ? "· set ✓ (type a new one to change it)" : "· not set yet";
  if (!st.on) { box.innerHTML = st.pin_set ? "" : `<div class="hint">Set a PIN first, then tick the box.</div>`; return; }
  if (st.error) { box.innerHTML = `<div class="warn">${esc(st.error)}</div>`; return; }
  const addrs = st.addresses || [];
  const first = addrs.find(a => a.kind !== "tailscale-https") || addrs[0];
  box.innerHTML = `
    <div class="phonegrid">
      <div class="qr" id="phoneQr" role="img" aria-label="QR code for the phone address"></div>
      <div class="grow">
        <div class="hint" style="margin-bottom:6px">Scan with the phone's camera, or type an address into Chrome on the phone:</div>
        ${addrs.length ? addrs.map((a, i) => `<label class="paddr"><input type="radio" name="paddr" value="${i}" ${a === first ? "checked" : ""}
            onchange="phoneQr('${esc(a.url)}')"><span><code>${esc(a.url)}</code><small>${esc(a.label)}</small></span></label>`).join("")
          : `<div class="warn">This PC doesn't seem to be on a network right now.</div>`}
      </div>
    </div>
    <ol class="mhow">
      <li>Open the address on the phone and enter the PIN.</li>
      <li>In Chrome's ⋮ menu, choose <b>Add to Home screen</b>. Paper Watch now has its own icon.</li>
      <li>The first time, Windows may ask whether Paper Watch may use the network: tick <b>Private</b> (and <b>Public</b> on the institute network), then Allow.</li>
    </ol>
    <div class="phonefix" id="phoneFix"></div>
    <details class="hint"><summary style="cursor:pointer">Use it away from this network (Tailscale)${st.tailscale_installed ? " ✓ installed" : ""}</summary>
      <ol class="mhow">
        <li>Install the free <b>Tailscale</b> app on this PC (tailscale.com/download) and on the phone (Play Store). Sign in to both with the same account.</li>
        <li>Reopen this panel: a <i>through Tailscale</i> address appears above. It works on mobile data, from anywhere.</li>
        <li>Optional, for a full-screen app: in a Command Prompt on this PC run <code>tailscale serve --bg ${st.port}</code> once, then use the <code>https://…ts.net</code> address.</li>
      </ol></details>
    <button class="btn small" style="margin-top:6px" onclick="phoneSignOut()">Sign out all phones</button>`;
  if (first) phoneQr(first.url);
  phoneFix(first);
}
async function phoneFix(first) {
  const box = $("#phoneFix");
  if (!box) return;
  const test = first ? first.url + "ping" : "";
  let fw = {};
  try { fw = await api("/api/phone/firewall"); } catch (e) {}
  const win = fw && "rule" in fw;
  const pub = (fw.profiles || []).filter(p => /public/i.test(p.category || ""));
  box.innerHTML = `
    <b>Phone shows nothing, or keeps loading?</b>
    <ol class="mhow">
      ${win ? (fw.rule
        ? `<li>Windows Firewall: <span class="okc">✓ Paper Watch is allowed</span>.</li>`
        : `<li><b>Windows Firewall is probably blocking it.</b> Click <button type="button" class="btn small" onclick="phoneAllowFw()">Allow through Windows Firewall</button>
             and answer <b>Yes</b> in the Windows prompt (it needs an administrator password once).</li>`) : ""}
      ${pub.length ? `<li>This PC treats the network <b>${esc(pub.map(p => p.name).join(", "))}</b> as <b>Public</b>. That is fine once the firewall
             rule above is added; otherwise set it to Private: Windows <b>Settings › Network &amp; internet › Wi-Fi › ${esc(pub[0].name)}</b> › <b>Private network</b>.</li>` : ""}
      <li>Test the connection: on the phone, open <code>${esc(test)}</code>. If it says <i>Paper Watch is reachable</i>, the network is fine:
          open the main address and enter the PIN.</li>
      <li>The phone must be on the <b>same Wi-Fi</b> as this PC, with <b>mobile data off</b> while you test. A phone on mobile data cannot see the PC
          (use Tailscale for that).</li>
      <li>If the test page never loads, try the other addresses listed above, if any. Institute and hotel Wi-Fi often stop devices from
          seeing each other (“client isolation”); then use Tailscale below, or the PC's mobile hotspot.</li>
    </ol>`;
}
async function phoneAllowFw() {
  toast("Windows will ask for permission…", 4000);
  try { const r = await api("/api/phone/firewall", {method: "POST"}); toast(r.msg, 7000); }
  catch (e) { toast("Could not change the firewall", 5000); }
  showPhone();
}
async function phoneQr(url) {
  const r = await fetch("/api/phone/qr?u=" + encodeURIComponent(url));
  $("#phoneQr").innerHTML = r.ok ? await r.text() : "";
}
async function setPhonePin() {
  const pin = $("#phonePin").value.trim();
  try {
    await api("/api/phone/pin", {method: "POST", body: {pin}});
    $("#phonePin").value = "";
    toast("PIN set. Phones signed in with an older PIN must enter the new one.", 5000);
  } catch (e) { toast(JSON.parse(e.message || "{}").msg || "Could not set the PIN"); }
  showPhone();
}
async function togglePhone(on) {
  try {
    const r = await api("/api/phone/enable", {method: "POST", body: {on}});
    if (!r.ok) toast(r.msg || "Could not open phone access", 6000);
  } catch (e) {
    let m = ""; try { m = JSON.parse(e.message).msg; } catch (x) {}
    toast(m || "Could not change phone access", 5000); $("#phoneOn").checked = false;
  }
  showPhone();
}
async function phoneSignOut() {
  await api("/api/phone/signout", {method: "POST"});
  toast("All phones signed out. They need the PIN again.", 5000);
}


// ================================================================ about & credits
function renderAbout() {
  const sec = (h, items) => `<section class="panel about-sec"><h2>${h}</h2><ul class="credits">${
    items.map(([n, d]) => `<li><b>${n}</b><span>${d}</span></li>`).join("")}</ul></section>`;
  $("#main").innerHTML = `
    <div class="about">
      <div class="about-hero panel">
        <svg width="44" height="44" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M4 19.5V5a2 2 0 0 1 2-2h12v16H6a2 2 0 0 0-2 2"/><circle cx="12" cy="10" r="3"/><path d="m14.2 12.2 2.3 2.3"/></svg>
        <h1>Paper Watch</h1>
        <p class="tag">Follows your journals, fetches new papers through your institute's access, and reads each one against your own research.</p>
        <div class="author"><span>Created by</span><b>Arun V T</b>
          <small>Research Scholar, Department of Aerospace Engineering, IIST, Thiruvananthapuram</small></div>
        <blockquote class="about-why">Built to take the routine work out of keeping up with the literature (searching, downloading,
          sorting and first-pass reading) so more time goes to the research itself. It's a helper, not a substitute for your own
          reading and judgement.</blockquote>
        <p class="hint">Version ${esc(PAGE_VERSION)} · © ${new Date().getFullYear()} Arun V T</p>
      </div>
      <section class="panel about-sec" id="contact"><h2>Contact</h2>
        <p><a href="mailto:mail2arunvt@gmail.com?subject=Paper%20Watch%20${encodeURIComponent(PAGE_VERSION)}">mail2arunvt@gmail.com</a>
          · questions, suggestions and bug reports</p>
        <p class="hint">Reporting a problem? Attach <code>paperwatch.log</code> from the app's data folder${DESKTOP ? ` (<button class="linkbtn" style="color:var(--accent)" onclick="openLocal('data')">open it</button>)` : ""}, and say which version you use (${esc(PAGE_VERSION)}).</p>
      </section>
      <section class="panel about-sec"><h2>Terms of use</h2>
        <p>Free for academic use. Please don't redistribute modified versions without credit.</p>
      </section>
      ${sec("Paper data from", [
        ["Crossref", "new papers in each journal, metadata and BibTeX"],
        ["OpenAlex", "search, abstracts and the citation map"],
        ["Unpaywall", "open-access copies of papers"],
        ["arXiv & Semantic Scholar", "preprints and extra search results"],
        ["SCImago Journal Rank", "journal quartiles (Q1–Q4)"]])}
      ${sec("AI models", [
        ["Ollama", "runs open models on your own computer"],
        ["Anthropic Claude", "optional cloud model"]])}
      ${sec("Built with", [
        ["Python, Flask & APScheduler", "the app and its scheduled checks"],
        ["PyMuPDF", "reading PDFs"],
        ["Requests", "talking to journals and data services"],
        ["pystray & Pillow", "the tray icon"],
        ["PyInstaller", "the Windows and Mac programs"],
        ["LaTeX", "reports and manuscript drafts"]])}
      <p class="hint about-foot">Paper Watch only downloads papers your institute subscribes to, at a gentle pace. Please respect each publisher's terms of use.</p>
    </div>`;
}


// ================================================================ papers to download by hand
async function injectMissingPanel() {
  const list = $("#list");
  if (!list || list.querySelector(".missing")) return;
  const wq = current !== "all" ? `?watch=${current}` : "";
  const m = await api("/api/missing" + wq);
  const box = document.createElement("section");
  box.className = "panel missing";
  box.setAttribute("aria-label", "Papers to download by hand");
  const dl = m.watch_downloads
    ? `Download each PDF as usual — Paper Watch picks it up from <code>${esc(m.downloads)}</code> within a minute, files it with a readable name and reads it. Other files there are left alone.`
    : `Save each PDF into the <b>inbox folder</b> (below). Paper Watch matches it to its paper by DOI or title, files it with a readable name and reads it.`;
  box.innerHTML = m.count || m.waiting_in_inbox ? `
    <b>${m.count} paper${m.count === 1 ? "" : "s"} could not be downloaded automatically.</b>
    ${REMOTE ? `<p class="hint" style="margin:6px 0">Download these on the institute PC (this tab there has an <b>Open next 10 in browser</b> button), or tap <b>Upload PDF</b> on a paper to add a PDF saved on this phone.</p>` : ""}
    <ol class="mhow pc-only">
      <li>On the institute network, click <b>Open next 10 in browser</b>. Each paper opens in its own tab in your normal browser.</li>
      <li>On each page, click the journal's <b>Download PDF</b> button.</li>
      <li>${dl}</li>
    </ol>
    <div class="card-actions">
      ${m.count && !REMOTE ? `<button class="btn small primary" onclick="openNextMissing(10)">Open next 10 in browser</button>` : ""}
      ${DESKTOP ? `<button class="btn small" onclick="openLocal('list')">Open the list</button>` : ""}
      <a class="btn small" href="/api/missing.txt${wq}">Download the list (.txt)</a>
      ${DESKTOP ? `<button class="btn small" onclick="openLocal('inbox')">Open the inbox folder</button>` : ""}
      <button class="btn small" onclick="checkInbox()">Check for new PDFs now${m.waiting_in_inbox ? ` (${m.waiting_in_inbox} in inbox)` : ""}</button>
    </div>
    <div class="hint" style="margin-top:8px">${m.count ? `${m.not_opened} not opened yet. ` : ""}Opening many papers very quickly can get the institute blocked by a publisher, so go 10 at a time.<br>
      Inbox: <code>${esc(m.inbox)}</code> · the list is also kept in your PDF library as <code>${esc(m.list_path.split(/[\\/]/).pop())}</code>.</div>`
    : `<b>Every relevant paper has its PDF.</b>`;
  list.prepend(box);
}
async function openNextMissing(n) {
  try {
    const r = await api("/api/missing/open", {method: "POST", body: JSON.stringify({n, watch: current !== "all" ? current : null})});
    toast(r.opened ? `Opened ${r.opened} paper${r.opened > 1 ? "s" : ""} in your browser — click Download PDF on each` : "Nothing left to open", 7000);
    const old = $("#list .missing"); if (old) old.remove();
    injectMissingPanel();
  } catch (e) { toast("Could not open the browser from here"); }
}
async function openLocal(what) {
  try { await api(`/api/desktop/open/${what}`, {method: "POST"}); } catch (e) { toast("Could not open it here"); }
}
async function checkInbox() {
  try {
    const r = await runJob("Checking the inbox", api("/api/inbox/check", {method: "POST"}));
    toast(r.attached ? `${r.attached} PDF${r.attached > 1 ? "s" : ""} attached` + (r.unrecognised.length ? `, ${r.unrecognised.length} not recognised` : "")
                     : r.unrecognised.length ? `${r.unrecognised.length} PDF(s) in the inbox could not be matched — use Import my PDFs for those` : "The inbox is empty", 6000);
    render();
  } catch (e) {}
}


// ================================================================ safe downloading (download guard)
async function showGuard() {
  const box = $("#guardStatus");
  if (!box) return;
  let g;
  try { g = await api("/api/downloads/guard"); } catch (e) { box.innerHTML = ""; return; }
  const pubs = Object.entries(g.by_publisher || {});
  const cool = Object.entries(g.cooling || {});
  box.innerHTML = `<b>Today:</b> ${g.today} paper${g.today === 1 ? "" : "s"} downloaded` +
    (pubs.length ? ` (${pubs.map(([p, n]) => `${esc(p)} ${n}`).join(", ")})` : "") +
    (cool.length ? `<div class="warn" style="margin:6px 0">${cool.map(([p, t]) => `<b>${esc(p)}</b> pushed back, so it is left alone until ${esc(t)}.
        <button type="button" class="btn small" onclick="guardResume('${esc(p)}')">Resume now</button>`).join("<br>")}</div>` : "") +
    ((g.events || []).length ? `<details><summary style="cursor:pointer">Recent events</summary><ul>${g.events.map(e =>
        `<li>${esc(e.t.replace("T", " ").slice(0, 16))}: ${esc(e.msg)}</li>`).join("")}</ul></details>` : "");
}
async function guardResume(p) {
  await api("/api/downloads/guard/resume", {method: "POST", body: {publisher: p}});
  toast(`Downloads from ${p} resume at the next check. If it pushed back again, wait a few hours.`, 7000);
  showGuard();
}


// ================================================================ download requests (AI computer → institute computer)
async function showRequests(role) {
  let r;
  try { r = await api("/api/requests"); } catch (e) { return; }
  if (role === "reader") {
    const el = $("#reqStatusRd"); if (!el) return;
    el.innerHTML = `${r.chosen} paper(s) chosen by the AI still need a PDF.` +
      (r.sync_dir ? ` The request goes to the sync folder (<code>${esc(r.sync_dir)}</code>).` : " No sync folder is set: carry the CSV file from your PDF library to the institute computer.");
  } else {
    const el = $("#reqStatusDl"); if (!el) return;
    el.innerHTML = (r.files.length ? `Download requests found: ${r.files.map(f => `<code>${esc(f.name)}</code> (${f.papers} papers, ${esc(f.date)})`).join(", ")}.`
        : "No download request found yet.") +
      ` Copy a request file into <code>${esc(r.local_dir)}</code> if it doesn't come through a sync folder. Requests are checked every hour and at each scheduled check.`;
  }
}
async function writeRequests() {
  const r = await api("/api/requests/write", {method: "POST"});
  toast(`Download request written: ${r.papers} paper(s)`, 5000); showRequests("reader");
}
async function runRequests() {
  try {
    const x = await runJob("Downloading requested papers", api("/api/requests/run", {method: "POST"}));
    if (x) toast(`Requested: ${x.requested} · already in your library: ${x.found} · downloaded: ${x.downloaded}` +
                 (x.failed ? ` · ${x.failed} couldn't be downloaded (see Needs PDF)` : "") +
                 (x.held ? ` · ${x.held} wait for a later check` : ""), 10000);
    loadWatches();
  } catch (e) {}
  showRequests("downloader");
}
