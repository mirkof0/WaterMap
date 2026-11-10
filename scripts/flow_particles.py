"""Animated particles on a directed network, drawn with a lonboard TripsLayer.

Particles drift downstream along one season's links, like the wind particles on
a weather map. Each particle is a random walk: at a split it picks the next link
by measured flow when every outgoing link is measured, and with equal odds (1/k)
otherwise. Without flows every split is 1/k. The speed is for looks only; the
data has no velocities.

The same code animates both networks of the dashboard:

    actual  = {s: particle_layer(flow_links, s, flows) for s in SEASONS}   # LKM24 links
    virtual = {s: particle_layer(model_links, s) for s in SEASONS}         # 1/k, as the model
    play = play_widget([*actual.values(), *virtual.values()])            # one Play button

links: LinkID, season and LineStrings drawn in that season's flow direction, in
EPSG:28992. flows: LinkID, season, flow_m3s.
"""

from __future__ import annotations

import geopandas as gpd
import ipywidgets as widgets
import numpy as np
import pandas as pd
import pyarrow as pa
import shapely
from lonboard import TripsLayer
from lonboard._constants import MIN_INTEGER_FLOAT32

CRS = "EPSG:28992"

# Animation in seconds of screen time. Speed in km/s equals metres per millisecond.
SPEED_KMS = 7.0       # particle speed
TRAIL_S = 1.0         # length of the fading tail
PERIOD_S = 12.0       # the loop length; the loop is seamless
MAX_KM = 28.0         # longest particle life, in km along the network
N_PARTICLES = 6000    # particles per season
FPS = 40


# ---------------------------------------------------------------- random walks

