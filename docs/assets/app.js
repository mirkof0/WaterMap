/* Water Map of the Netherlands: the static dashboard.
 *
 * The browser version of scripts/hitting_map.py. All data comes from scripts/export_web.py:
 * each start basin's row of H_full is stored down to h >= 0.1 % as (polygon index, log byte),
 * with the reach count and the exits stored exactly.
 *
 * "Where it goes" colours a basin's row. "Where it comes from" colours its column: for every
 * other basin, the chance that its water reaches the selected one. The column is built by
 * scanning all rows for the selected basin, which takes a few milliseconds.
 */
(() => {
  "use strict";

  const DATA = "data/";
  const TYPES = { uint8: Uint8Array, uint16: Uint16Array, uint32: Uint32Array, float32: Float32Array };
  const ICON_PAUSE = "M4 2h3v12H4zM9 2h3v12H9z";
  const ICON_PLAY = "M4 2l10 6-10 6z";
  const $ = (s) => document.querySelector(s);
  const $$ = (s) => [...document.querySelectorAll(s)];
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

  const WORDING = {
    goes: { title: "Where does the water go?", role: "Start", reach: "Reach", count: "other basins with h ≥ 1 %",
      exits: "Where the water leaves", legend: "Probability of passing through", none: "not reached" },
    comes: { title: "Where does the water come from?", role: "Destination", reach: "Sources",
      count: "other basins reach it with h ≥ 1 %", exits: "Where its water then leaves",
      legend: "Probability of reaching this basin", none: "does not reach it" },
  };

  const state = {
    direction: "goes", season: "winter", start: -1, error: null, t: 0,
    layers: { basins: true, virtual: true, network: false },
    anim: { virtual: false, flow: false },
    playing: !matchMedia("(prefers-reduced-motion: reduce)").matches,
  };
  let meta, geo, ids, indexOf, lut, baseFill, fill, hval, overlay, version = 0;
  const ready = {}, pending = {};

  // ------------------------------------------------------------------ data

  async function fetchOk(url, as) {
    const r = await fetch(url);
    if (!r.ok) throw new Error(`${url} (${r.status})`);
    return r[as]();
  }

  async function loadBin(name) {
    const buf = await fetchOk(DATA + name + ".bin", "arrayBuffer");
    const out = {};
    for (const [k, a] of Object.entries(meta.files[name])) out[k] = new TYPES[a.dtype](buf, a.offset, a.length);
    return out;
  }

  const lineData = (a) => ({
    length: a.length / 4,
    attributes: {
      getSourcePosition: { value: a, size: 2, stride: 16, offset: 0 },
      getTargetPosition: { value: a, size: 2, stride: 16, offset: 8 },
    },
  });

  function tripData(t, name) {
    const starts = t[name + "_starts"], n = starts.length - 1;
    return {
      length: n, startIndices: starts.subarray(0, n),
      attributes: { getPath: { value: t[name + "_path"], size: 2 }, getTimestamps: { value: t[name + "_ts"], size: 1 } },
    };
  }

  function ensureSeason(s) {
    pending[s] ??= Promise.all(["h", "lines", "trips"].map((p) => loadBin(`${p}_${s}`))).then(([h, lines, trips]) => {
      ready[s] = {
        h, virtualLines: lineData(lines.virtual), networkLines: lineData(lines.network),
        virtualTrips: tripData(trips, "virtual"), flowTrips: tripData(trips, "flow"),
      };
      return ready[s];
    });
    return pending[s];
  }

  // --------------------------------------------------------------- colours

  const hex = (c) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16));

  function makeLut(ramp) {           // byte q in 1..255 -> RGBA, as hitting_map._ramp does
    const stops = ramp.map(hex), n = stops.length - 1, out = new Uint8Array(256 * 4);
    for (let q = 1; q < 256; q++) {
      const x = ((q - 1) / 254) * n, k = Math.min(Math.floor(x), n - 1), f = x - k;
      for (let c = 0; c < 3; c++) out[q * 4 + c] = Math.round(stops[k][c] + (stops[k + 1][c] - stops[k][c]) * f);
      out[q * 4 + 3] = 225;
    }
    return out;
  }

  const qToH = (q) => 10 ** (-3 + (3 * (q - 1)) / 254);

  function pct(v) {
    if (v >= 0.995) return "100 %";
    if (v >= 0.01) return `${Math.round(v * 100)} %`;
    return v > 0 ? "&lt; 1 %" : "0 %";
  }

  function approx(v) {               // the stored byte is good to about 3 %, so two digits at most
    if (v >= 0.995) return "100 %";
    const p = v * 100;
    return `${p >= 10 ? Math.round(p) : p >= 1 ? p.toFixed(1) : p.toFixed(2)} %`;
  }

  // ---------------------------------------------------------------- layers

  function layers() {
    const d = ready[state.season];
    if (!d) return [];
    const s = state.season;
    const trips = (name, data, colour, width, on) => new deck.TripsLayer({
      id: `trips-${name}-${s}`, data, _pathType: "open", visible: on,
      getColor: colour, getWidth: width, widthUnits: "pixels", widthMinPixels: 1.2,
      trailLength: meta.trail_ms, fadeTrail: true, capRounded: true, jointRounded: true, currentTime: state.t,
    });
    return [
      new deck.GeoJsonLayer({
        id: "basins", data: geo, visible: state.layers.basins, pickable: true, autoHighlight: true,
        highlightColor: [255, 255, 255, 40], filled: true, stroked: true,
        lineWidthUnits: "pixels", lineWidthMinPixels: 0.5,
        getFillColor: (f) => fill.subarray(f.properties.i * 4, f.properties.i * 4 + 4),
        getLineColor: (f) => (f.properties.i === state.start ? [255, 255, 255, 255] : meta.basin_line),
        getLineWidth: (f) => (f.properties.i === state.start ? 2.5 : 0.5),
        updateTriggers: { getFillColor: version, getLineColor: state.start, getLineWidth: state.start },
        onClick: ({ object }) => object && select(object.properties.i),
      }),
      new deck.LineLayer({ id: `virtual-${s}`, data: d.virtualLines, visible: state.layers.virtual,
        getColor: meta.virtual, getWidth: 0.7, widthUnits: "pixels" }),
      new deck.LineLayer({ id: `network-${s}`, data: d.networkLines, visible: state.layers.network,
        getColor: meta.network, getWidth: 0.6, widthUnits: "pixels" }),
      trips("virtual", d.virtualTrips, meta.particle_virtual, 2.0, state.anim.virtual),
      trips("flow", d.flowTrips, meta.particle_flow, 1.4, state.anim.flow),
    ];
  }

  const render = () => overlay && overlay.setProps({ layers: layers() });

  function tooltip({ object }) {
    if (!object || !object.properties || object.properties.i === undefined) return null;
    const p = object.properties, d = ready[state.season];
    let html = `<b>Basin ${esc(p.id)}</b> · ${p.t === "c" ? "coastal" : "inland"}`;
    if (d && d.h.absorbing[p.i]) html += " · absorbing";
    if (state.start >= 0) html += `<br>${hval[p.i] > 0 ? `h ≈ ${approx(hval[p.i])}` : `${WORDING[state.direction].none} (h &lt; 0.1 %)`}`;
    return { html, style: { padding: "7px 10px", borderRadius: "8px", background: "rgba(13,19,27,.94)",
      border: "1px solid #33475b", color: "#dbe4ee", font: "12.5px/1.4 system-ui, sans-serif" } };
  }

  // ---------------------------------------------------------------- update

  function select(i) {
    const d = ready[state.season];
    state.start = i;
    state.error = null;
    fill.set(baseFill);
    hval.fill(0);
    const { offsets, idx, q } = d.h;
    const paint = (p, qk) => {
      const j = p * 4, b = qk * 4;
      fill[j] = lut[b]; fill[j + 1] = lut[b + 1]; fill[j + 2] = lut[b + 2]; fill[j + 3] = lut[b + 3];
      hval[p] = qToH(qk);
    };
    if (state.direction === "comes") {               // the column: every row's entry for basin i
      for (let r = 0; r < offsets.length - 1; r++) {
        for (let k = offsets[r]; k < offsets[r + 1]; k++) if (idx[k] === i) { paint(r, q[k]); break; }
      }
    } else {
      for (let k = offsets[i]; k < offsets[i + 1]; k++) paint(idx[k], q[k]);
    }
    version++;
    renderPanel();
    render();
    writeHash();
  }

  function setDirection(dir) {
    state.direction = dir;
    $$("[data-direction]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.direction === dir)));
    if (state.start >= 0) select(state.start); else { renderPanel(); writeHash(); }
  }

  async function setSeason(s) {
    if (!ready[s]) showLoading(`Loading ${s}…`);
    try { await ensureSeason(s); } catch (e) { return fail(e); }
    showLoading(null);
    state.season = s;
    $$("[data-season]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.season === s)));
    if (state.start >= 0) select(state.start); else { renderPanel(); render(); writeHash(); }
  }

  function search(value) {
    const v = value.trim();
    if (!v) return;
    if (indexOf.has(v)) select(indexOf.get(v));
    else { state.error = `${v} is not a basin in the map.`; renderPanel(); }
  }

  // ----------------------------------------------------------------- panel

  const label = (t) => `<div class="p-label">${t}</div>`;

  function exitsHtml(i, h) {
    const k6 = meta.top_exits, rows = [];
    if (h.sea[i] > 0) rows.push(["Sea", h.sea[i]]);
    for (let k = 0; k < k6; k++) {
      const p = h.top_poly[i * k6 + k];
      if (p !== 65535) rows.push([`Basin ${geo.features[p].properties.id}`, h.top_val[i * k6 + k]]);
    }
    rows.sort((a, b) => b[1] - a[1]);
    const total = h.n_exits[i] + (h.sea[i] > 0 ? 1 : 0), shown = rows.slice(0, k6);
    if (total > shown.length) {
      const rest = Math.max(0, 1 - shown.reduce((s, r) => s + r[1], 0));
      shown.push([`${total - shown.length} other basins`, rest]);
    }
    if (!shown.length) return `<div class="p-muted">None</div>`;
    return shown.map(([name, v]) => `<div class="bar-row"><div><span>${esc(name)}</span><span>${pct(v)}</span></div>` +
      `<div class="bar"><div style="width:${Math.max(v, 0.005) * 100}%"></div></div></div>`).join("");
  }

  function legendHtml() {
    const key = (css, text) => `<div class="p-key"><span style="${css}"></span>${text}</div>`;
    return `<div class="p-ramp"></div><div class="p-ticks"><span>0.1 %</span><span>1 %</span><span>10 %</span><span>100 %</span></div>` +
      key("height:10px;border-radius:2px;background:rgba(17,30,46,.67);border:1px solid var(--line)", "below 0.1 % or not reached") +
      key("height:2px;background:rgba(205,215,230,.63)", "Links between basins (virtual links)") +
      key("height:2px;background:rgba(70,140,220,.78)", "Measured water flows");
  }

  function renderPanel() {
    const w = WORDING[state.direction], comes = state.direction === "comes";
    const parts = [`<h1>${w.title}</h1>`, `<div class="p-muted">Click a basin, or type its ID above.</div>`];
    if (state.error) parts.push(`<div class="p-error">${esc(state.error)}</div>`);
    const d = ready[state.season];
    if (state.start >= 0 && d) {
      const i = state.start, h = d.h, p = geo.features[i].properties;
      parts.push(label(w.role), `<div class="p-big">${esc(p.id)}</div>`,
        `<div class="p-muted">${p.t === "c" ? "Coastal" : "Inland"} basin · ${state.season}</div>`);
      if (h.absorbing[i]) parts.push(`<div class="p-muted" style="margin-top:8px">Absorbing in ${state.season}: water that reaches it stays here.</div>`);
      const count = comes ? h.sources[i] : h.reach[i];
      parts.push(label(w.reach), `<div class="p-stat"><b>${count.toLocaleString("en")}</b><span class="p-muted">${w.count}</span></div>`);
      const sea = h.sea[i], inland = Math.max(0, 1 - sea);
      parts.push(label(w.exits),
        `<div class="p-muted">To the sea <b style="color:var(--text)">${pct(sea)}</b> · used inland <b style="color:var(--text)">${pct(inland)}</b></div>`,
        `<div style="height:10px"></div>`, exitsHtml(i, h));
    }
    parts.push(label(w.legend), legendHtml());
    $("#panel").innerHTML = parts.join("");
  }

  // ------------------------------------------------------------ the rest

  function showLoading(text) {
    const el = $("#loading");
    el.textContent = text || "";
    el.classList.toggle("hidden", !text);
  }

  function fail(e) {
    console.error(e);
    showLoading(`Could not load the data: ${e.message}. Serve the docs/ folder over HTTP (for example python -m http.server).`);
  }

  function readHash() {
    const p = new URLSearchParams(location.hash.slice(1));
    return { basin: p.get("basin"), season: p.get("season"), view: p.get("view") };
  }

  function writeHash() {
    const p = new URLSearchParams({ view: state.direction, season: state.season });
    if (state.start >= 0) p.set("basin", ids[state.start]);
    history.replaceState(null, "", `#${p}`);
  }

  function setPlaying(on) {
    state.playing = on;
    $("#play-icon").setAttribute("d", on ? ICON_PAUSE : ICON_PLAY);
    $("#play").setAttribute("aria-label", on ? "Pause the animation" : "Play the animation");
  }

  function wire() {
    $$("[data-direction]").forEach((b) => b.addEventListener("click", () => setDirection(b.dataset.direction)));
    $$("[data-season]").forEach((b) => b.addEventListener("click", () => setSeason(b.dataset.season)));
    const box = $("#search");
    box.addEventListener("change", () => search(box.value));
    box.addEventListener("keydown", (e) => e.key === "Enter" && search(box.value));
    $$("[data-layer]").forEach((b) => b.addEventListener("click", () => {
      const on = b.getAttribute("aria-pressed") !== "true";
      b.setAttribute("aria-pressed", String(on));
      state.layers[b.dataset.layer] = on;
      render();
    }));
    $$("[data-anim]").forEach((c) => c.addEventListener("change", () => { state.anim[c.dataset.anim] = c.checked; render(); }));
    $("#play").addEventListener("click", () => setPlaying(!state.playing));
  }

  let last = performance.now();
  function frame(now) {
    const dt = Math.min(now - last, 100);
    last = now;
    if (state.playing && (state.anim.virtual || state.anim.flow) && ready[state.season]) {
      state.t = (state.t + dt) % meta.period_ms;
      render();
    }
    requestAnimationFrame(frame);
  }

  async function init() {
    wire();
    setPlaying(state.playing);
    const want = readHash();
    try {
      meta = await fetchOk(DATA + "meta.json", "json");
      if (meta.seasons.includes(want.season)) state.season = want.season;
      if (want.view in WORDING) state.direction = want.view;
      $$("[data-direction]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.direction === state.direction)));
      $$("[data-season]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.season === state.season)));
      [geo] = await Promise.all([fetchOk(DATA + "basins.json", "json"), ensureSeason(state.season)]);
    } catch (e) { return fail(e); }

    geo.features.forEach((f, i) => { f.properties.i = i; });
    ids = geo.features.map((f) => f.properties.id);
    indexOf = new Map(ids.map((id, i) => [id, i]));
    $("#basin-ids").innerHTML = [...ids].sort().map((id) => `<option value="${id}">`).join("");
    lut = makeLut(meta.ramp);
    baseFill = new Uint8Array(ids.length * 4);
    for (let i = 0; i < ids.length; i++) baseFill.set(meta.basin_fill, i * 4);
    fill = baseFill.slice();
    hval = new Float32Array(ids.length);

    const map = new maplibregl.Map({
      container: "map", style: "https://basemaps.cartocdn.com/gl/dark-matter-nolabels-gl-style/style.json",
      center: [meta.view.longitude, meta.view.latitude], zoom: meta.view.zoom - 0.3, attributionControl: false,
    });
    map.addControl(new maplibregl.AttributionControl({
      compact: true, customAttribution: "Network: KRW-Verkenner LKM24 · Discharge: Rijkswaterstaat" }));
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-left");
    overlay = new deck.MapboxOverlay({ interleaved: false, layers: [], getTooltip: tooltip });
    map.addControl(overlay);
    map.on("load", () => {
      map.fitBounds([[3.3, 50.72], [7.25, 53.58]], { padding: 24, duration: 0 });
      const start = indexOf.get(want.basin) ?? indexOf.get(meta.start) ?? 0;
      select(start);
      showLoading(null);
      requestAnimationFrame(frame);
      const other = meta.seasons.find((s) => s !== state.season);
      setTimeout(() => ensureSeason(other).catch(() => {}), 1500);   // so the switch is instant
    });
  }

  init();
})();
