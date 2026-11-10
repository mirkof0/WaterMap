"""Hitting-probability map of the Dutch basins.

Pick a start basin (click it, or type its ID) and the map shows its row of
H_full = [[H, B], [0, I]] from phase 2, one matrix per season:

1. Basins: a choropleth of h, the probability that water from the start passes
   through each basin. Inland absorbing basins show B, the probability that the
   water ends there.
2. Virtual links: the basin-to-basin links of the model (phase 2 snapping).
   Animated pale grey particles move over them with 1/k splits, as the model does.
3. Measured water flows: the LKM24 links in their seasonal direction, for
   comparison. Animated cyan particles drift downstream over these links.

Both animations come from flow_particles.py, have their own switch and share
one Play button.

A switch above the map changes the question. "Where it goes" reads the basin's
row of H_full; "Where it comes from" reads its column: for every basin, the
probability that its water reaches the selected one. Those are chances per
basin, not shares of the water, so a column does not add up to 1.

Each layer has its own switch above the map. The side panel shows the start,
how many basins it reaches and where the water leaves the system (the B
columns). A switch changes the season.

Usage in a notebook:

    import hitting_map as hm
    data = hm.load(ROOT / "data/processed")
    dash = hm.HittingMap(**data, start="990682")
    dash                      # shows the map
    dash.select("100001")     # start somewhere else from code

Clicks and the season switch run through Python, so the map responds only
while the kernel runs.
"""

from __future__ import annotations

import html
from pathlib import Path

import geopandas as gpd
import ipywidgets as widgets
import numpy as np
import pandas as pd
import scipy.sparse as sp
import shapely
from lonboard import Map, PathLayer, PolygonLayer
from lonboard.basemap import CartoStyle, MaplibreBasemap

import flow_particles as fp

CRS = "EPSG:28992"
SEASONS = ("winter", "summer")
SEA = "99999"                  # the virtual sea state (D043)

H_MIN = 1e-3                   # lowest h on the colour scale: 0.1 %
REACHED = 0.01                 # threshold for the reach count: 1 %
# Dark to bright blue (OKLCH hue 255, lightness 0.46 to 0.91). One hue, lightness rising
# step by step; the darkest step still clears the unreached basin colour at 2:1.
RAMP = ["#1e589c", "#2971c6", "#3c8ced", "#68aafe", "#9dc7fe", "#cfe3fe"]
BASIN_FILL = [17, 30, 46, 170]
BASIN_LINE = [130, 160, 190, 40]
START_LINE = [255, 255, 255, 255]
VIRTUAL = [205, 215, 230, 50]
NETWORK = [70, 140, 220, 80]
# Particles: cyan on the actual network, pale grey on the virtual links; both clear the dark
# base at 3:1 and stay apart (OKLab ΔE 15.6, 11.1 under colour blindness). The grey only
# blends with the palest step of the basin scale, close to h = 100 %; the cyan blends with
# the paler basins, from about h = 5 %.
PARTICLE_FLOW = [128, 212, 255, 235]
PARTICLE_VIRTUAL = [238, 240, 243, 235]
ACCENT = "#6db8ff"                 # blue, for water: the exit bars and the search box focus
PANEL_BG, TEXT, MUTED, RULE = "#0d131b", "#dbe4ee", "#8195aa", "#1f2b38"
VIEW = {"longitude": 5.3, "latitude": 52.17, "zoom": 6.95, "pitch": 0, "bearing": 0}
HEIGHT = 780
DIRECTIONS = {"Where it goes": "goes", "Where it comes from": "comes"}
WORDING = {
    "goes": {"title": "Where does the water go?", "role": "Start", "reach": "Reach",
             "count": "other basins with h ≥ 1 %", "exits": "Where the water leaves",
             "legend": "Probability of passing through"},
    "comes": {"title": "Where does the water come from?", "role": "Destination", "reach": "Sources",
              "count": "other basins reach it with h ≥ 1 %", "exits": "Where its water then leaves",
              "legend": "Probability of reaching this basin"},
}
ATTRIBUTION = "Network: KRW-Verkenner LKM24 · Discharge: Rijkswaterstaat"


# ------------------------------------------------------------------------- data