def _ends(links: gpd.GeoDataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Start and end point of every link (the lines are drawn in flow direction)."""
    g = links.geometry.values
    return (shapely.get_coordinates(shapely.get_point(g, 0)),
            shapely.get_coordinates(shapely.get_point(g, -1)))


def _node_ids(a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Number the nodes by their coordinates, rounded to 1 m; return each link's from and to node."""
    k = np.round(np.concatenate([a, b])).astype(np.int64)
    _, inv = np.unique(k[:, 0] * 1_000_000 + k[:, 1], return_inverse=True)
    return inv[: len(a)], inv[len(a):]


def random_walks(links: gpd.GeoDataFrame, n: int, flows: pd.DataFrame | None = None,
                 max_km: float | None = None, seed: int = 0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """n random walks downstream over one season's links; flows=None splits 1/k everywhere.

    Walks start on a link chosen with odds proportional to its length, so the
    starts are spread evenly over the network. Each walk ends at a node without
    an outgoing link, or after a random length of 30 to 100 % of max_km.

    Returns the vertex coordinates (m, RD New), the distance along the walk at
    each vertex (m), and the offsets of each walk into those arrays.
    """
    rng = np.random.default_rng(seed)
    max_km = MAX_KM if max_km is None else max_km
    a, b = _ends(links)
    src, dst = _node_ids(a, b)
    n_nodes = max(src.max(), dst.max()) + 1
    (x0, y0), (x1, y1) = a.T, b.T
    length = np.hypot(x1 - x0, y1 - y0)

    # Odds at a split: measured flow if every outgoing link is measured, else equal.
    if flows is None:
        q = np.full(len(links), np.nan)
    else:
        q = links["LinkID"].map(flows.drop_duplicates("LinkID").set_index("LinkID")["flow_m3s"]).abs().to_numpy()
    all_measured = pd.Series(~np.isnan(q)).groupby(src).transform("all").to_numpy()
    w = np.where(all_measured, np.nan_to_num(q), 1.0)
    total = np.bincount(src, weights=w, minlength=n_nodes)
    w = np.where(total[src] > 0, w, 1.0)                  # all measured but zero: equal odds
    total = np.bincount(src, weights=w, minlength=n_nodes)

    # Sort the links by source node. Within node i the cumulative odds run from
    # i to i + 1, so one searchsorted picks the next link for every walk at once.
    order = np.argsort(src, kind="stable")
    s_src = src[order]
    cum_key = s_src + pd.Series(w[order] / total[s_src]).groupby(s_src).cumsum().to_numpy()
    first = np.searchsorted(s_src, np.arange(n_nodes))
    out_deg = np.bincount(src, minlength=n_nodes)

    life = rng.uniform(0.3, 1.0, n) * max_km * 1000
    cur = rng.choice(len(links), size=n, p=length / length.sum())
    steps = [cur]
    dist = length[cur].copy()
    alive = np.ones(n, bool)
    for _ in range(2000):
        node = dst[cur]
        alive &= (out_deg[node] > 0) & (dist < life)
        if not alive.any():
            break
        idx = np.searchsorted(cum_key, node + rng.random(n), side="right")
        idx = np.minimum(idx, first[node] + out_deg[node] - 1)
        nxt = np.where(alive, order[np.clip(idx, 0, len(order) - 1)], -1)
        steps.append(nxt)
        dist = dist + np.where(alive, length[np.maximum(nxt, 0)], 0)
        cur = np.where(alive, nxt, cur)

    path = np.stack(steps, axis=1)                       # walks x steps, -1 after the end
    n_links = (path >= 0).sum(axis=1)
    offsets = np.concatenate([[0], np.cumsum(n_links + 1)])
    xy = np.empty((offsets[-1], 2))
    d = np.empty(offsets[-1])
    for i in range(n):                                   # vertices of walk i: its start, then each link end
        e = path[i, : n_links[i]]
        i0, i1 = offsets[i], offsets[i + 1]
        xy[i0] = x0[e[0]], y0[e[0]]
        xy[i0 + 1:i1, 0], xy[i0 + 1:i1, 1] = x1[e], y1[e]
        d[i0] = 0
        d[i0 + 1:i1] = np.cumsum(length[e])
    return xy, d, offsets


# ------------------------------------------------------------------ animation

def trips(xy: np.ndarray, d: np.ndarray, offsets: np.ndarray, seed: int = 0) -> tuple[gpd.GeoDataFrame, pa.ListArray]:
    """Turn the walks into timed trips that loop without a seam.

    Every walk gets a start time in [0, period). Walks that run past the end of
    the loop are copied to one period earlier, so the last frame matches frame 0.
    Walk 0 starts at 0 and is always copied, so every layer built here starts at
    -period, which lets one Play widget drive all of them.
    """
    rng = np.random.default_rng(seed + 1)
    period, trail = PERIOD_S * 1000, TRAIL_S * 1000
    n = len(offsets) - 1
    start = rng.uniform(0, period, n)
    start[0] = 0
    duration = d[offsets[1:] - 1] / SPEED_KMS             # ms
    copy = start + duration + trail > period
    copy[0] = True

    walks = np.concatenate([np.arange(n), np.flatnonzero(copy)])
    t0 = np.concatenate([start, start[copy] - period])
    counts = np.diff(offsets)[walks]
    take = np.concatenate([np.arange(offsets[w], offsets[w + 1]) for w in walks])
    ts = (np.repeat(t0, counts) + d[take] / SPEED_KMS).round().astype(np.int64)
    new_offsets = np.concatenate([[0], np.cumsum(counts)]).astype(np.int32)

    geom = shapely.linestrings(xy[take], indices=np.repeat(np.arange(len(walks)), counts))
    gdf = gpd.GeoDataFrame(geometry=geom, crs=CRS).to_crs(4326)
    timestamps = pa.ListArray.from_arrays(pa.array(new_offsets), pa.array(ts, pa.timestamp("ms")))
    return gdf, timestamps


def particle_layer(links: gpd.GeoDataFrame, season: str, flows: pd.DataFrame | None = None,
                   n: int | None = None, colour: list[int] = (128, 212, 255, 235), width: float = 1.4,
                   seed: int = 0) -> TripsLayer:
    """Animated particles for one season; without flows every split is 1/k. width is in pixels."""
    fs = None if flows is None else flows[flows["season"] == season]
    xy, d, offsets = random_walks(links[links["season"] == season], n or N_PARTICLES, fs, seed=seed)
    gdf, timestamps = trips(xy, d, offsets, seed=seed)
    return TripsLayer.from_geopandas(
        gdf, get_timestamps=timestamps, get_color=list(colour), get_width=width,
        width_units="pixels", width_min_pixels=1.2, trail_length=TRAIL_S * 1000,
        fade_trail=True, cap_rounded=True, joint_rounded=True, pickable=False)


def play_widget(layers: list[TripsLayer]) -> widgets.Play:
    """A looping Play button that drives every particle layer in the browser.

    The layers all start at -period (see trips), so lonboard shows data time t at
    t + period + MIN_INTEGER_FLOAT32. The button loops over data time [0, period).
    """
    period = int(PERIOD_S * 1000)
    base = MIN_INTEGER_FLOAT32 + period
    step = round(1000 / FPS)
    play = widgets.Play(value=base, min=base, max=base + period - step, step=step,
                        interval=1000 / FPS, repeat=True, show_repeat=False,
                        layout=widgets.Layout(width="auto"))
    for layer in layers:
        layer._animation_link = widgets.jsdlink((play, "value"), (layer, "_current_time"))
    return play
