"""Build the seasonal flow dataset: data/processed/flow_map.gpkg.

Layers (EPSG:28992):
    links   LinkID, xfrom, yfrom, xto, yto, season, LineString geometry
    basins  BasinID, polygon geometry
    flows   LinkID, flow_m3s, season (no geometry)

Also writes data/processed/flow_map_station_links.csv, to check the snapping, and
data/processed/flow_map.log. Reads data/raw and config only.

Choices the specification leaves open (D037):
    - Registry rows with no series file count as absent, so a group whose whole
      rows have no data uses its net or part rows instead.
    - Whole rows tied on priority: the one with the most days first, the others
      fill its gaps.
    - Part or net rows with no sign count as +1.
    - A flow on a link with no row in that season is dropped.
    - Two groups on one link in one season: the closest group is kept.

Usage (from the repo root, in geo_env2):
    python scripts/build_flow_map.py
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
from shapely.geometry import LineString

CRS = "EPSG:28992"
VALUE = "Meetwaarde.Waarde_Numeriek"
QUALITY = "WaarnemingMetadata.Kwaliteitswaardecode"
FIRST_DAY, LAST_DAY = pd.Timestamp("1989-01-01"), pd.Timestamp("2024-12-31")
MAX_SNAP_M = 500
MAX_VALID_M3S = 10000         # larger absolute values count as errors (D039)
SEASONS = ("winter", "summer")
SUMMER_MONTHS = range(4, 10)    # April-September; October-March is winter

log = logging.getLogger("flow_map")


# --------------------------------------------------------------------------- #
# Layers 1 and 2
# --------------------------------------------------------------------------- #

def read_links(raw: Path) -> gpd.GeoDataFrame:
    return gpd.read_file(f"zip://{raw}/Links.zip!Links_LKM24_GIS.shp").set_crs(CRS, allow_override=True)


def build_links(links: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """One row per link per season in which it carries water."""
    drawn = pd.DataFrame({"LinkID": links["LinkId"], "Tag": links["Tag"],   # coordinates are text in the file
                          "xfrom": pd.to_numeric(links["x_from"]), "yfrom": pd.to_numeric(links["y_from"]),
                          "xto": pd.to_numeric(links["x_to"]), "yto": pd.to_numeric(links["y_to"])})
    winter = drawn[drawn["Tag"] != "AfvAanv01"].assign(season="winter")
    summer = drawn.assign(season="summer")
    flip = summer["Tag"].isin(["AfvAanv01", "AfvAanv11"])
    summer.loc[flip, ["xfrom", "yfrom", "xto", "yto"]] = (
        summer.loc[flip, ["xto", "yto", "xfrom", "yfrom"]].to_numpy())
    rows = pd.concat([winter, summer], ignore_index=True).drop(columns="Tag")
    geometry = [LineString([(a, b), (c, d)]) for a, b, c, d in
                zip(rows["xfrom"], rows["yfrom"], rows["xto"], rows["yto"])]
    return gpd.GeoDataFrame(rows, geometry=geometry, crs=CRS)


def build_basins(raw: Path) -> gpd.GeoDataFrame:
    basins = gpd.read_file(f"zip://{raw}/KrwLdS_Basins_011.zip!KrwLdS_Basins_011.shp")
    basins = basins.set_crs(CRS, allow_override=True)   # no .prj in the archive
    return basins[["NodeID", "geometry"]].rename(columns={"NodeID": "BasinID"})


# --------------------------------------------------------------------------- #
# Station series
# --------------------------------------------------------------------------- #

def clean_series(path: Path, method: str) -> pd.Series:
    """Daily means in 1989-2024, indexed by date."""
    df = pd.read_parquet(path, columns=[VALUE, QUALITY])
    df = df[df.index <= pd.Timestamp("2025-01-01 00:00", tz=df.index.tz)]
    bad = df[QUALITY].astype(str).str.strip().eq("99") | df[VALUE].abs().ge(MAX_VALID_M3S)
    values = df[VALUE].mask(bad).dropna()
    if method == "GEM24H":      # stamped at the end of the day
        values.index = values.index - pd.Timedelta(days=1)
    daily = values.groupby(values.index.floor("D").tz_localize(None)).mean()
    return daily[(daily.index >= FIRST_DAY) & (daily.index <= LAST_DAY)]


def group_series(rows: pd.DataFrame, series: dict[str, pd.Series]) -> tuple[pd.Series, pd.DataFrame, str]:
    """One daily series for a station group: the series, the rows used and the route."""
    rows = rows[rows["code"].isin(series) & rows["code"].map(lambda c: c in series and len(series[c]) > 0)]
    if rows.empty:
        return pd.Series(dtype=float), rows, "no data"

    whole = rows[rows["kind"] == "whole"]
    if not whole.empty:
        whole = whole.assign(_days=whole["code"].map(lambda c: len(series[c])))
        whole = whole.sort_values(["priority", "_days"], ascending=[True, False], na_position="last")
        if whole["priority"].duplicated().any():
            log.info("TIED PRIORITY %s: filled in order of most days: %s",
                     whole["group_id"].iat[0], ", ".join(whole["code"]))
        daily = series[whole["code"].iat[0]]
        for code in whole["code"].iloc[1:]:
            daily = daily.combine_first(series[code])
        return daily, whole.drop(columns="_days"), "whole"

    used = rows[rows["kind"] == "net"]
    route = "net"
    if used.empty:
        used, route = rows[rows["kind"] == "part"], "part"
    missing = used["sign"].isna()
    if missing.any():
        log.info("NO SIGN %s: counted as +1: %s", used["group_id"].iat[0], ", ".join(used.loc[missing, "code"]))
    table = pd.concat({r.code: series[r.code] * (1.0 if pd.isna(r.sign) else r.sign)
                       for r in used.itertuples()}, axis=1)
    if route == "net":
        return table.sum(axis=1, min_count=1).dropna(), used, route
    return table.dropna().sum(axis=1), used, route     # parts: only days where all have a value


def build_groups(root: Path) -> pd.DataFrame:
    """One row per station group with data: seasonal means, day counts and coordinates."""
    reg = pd.read_csv(root / "config/rws_stations.csv")
    reg = reg[reg["include"] == "yes"]
    series = {}
    for r in reg.itertuples():
        path = root / f"data/raw/rws/series/{r.code}__{r.method}.parquet"
        if path.exists():
            series[r.code] = clean_series(path, r.method)
    log.info("%d registry rows, %d with a series file", len(reg), len(series))

    records, empty = [], []
    for group_id, rows in reg.groupby("group_id", sort=True):
        daily, used, route = group_series(rows, series)
        if daily.empty:
            empty.append(group_id)
            continue
        summer = daily.index.month.isin(SUMMER_MONTHS)
        records.append({
            "group_id": group_id, "codes": ";".join(used["code"]), "route": route,
            "x": used["x_rd"].mean(), "y": used["y_rd"].mean(),
            "mean_winter": daily[~summer].mean(), "mean_summer": daily[summer].mean(),
            "n_days_winter": int((~summer).sum()), "n_days_summer": int(summer.sum()),
        })
    log.info("%d groups with data; %d without: %s", len(records), len(empty), ", ".join(empty))
    return pd.DataFrame(records)


# --------------------------------------------------------------------------- #
# Layer 3
# --------------------------------------------------------------------------- #

def snap_groups(groups: pd.DataFrame, links: gpd.GeoDataFrame) -> pd.DataFrame:
    """Attach each group to the nearest link within MAX_SNAP_M."""
    points = gpd.GeoDataFrame(groups[["group_id"]], crs=CRS,
                              geometry=gpd.points_from_xy(groups["x"], groups["y"]))
    lines = links[["LinkId", "Tag", "geometry"]].rename(columns={"LinkId": "LinkID"})
    hit = gpd.sjoin_nearest(points, lines, how="left", max_distance=MAX_SNAP_M, distance_col="distance_m")
    ties = hit[hit.duplicated("group_id", keep=False)]
    if not ties.empty:
        log.info("SNAP TIES: %d groups equally near several links; lowest LinkID kept: %s",
                 ties["group_id"].nunique(), ", ".join(sorted(ties["group_id"].unique())))
    hit = hit.sort_values(["group_id", "LinkID"]).drop_duplicates("group_id")
    out = groups.merge(hit[["group_id", "LinkID", "Tag", "distance_m"]], on="group_id")
    far = out[out["LinkID"].isna()]
    log.info("%d groups snapped; %d further than %d m from any link: %s",
             out["LinkID"].notna().sum(), len(far), MAX_SNAP_M, ", ".join(far["group_id"]))
    log.info("Tags of the snapped links: %s", out["Tag"].value_counts().to_dict())
    return out


def build_flows(snapped: pd.DataFrame, links_layer: gpd.GeoDataFrame) -> pd.DataFrame:
    """Positive seasonal mean per link; a negative mean is flipped and logged."""
    carries = set(zip(links_layer["LinkID"], links_layer["season"]))
    rows = []
    for r in snapped[snapped["LinkID"].notna()].itertuples():
        for season in SEASONS:
            mean = getattr(r, f"mean_{season}")
            if pd.isna(mean):
                continue
            if (r.LinkID, season) not in carries:
                log.info("DROPPED %s %s: link %s (%s) has no row in this season", r.group_id, season, r.LinkID, r.Tag)
                continue
            if mean < 0:
                log.info("SIGN FLIPPED %s %s link %s: mean %.3f m3/s", r.group_id, season, r.LinkID, mean)
            rows.append({"LinkID": r.LinkID, "flow_m3s": abs(float(mean)), "season": season,
                         "group_id": r.group_id, "distance_m": r.distance_m})
    flows = pd.DataFrame(rows).sort_values(["LinkID", "season", "distance_m"])
    dupes = flows[flows.duplicated(["LinkID", "season"], keep=False)]
    for (link, season), block in dupes.groupby(["LinkID", "season"]):
        log.info("SAME LINK %s %s: kept %s, dropped %s", link, season, block["group_id"].iat[0],
                 ", ".join(block["group_id"].iloc[1:]))
    flows = flows.drop_duplicates(["LinkID", "season"])
    flows["flow_m3s"] = flows["flow_m3s"].round(3)
    return flows[["LinkID", "flow_m3s", "season"]].reset_index(drop=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", type=Path, default=Path("."))
    args = ap.parse_args()
    root = args.root
    out = root / "data/processed"
    out.mkdir(parents=True, exist_ok=True)

    logging.basicConfig(level=logging.INFO, format="%(message)s", handlers=[
        logging.FileHandler(out / "flow_map.log", mode="w", encoding="utf-8"), logging.StreamHandler()])

    raw_links = read_links(root / "data/raw")
    links = build_links(raw_links)
    basins = build_basins(root / "data/raw")
    groups = build_groups(root)
    snapped = snap_groups(groups, raw_links)
    flows = build_flows(snapped, links)

    gpkg = out / "flow_map.gpkg"
    gpkg.unlink(missing_ok=True)
    pyogrio.write_dataframe(links, gpkg, layer="links", driver="GPKG")
    pyogrio.write_dataframe(basins, gpkg, layer="basins", driver="GPKG", append=True)
    pyogrio.write_dataframe(flows, gpkg, layer="flows", driver="GPKG", append=True)

    table = snapped.rename(columns={"codes": "code"})[
        ["group_id", "code", "LinkID", "distance_m", "n_days_winter", "n_days_summer"]].copy()
    table["distance_m"] = table["distance_m"].round(1)
    table.to_csv(out / "flow_map_station_links.csv", index=False)

    counts = links["season"].value_counts().to_dict()
    log.info("links: %s | basins: %d | flows: %s", counts, len(basins), flows["season"].value_counts().to_dict())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
