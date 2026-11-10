"""Export the hitting-probability map for the static web version in docs/.

    python scripts/export_web.py

Reads data/processed through hitting_map.load and writes:

- docs/data/basins.json      basin polygons (simplified, lon/lat, 5 decimals) with id and type
- docs/data/lines_<s>.bin    virtual links and LKM24 links as line segments, Float32 lon/lat
- docs/data/trips_<s>.bin    particle trips for both networks (flow_particles.py)
- docs/data/h_<s>.bin        each start basin's row of H_full, kept to h >= 0.1 % and stored
                             as polygon index (uint16) plus a log-scale byte; the exits and
                             the reach and source counts are stored exactly. The browser
                             builds a basin's column ("where it comes from") from these rows
- docs/data/meta.json        where every array sits in the .bin files, plus colours and settings
- docs/img/hero.png          the Lobith example, winter and summer, for the landing page and README

The browser colours polygon j of a start's row with byte q in 1..255, which stands for
h = 10 ** (-3 + 3 * (q - 1) / 254): the same log scale from 0.1 % to 100 % as hitting_map.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import shapely

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flow_particles as fp  # noqa: E402
import hitting_map as hm  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
TOP_EXITS = 6


class _Bin:
    """Collects typed arrays into one binary file, each aligned to 4 bytes."""

    def __init__(self):
        self.parts, self.index, self.size = [], {}, 0

    def add(self, name, arr):
        arr = np.ascontiguousarray(arr)
        self.index[name] = {"offset": self.size, "length": int(arr.size), "dtype": arr.dtype.name}
        raw = arr.tobytes()
        raw += b"\0" * (-len(raw) % 4)
        self.parts.append(raw)
        self.size += len(raw)

    def write(self, path):
        Path(path).write_bytes(b"".join(self.parts))
        return self.index


def _lonlat(points_xy: np.ndarray) -> np.ndarray:
    """RD New x, y to lon, lat."""
    import pyproj
    t = pyproj.Transformer.from_crs(hm.CRS, 4326, always_xy=True)
    lon, lat = t.transform(points_xy[:, 0], points_xy[:, 1])
    return np.column_stack([lon, lat])


def _segments(lines) -> np.ndarray:
    """Two-point lines to Float32 [lon0, lat0, lon1, lat1] per line."""
    g = lines.geometry.values
    a = _lonlat(shapely.get_coordinates(shapely.get_point(g, 0)))
    b = _lonlat(shapely.get_coordinates(shapely.get_point(g, -1)))
    return np.hstack([a, b]).astype(np.float32).ravel()


def _trips(links, season, flows=None, seed=0):
    """Particle trips for one network and season: start indices, lon/lat path, timestamps in ms."""
    xy, d, offsets = fp.random_walks(links[links["season"] == season], fp.N_PARTICLES,
                                     None if flows is None else flows[flows["season"] == season], seed=seed)
    gdf, timestamps = fp.trips(xy, d, offsets, seed=seed)
    g = gdf.geometry.values
    starts = np.concatenate([[0], np.cumsum(shapely.get_num_coordinates(g))]).astype(np.uint32)
    path = shapely.get_coordinates(g).astype(np.float32).ravel()
    ts = timestamps.flatten().cast("int64").to_numpy().astype(np.float32)
    return starts, path, ts


def _rows(H, states, n_t, ids):
    """Each polygon's row of H_full in polygon order, compressed for the browser."""
    n = len(ids)
    pos = states.get_indexer(ids)
    poly_of_col = np.full(len(states), -1)
    poly_of_col[pos] = np.arange(n)
    sea_col = states.get_loc(hm.SEA)

    R = H[pos].tocsr()
    R.sort_indices()
    row = np.repeat(np.arange(n), np.diff(R.indptr))
    col, val = R.indices, R.data
    poly = poly_of_col[col]

    sea = np.zeros(n, np.float32)
    sea[row[col == sea_col]] = val[col == sea_col]

    keep = (poly >= 0) & (val >= hm.H_MIN)
    q = np.round(1 + 254 * hm._scale(val[keep])).astype(np.uint8)
    offsets = np.concatenate([[0], np.cumsum(np.bincount(row[keep], minlength=n))]).astype(np.uint32)
    reached = (poly >= 0) & (val >= hm.REACHED)
    reach = (np.bincount(row[reached], minlength=n) - 1).astype(np.uint16)       # minus the start itself
    sources = (np.bincount(poly[reached], minlength=n) - 1).astype(np.uint16)    # the same, down a column

    # Inland exits: absorbing columns other than SEA, exactly, top TOP_EXITS per row.
    ex = (col >= n_t) & (col != sea_col) & (val > 0)
    e = pd.DataFrame({"row": row[ex], "poly": poly[ex], "val": val[ex]}).sort_values(["row", "val"],
                                                                                     ascending=[True, False])
    n_exits = np.bincount(e["row"], minlength=n).astype(np.uint16)
    e = e[e.groupby("row").cumcount() < TOP_EXITS]
    slot = e["row"].to_numpy() * TOP_EXITS + e.groupby("row").cumcount().to_numpy()
    top_poly = np.full(n * TOP_EXITS, 65535, np.uint16)
    top_val = np.zeros(n * TOP_EXITS, np.float32)
    top_poly[slot], top_val[slot] = e["poly"].to_numpy(), e["val"].to_numpy()

    return {"offsets": offsets, "idx": poly[keep].astype(np.uint16), "q": q, "sea": sea, "reach": reach,
            "sources": sources, "absorbing": (pos >= n_t).astype(np.uint8), "n_exits": n_exits, "top_poly": top_poly, "top_val": top_val}