def load_matrix(path: str | Path) -> tuple[sp.csr_matrix, pd.Index, int]:
    """One season's H_full from its parquet file: (H as CSR, state IDs, n_transient).

    The absorbing states are the rows of the I block. They sum to 1, while a
    transient row holds h_ii = 1 plus a B row that sums to 1.
    """
    df = pd.read_parquet(path)
    states = pd.Index(df.index.astype(str))
    H = sp.csr_matrix(df.to_numpy(float))
    del df
    absorbing = np.isclose(np.asarray(H.sum(axis=1)).ravel(), 1)
    n_t = int((~absorbing).sum())
    if absorbing[:n_t].any():
        raise ValueError(f"{Path(path).name}: the absorbing rows are not all at the end")
    return H, states, n_t


def snap_links(links: gpd.GeoDataFrame, basins: gpd.GeoDataFrame,
               centroids: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Rebuild the basin-to-basin links of phase 2, which it does not save.

    Same rules as phase 2: drop the links from abroad (D046), move each end to
    the basin it lies in or else the nearest basin (D045), drop links within one
    basin, and give every coastal basin a link to SEA in each season (D043).
    Lines run from centroid to centroid.
    """
    land = basins.loc[basins["BasinID"] != SEA, ["BasinID", "geometry"]]
    dom = links.loc[~links["LinkID"].str.startswith("BL"), ["LinkID", "season", "geometry"]]

    def to_basin(points):
        hit = gpd.GeoDataFrame(geometry=points, index=dom.index, crs=land.crs).sjoin_nearest(land)
        return hit.loc[~hit.index.duplicated(), "BasinID"]

    g = dom.geometry.values
    out = pd.DataFrame({"LinkID": dom["LinkID"], "season": dom["season"],
                        "source_basin": to_basin(shapely.get_point(g, 0)),
                        "target_basin": to_basin(shapely.get_point(g, -1))})
    out = out[out["source_basin"] != out["target_basin"]]

    coastal = pd.DataFrame({"source_basin": basins.loc[basins["basin_type"] == "coastal", "BasinID"]})
    sea = coastal.merge(pd.DataFrame({"season": links["season"].unique()}), how="cross")
    sea = sea.assign(target_basin=SEA, LinkID=sea["source_basin"] + "_to_SEA")
    out = pd.concat([out, sea], ignore_index=True)

    xy = centroids.set_index("BasinID").geometry
    a = shapely.get_coordinates(xy.loc[out["source_basin"]].values)
    b = shapely.get_coordinates(xy.loc[out["target_basin"]].values)
    return gpd.GeoDataFrame(out, geometry=shapely.linestrings(np.stack([a, b], axis=1)), crs=basins.crs)


def check_links(links: gpd.GeoDataFrame, H: sp.csr_matrix, states, n_transient: int, season: str) -> dict:
    """Check that the rebuilt links give the saved matrix.

    Builds T with 1/k splits from the links and tests (I - Q) B = R, which holds
    only if the links, the state order and the absorbing states all match.
    """
    e = links[links["season"] == season]
    idx, n, nt = pd.Index(states), len(states), n_transient
    i, j = idx.get_indexer(e["source_basin"]), idx.get_indexer(e["target_basin"])
    A = sp.csr_matrix((np.ones(len(e)), (i, j)), shape=(n, n))        # repeated links add up, as in phase 2
    k = np.asarray(A.sum(axis=1)).ravel()
    T = sp.diags(np.divide(1, k, out=np.zeros(n), where=k > 0)) @ A
    B = H[:nt, nt:].toarray()
    residual = (sp.identity(nt) - T[:nt, :nt]) @ B - T[:nt, nt:].toarray()
    return {"season": season, "unknown_ids": int((i < 0).sum() + (j < 0).sum()),
            "absorbing_match": set(idx[k == 0]) == set(idx[nt:]),
            "max_residual": float(np.abs(residual).max())}


def load(processed: str | Path) -> dict:
    """Read every input from data/processed. The result goes straight into HittingMap(**data)."""
    processed = Path(processed)
    basins = gpd.read_file(processed / "basins_model.gpkg", layer="basins")
    centroids = gpd.read_file(processed / "basins_model.gpkg", layer="centroids")
    flow_links = gpd.read_file(processed / "flow_map.gpkg", layer="links")
    flows = pd.DataFrame(gpd.read_file(processed / "flow_map.gpkg", layer="flows")).drop(columns="geometry", errors="ignore")
    H, states, n_t = {}, {}, {}
    for s in SEASONS:
        H[s], states[s], n_t[s] = load_matrix(processed / f"hitting_probabilities_{s}.parquet")
    return {"basins": basins, "links": snap_links(flow_links, basins, centroids), "flow_links": flow_links,
            "flows": flows, "H": H, "states": states, "n_transient": n_t}


# ---------------------------------------------------------------------- colours

def _hex(c: str) -> list[int]:
    return [int(c[i:i + 2], 16) for i in (1, 3, 5)]


def _scale(v: np.ndarray) -> np.ndarray:
    """Probability to [0, 1] on a log scale: H_MIN -> 0, 1 -> 1."""
    return np.clip(np.log10(np.maximum(v, 1e-300) / H_MIN) / -np.log10(H_MIN), 0, 1)


def _ramp(t: np.ndarray, alpha: int = 225) -> np.ndarray:
    stops = np.array([_hex(c) for c in RAMP], float)
    pos = np.linspace(0, 1, len(RAMP))
    rgb = np.column_stack([np.interp(t, pos, stops[:, k]) for k in range(3)])
    return np.column_stack([rgb, np.full(len(t), alpha)]).astype(np.uint8)


def _pct(v: float) -> str:
    if v >= 0.995:
        return "100 %"
    return f"{v:.0%}".replace("%", " %") if v >= 0.01 else "&lt; 1 %" if v > 0 else "0 %"


def _tick(v: float) -> str:
    return f"{v * 100:g} %"


def _css() -> str:
    """Styles for the control bar, scoped to .wm-dash so other widgets in the notebook are untouched."""
    h = lambda c: "#{:02x}{:02x}{:02x}".format(*c[:3])
    return f"""
.wm-dash {{ --wm-bg:{PANEL_BG}; --wm-raised:#141d27; --wm-line:{RULE}; --wm-text:{TEXT}; --wm-muted:{MUTED};
  --wm-font:system-ui,-apple-system,'Segoe UI',sans-serif; }}
.wm-dash .wm-bar {{ background:var(--wm-bg); border:1px solid var(--wm-line); border-radius:10px 10px 0 0;
  padding:10px 14px; gap:10px 22px; flex-wrap:wrap; align-items:center; }}
.wm-dash .wm-group {{ gap:8px; align-items:center; flex-wrap:wrap; overflow:visible; }}
.wm-dash .wm-chip {{ gap:10px; padding:0 10px 0 0; border:1px solid var(--wm-line); border-radius:8px; }}
.wm-dash .wm-chip .wm-pill {{ border-color:transparent; }}
.wm-dash .wm-label {{ color:var(--wm-muted); font:600 10.5px/1 var(--wm-font); letter-spacing:.09em;
  text-transform:uppercase; }}
.wm-dash .jupyter-button {{ height:30px; margin:0; padding:0 12px; border:1px solid var(--wm-line); border-radius:7px;
  background:var(--wm-raised); color:var(--wm-muted); font:500 12.5px var(--wm-font); box-shadow:none;
  transition:background .15s,color .15s,border-color .15s; }}
.wm-dash .jupyter-button:hover {{ color:var(--wm-text); box-shadow:none; }}
.wm-dash .jupyter-button:focus {{ outline:none; box-shadow:0 0 0 2px #33475b; }}
.wm-dash .wm-seg .widget-toggle-button {{ width:auto; min-width:76px; }}
.wm-dash .wm-seg button:first-of-type {{ border-radius:7px 0 0 7px; }}
.wm-dash .wm-seg button:last-of-type {{ border-radius:0 7px 7px 0; border-left:none; }}
.wm-dash .wm-seg .mod-active {{ background:var(--wm-text); border-color:var(--wm-text); color:var(--wm-bg); }}
.wm-dash .wm-pill {{ display:inline-flex; align-items:center; gap:8px; }}
.wm-dash .wm-pill::before {{ content:""; flex:none; width:8px; height:8px; border-radius:50%; background:var(--dot);
  opacity:.3; transition:opacity .15s; }}
.wm-dash .wm-pill.mod-active {{ background:#1b2733; color:var(--wm-text); }}
.wm-dash .wm-chip .wm-pill.mod-active {{ background:transparent; }}
.wm-dash .wm-pill.mod-active::before {{ opacity:1; }}
.wm-dash .wm-dot-basins {{ --dot:{RAMP[3]}; }}
.wm-dash .wm-dot-virtual {{ --dot:{h(VIRTUAL)}; }}
.wm-dash .wm-dot-network {{ --dot:#4f9be6; }}
.wm-dash .wm-switch {{ display:flex; align-items:center; height:30px; }}
.wm-dash .wm-switch label {{ display:flex; align-items:center; gap:7px; height:30px; margin:0; cursor:pointer;
  color:var(--wm-muted); font:500 12px var(--wm-font); }}
.wm-dash .wm-switch input[type=checkbox] {{ appearance:none; -webkit-appearance:none; position:relative; flex:none;
  width:30px; height:17px; margin:0; border-radius:9px; background:#26323f; border:1px solid #33475b; cursor:pointer;
  transition:background .15s,border-color .15s; }}
.wm-dash .wm-switch input[type=checkbox]::after {{ content:""; position:absolute; top:2px; left:2px; width:11px;
  height:11px; border-radius:50%; background:var(--wm-muted); transition:transform .15s,background .15s; }}
.wm-dash .wm-switch input[type=checkbox]:checked {{ background:var(--on); border-color:var(--on); }}
.wm-dash .wm-switch input[type=checkbox]:checked::after {{ transform:translateX(13px); background:var(--wm-bg); }}
.wm-dash .wm-switch input[type=checkbox]:checked + span {{ color:var(--wm-text); }}
.wm-dash .wm-on-virtual {{ --on:{h(PARTICLE_VIRTUAL)}; }}
.wm-dash .wm-on-flow {{ --on:{h(PARTICLE_FLOW)}; }}
.wm-dash .wm-search input {{ box-sizing:border-box; width:190px; height:30px; padding:0 10px; background:#111a24;
  color:var(--wm-text); border:1px solid var(--wm-line); border-radius:7px; font:13px var(--wm-font); }}
.wm-dash .wm-search input::placeholder {{ color:#5d6f82; }}
.wm-dash .wm-search input:focus {{ outline:none; border-color:{ACCENT}; }}
.wm-dash .wm-play {{ gap:4px; }}
.wm-dash .wm-play .jupyter-button {{ width:36px; padding:0; color:var(--wm-text); }}
.wm-dash .wm-body {{ border:1px solid var(--wm-line); border-top:none; border-radius:0 0 10px 10px; overflow:hidden; }}
"""


def _simplify(gdf: gpd.GeoDataFrame, tol: float = 80) -> gpd.GeoDataFrame:
    """Simplify the basins together, so neighbours stay glued (shapely >= 2.1)."""
    try:
        geom = shapely.coverage_simplify(np.asarray(gdf.geometry.values), tol)
    except Exception:
        geom = gdf.geometry.simplify(tol / 3).values
    return gpd.GeoDataFrame(gdf.drop(columns="geometry"), geometry=geom, crs=gdf.crs)


# ---------------------------------------------------------------------- the map

class HittingMap:
    def __init__(self, basins, links, flow_links, flows, H, states, n_transient, start=None, height=HEIGHT):
        self.H, self.n_t = H, n_transient
        self.states = {s: pd.Index(states[s]).astype(str) for s in SEASONS}
        self.season, self.start, self._last = SEASONS[0], None, {}
        self.direction = "goes"

        # Layer 1: the basins. The sea polygon is left out (D048).
        land = basins[basins["BasinID"].astype(str) != SEA].reset_index(drop=True)
        self.ids = land["BasinID"].astype(str).to_numpy()
        self.kind = pd.Series(land["basin_type"].to_numpy(), index=self.ids)
        self.row_of = pd.Series(np.arange(len(self.ids)), index=self.ids)
        self.pos = {s: self.states[s].get_indexer(self.ids) for s in SEASONS}
        for s, p in self.pos.items():
            if (p < 0).any():
                raise ValueError(f"{(p < 0).sum()} basins are not states in the {s} matrix")
        self.basins = PolygonLayer.from_geopandas(
            _simplify(land[["BasinID", "basin_type", "geometry"]]).to_crs(4326),
            get_fill_color=BASIN_FILL, get_line_color=BASIN_LINE, get_line_width=0.5,
            line_width_units="pixels", line_width_min_pixels=0.5,
            pickable=True, auto_highlight=True, highlight_color=[255, 255, 255, 40])

        # Layer 2: the virtual links, without the links to the sea (D048).
        v = links[(links["source_basin"] != SEA) & (links["target_basin"] != SEA)]
        self.virtual = {s: PathLayer.from_geopandas(
            v.loc[v["season"] == s, ["LinkID", "geometry"]].to_crs(4326),
            get_color=VIRTUAL, get_width=0.7, width_units="pixels", pickable=False) for s in SEASONS}
        # Layer 2, animated: particles with 1/k splits, so they move as the model moves water (D051).
        self.virtual_particles = {s: fp.particle_layer(v, s, colour=PARTICLE_VIRTUAL, width=2.0, seed=1)
                                  for s in SEASONS}

        # Layer 3: the LKM24 links in their seasonal direction (D048).
        self.network = {s: PathLayer.from_geopandas(
            flow_links.loc[flow_links["season"] == s, ["LinkID", "geometry"]].to_crs(4326),
            get_color=NETWORK, get_width=0.6, width_units="pixels", pickable=False) for s in SEASONS}

        # Layer 3, animated: particles drifting downstream over the LKM24 links (D051).
        self.particles = {s: fp.particle_layer(flow_links, s, flows, colour=PARTICLE_FLOW) for s in SEASONS}

        self.map = Map(
            layers=[self.basins, *self.virtual.values(), *self.network.values(),
                    *self.virtual_particles.values(), *self.particles.values()],
            basemap=MaplibreBasemap(style=CartoStyle.DarkMatterNoLabels),
            view_state=VIEW, show_side_panel=False, show_tooltip=True,
            custom_attribution=ATTRIBUTION, height=height,
            layout=widgets.Layout(flex="1 1 auto", width="auto"))
        self.basins.observe(self._on_click, names="selected_index")

        # Controls, styled by _css(): a pill per layer and an Animate switch per animation.
        auto = lambda: widgets.Layout(width="auto")
        self.direction_toggle = widgets.ToggleButtons(options=DIRECTIONS).add_class("wm-seg")
        self.direction_toggle.observe(lambda ch: self._set_direction(ch["new"]), names="value")
        self.season_toggle = widgets.ToggleButtons(options=[s.capitalize() for s in SEASONS]).add_class("wm-seg")
        self.season_toggle.observe(lambda ch: self._set_season(ch["new"].lower()), names="value")
        self.search = widgets.Combobox(placeholder="Basin ID, then Enter", options=sorted(self.ids),
                                       ensure_option=False, continuous_update=False, layout=auto())
        self.search.add_class("wm-search")
        self.search.observe(lambda ch: ch["new"].strip() and self.select(ch["new"]), names="value")

        def pill(text, dot, value=True):
            return widgets.ToggleButton(value=value, description=text, layout=auto()).add_class("wm-pill").add_class(dot)

        def switch(on, value):
            return widgets.Checkbox(value=value, description="Animate", indent=False,
                                    layout=auto()).add_class("wm-switch").add_class(on)

        self.show_basins = pill("Basins", "wm-dot-basins")
        self.show_virtual = pill("Links between basins", "wm-dot-virtual")
        # Both animations and the measured flows start off: blue lines and cyan particles blend
        # into the blue basins, so the first view shows the basins alone with their links.
        self.show_network = pill("Measured water flows", "wm-dot-network", value=False)
        self.show_virtual_particles = switch("wm-on-virtual", False)
        self.show_particles = switch("wm-on-flow", False)
        for box in (self.show_basins, self.show_virtual, self.show_virtual_particles, self.show_network,
                    self.show_particles):
            box.observe(lambda ch: self._show_layers(), names="value")
        self.play = fp.play_widget([*self.virtual_particles.values(), *self.particles.values()]).add_class("wm-play")

        label = lambda t: widgets.HTML(f'<span class="wm-label">{t}</span>')
        group = lambda *ws: widgets.HBox(list(ws), layout=auto()).add_class("wm-group")
        bar = widgets.HBox([
            group(label("Show"), self.direction_toggle),
            group(label("Season"), self.season_toggle),
            group(label("Start"), self.search),
            group(label("Layers"), self.show_basins,
                  group(self.show_virtual, self.show_virtual_particles).add_class("wm-chip"),
                  group(self.show_network, self.show_particles).add_class("wm-chip"), self.play),
        ]).add_class("wm-bar")
        self.panel = widgets.HTML(layout=widgets.Layout(width="320px", height=f"{height}px"))
        self._style = widgets.HTML(f"<style>{_css()}</style>", layout=widgets.Layout(display="none"))
        self.widget = widgets.VBox([self._style, bar, widgets.HBox([self.map, self.panel]).add_class("wm-body")])
        self.widget.add_class("wm-dash")

        self._show_layers()
        if start is not None:
            self.select(start)
        else:
            self._render_panel()

    def _repr_mimebundle_(self, **kwargs):
        return self.widget._repr_mimebundle_(**kwargs)

    # ------------------------------------------------------------------ events

    def _on_click(self, change):
        if change["new"] is not None:
            self.select(self.ids[change["new"]])

    def _set_direction(self, direction):
        self.direction = direction
        if self.start is not None:
            self.select(self.start)
        else:
            self._render_panel()

    def _set_season(self, season):
        self.season = season
        self._show_layers()
        if self.start is not None:
            self.select(self.start)

    def _show_layers(self):
        self.basins.visible = self.show_basins.value
        for s in SEASONS:
            self.virtual[s].visible = self.show_virtual.value and s == self.season
            self.network[s].visible = self.show_network.value and s == self.season
            self.virtual_particles[s].visible = self.show_virtual_particles.value and s == self.season
            self.particles[s].visible = self.show_particles.value and s == self.season

    # ------------------------------------------------------------------ update

    def select(self, start) -> None:
        """Select a basin and recolour the map by its row of H_full, or by its column for "comes from"."""
        start = str(start).strip()
        states = self.states[self.season]
        if start not in states:
            self._render_panel(error=f"{html.escape(start)} is not a state in the {self.season} matrix.",
                               **self._last)
            return
        self.start = start
        i = states.get_loc(start)
        H = self.H[self.season]
        row = H[i].toarray().ravel()                  # the panel's exits always come from the row
        shown = H[:, i].toarray().ravel() if self.direction == "comes" else row
        v = shown[self.pos[self.season]]

        on = v >= H_MIN
        fill = np.tile(np.array(BASIN_FILL, np.uint8), (len(v), 1))
        fill[on] = _ramp(_scale(v[on]))
        line = np.tile(np.array(BASIN_LINE, np.uint8), (len(v), 1))
        width = np.full(len(v), 0.5, np.float32)
        if start in self.row_of.index:
            line[self.row_of[start]], width[self.row_of[start]] = START_LINE, 2.5
        self.basins.get_fill_color = fill
        self.basins.get_line_color = line
        self.basins.get_line_width = width

        n_t = self.n_t[self.season]
        self._last = {"reach": int((v >= REACHED).sum()) - int(start in self.row_of.index),
                      "exits": pd.Series(row[n_t:], index=states[n_t:]), "absorbing": i >= n_t}
        self._render_panel(**self._last)

    # ------------------------------------------------------------------- panel

    def _render_panel(self, reach=None, exits=None, absorbing=False, error=None):
        label = lambda t: (f'<div style="font-size:11px;letter-spacing:.09em;text-transform:uppercase;'
                           f'color:{MUTED};margin:22px 0 8px">{t}</div>')
        muted = lambda t, top=4: f'<div style="color:{MUTED};margin-top:{top}px">{t}</div>'
        words = WORDING[self.direction]
        parts = [f'<div style="font-size:16px;font-weight:600">{words["title"]}</div>',
                 muted("Click a basin, or type its ID above.")]
        if error:
            parts.append(f'<div style="color:#ff9b7a;margin-top:14px">{error}</div>')

        if self.start is not None:
            s = self.start
            kind = "Sea" if s == SEA else f"{str(self.kind.get(s, '')).capitalize()} basin"
            parts += [label(words["role"]),
                      f'<div style="font-size:24px;font-weight:600;font-variant-numeric:tabular-nums">{html.escape(s)}</div>',
                      muted(f"{kind} · {self.season}", 0)]
            if absorbing:
                parts.append(muted(f"Absorbing in {self.season}: water that reaches it stays here.", 8))
            parts += [label(words["reach"]),
                      f'<div style="display:flex;align-items:baseline;gap:8px">'
                      f'<span style="font-size:20px;font-weight:600;font-variant-numeric:tabular-nums">{reach:,}</span>'
                      f'<span style="color:{MUTED}">{words["count"]}</span></div>']
            sea, inland = exits.get(SEA, 0.0), exits.drop(SEA, errors="ignore").sum()
            parts += [label(words["exits"]),
                      muted(f'To the sea <b style="color:{TEXT}">{_pct(sea)}</b> · used inland '
                            f'<b style="color:{TEXT}">{_pct(inland)}</b>', 0),
                      '<div style="height:10px"></div>', self._bars(exits)]

        parts += [label(words["legend"]), self._legend()]
        self.panel.value = (f'<div style="box-sizing:border-box;height:100%;overflow:auto;background:{PANEL_BG};'
                            f'color:{TEXT};font:13px/1.45 system-ui,-apple-system,Segoe UI,sans-serif;'
                            f'padding:20px 22px;border-left:1px solid {RULE}">{"".join(parts)}</div>')

    @staticmethod
    def _bars(exits: pd.Series, top: int = 6) -> str:
        e = exits[exits > 0].sort_values(ascending=False)
        e.index = ["Sea" if i == SEA else f"Basin {i}" for i in e.index]
        shown = e.iloc[:top]
        if len(e) > top:
            shown = pd.concat([shown, pd.Series({f"{len(e) - top} other basins": e.iloc[top:].sum()})])
        rows = [f'<div style="margin-bottom:9px"><div style="display:flex;justify-content:space-between;gap:10px">'
                f'<span>{html.escape(name)}</span><span style="font-variant-numeric:tabular-nums">{_pct(v)}</span></div>'
                f'<div style="height:4px;background:{RULE};border-radius:2px;margin-top:4px">'
                f'<div style="height:4px;width:{max(v, 0.005):.1%};background:{ACCENT};border-radius:2px"></div>'
                f'</div></div>' for name, v in shown.items()]
        return "".join(rows) or f'<div style="color:{MUTED}">None</div>'

    @staticmethod
    def _legend() -> str:
        decades = int(round(-np.log10(H_MIN)))
        ticks = "".join(
            f'<span style="position:absolute;left:{i / decades:.0%};transform:translateX(-{i / decades:.0%});white-space:nowrap">'
            f'{_tick(10.0 ** (i - decades))}</span>' for i in range(decades + 1))
        rgba = lambda c: "rgba({},{},{},{:.2f})".format(*c[:3], c[3] / 255)
        swatch = lambda css, text: (f'<div style="display:flex;align-items:center;gap:8px;margin-top:8px;'
                                    f'color:{MUTED};font-size:11px"><span style="width:16px;{css}"></span>{text}</div>')
        return (f'<div style="height:10px;border-radius:2px;background:linear-gradient(90deg,{",".join(RAMP)})"></div>'
                f'<div style="position:relative;height:16px;margin-top:5px;color:{MUTED};font-size:11px">{ticks}</div>'
                + swatch(f"height:10px;border-radius:2px;background:{rgba(BASIN_FILL)};border:1px solid {RULE}",
                         f"below {_tick(H_MIN)} or not reached")
                + swatch(f"height:2px;background:{rgba(VIRTUAL[:3] + [160])}", "Links between basins (virtual links)")
                + swatch(f"height:2px;background:{rgba(NETWORK[:3] + [200])}", "Measured water flows"))