def hero_image(basins, flow_links, data, start, path):
    """Winter and summer from one start, side by side, in the dashboard's colours."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection

    bg = "#0b1016"
    ids = basins["BasinID"].to_numpy()
    fig, axes = plt.subplots(1, 2, figsize=(12, 7.6), dpi=170, facecolor=bg)
    fig.subplots_adjust(left=0.01, right=0.99, top=0.99, bottom=0.01, wspace=0.0)
    for ax, s in zip(axes, hm.SEASONS):
        states = data["states"][s]
        row = data["H"][s][states.get_loc(start)].toarray().ravel()
        v = row[states.get_indexer(ids)]
        fill = np.tile(np.array(hm.BASIN_FILL, float) / 255, (len(v), 1))
        fill[:, 3] = 1
        on = v >= hm.H_MIN
        fill[on] = hm._ramp(hm._scale(v[on]), 255) / 255
        ax.set_facecolor(bg)
        basins.plot(ax=ax, color=fill, edgecolor=(0.51, 0.63, 0.75, 0.10), linewidth=0.15)
        net = flow_links[flow_links["season"] == s].geometry
        ax.add_collection(LineCollection([np.asarray(c.coords) for c in net], colors=[(0.27, 0.55, 0.86, 0.22)],
                                         linewidths=0.25))
        basins[basins["BasinID"] == start].boundary.plot(ax=ax, color="white", linewidth=1.2)
        ax.text(0.04, 0.96, s.capitalize(), transform=ax.transAxes, color="#dbe4ee", fontsize=15,
                fontweight="bold", va="top")
        ax.set_axis_off()
        ax.set_aspect("equal")
        x0, y0, x1, y1 = basins.total_bounds
        ax.set_xlim(x0 - 4000, x1 + 4000)
        ax.set_ylim(y0 - 4000, y1 + 4000)
    fig.savefig(path, facecolor=bg)
    plt.close(fig)


def export(processed=ROOT / "data/processed", out=ROOT / "docs", start="990682"):
    out = Path(out)
    (out / "data").mkdir(parents=True, exist_ok=True)
    (out / "img").mkdir(parents=True, exist_ok=True)
    data = hm.load(processed)

    # Basins: the same simplified polygons as the notebook map, without the sea (D048).
    land = data["basins"][data["basins"]["BasinID"] != hm.SEA].reset_index(drop=True)
    simple = hm._simplify(land[["BasinID", "basin_type", "geometry"]])
    ids = simple["BasinID"].astype(str).to_numpy()
    lonlat = simple.to_crs(4326)
    lonlat["geometry"] = shapely.transform(lonlat.geometry.values, lambda c: np.round(c, 5))
    features = json.loads(lonlat.to_json(drop_id=True))["features"]
    for f in features:
        p = f["properties"]
        f["properties"] = {"id": p["BasinID"], "t": p["basin_type"][0]}             # t: i(nland) or c(oastal)
    (out / "data/basins.json").write_text(json.dumps({"type": "FeatureCollection", "features": features},
                                                     separators=(",", ":")), encoding="utf-8")

    links = data["links"]
    virtual = links[(links["source_basin"] != hm.SEA) & (links["target_basin"] != hm.SEA)]
    meta = {"seasons": list(hm.SEASONS), "start": start, "n_basins": len(ids), "top_exits": TOP_EXITS,
            "h_min": hm.H_MIN, "reached": hm.REACHED, "ramp": hm.RAMP, "basin_fill": hm.BASIN_FILL,
            "basin_line": hm.BASIN_LINE, "virtual": hm.VIRTUAL, "network": hm.NETWORK,
            "particle_virtual": hm.PARTICLE_VIRTUAL, "particle_flow": hm.PARTICLE_FLOW,
            "period_ms": fp.PERIOD_S * 1000, "trail_ms": fp.TRAIL_S * 1000, "view": hm.VIEW,
            "files": {}, "stats": {}}
    for s in hm.SEASONS:
        lines = _Bin()
        lines.add("virtual", _segments(virtual[virtual["season"] == s]))
        lines.add("network", _segments(data["flow_links"][data["flow_links"]["season"] == s]))
        meta["files"][f"lines_{s}"] = lines.write(out / f"data/lines_{s}.bin")

        trips = _Bin()
        for name, arrays in (("virtual", _trips(virtual, s, seed=1)),
                             ("flow", _trips(data["flow_links"], s, data["flows"]))):
            for part, arr in zip(("starts", "path", "ts"), arrays):
                trips.add(f"{name}_{part}", arr)
        meta["files"][f"trips_{s}"] = trips.write(out / f"data/trips_{s}.bin")

        rows = _rows(data["H"][s], data["states"][s], data["n_transient"][s], ids)
        h = _Bin()
        for name, arr in rows.items():
            h.add(name, arr)
        meta["files"][f"h_{s}"] = h.write(out / f"data/h_{s}.bin")
        meta["stats"][s] = {"virtual_links": int((virtual["season"] == s).sum()),
                            "inland_absorbing": int(rows["absorbing"].sum()),
                            "kept_entries": int(rows["offsets"][-1])}

    (out / "data/meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    hero_image(simple, data["flow_links"], data, start, out / "img/hero.png")
    return meta


if __name__ == "__main__":
    m = export()
    sizes = {p.name: round(p.stat().st_size / 1e6, 1) for p in sorted((ROOT / "docs/data").iterdir())}
    print("written (MB):", sizes)
    print("stats:", m["stats"])
