"""Draft and check the Rijkswaterstaat station registry.

The registry (config/rws_stations.csv) has one row per discharge station:

    group_id   the measurement point or structure the station belongs to
    kind       whole | part | net
    sign       +1 / -1 for parts and net balances (into / out of the structure)
    priority   for 'whole' rows in one group: 1 is used first, 2 fills the gaps
    include    yes | no  (download and keep the series; yes for every row by default)

All series are kept (decision D015). Stations in one group may overlap, so
the rule "net balance or sum of complete parts, never both" is applied where a
series is used: in Phase 2 and 3, each link takes exactly one flow value from
its group. The check reports overlapping groups as warnings, not errors.

Draft mode reads the saved catalogue, keeps one series per station (daily mean
first, raw values second), groups stations closer than CLUSTER_DISTANCE_M,
guesses kind/sign/priority from the names, and writes
config/rws_stations_draft.csv. Review the draft by hand, then save it as
config/rws_stations.csv. The script never writes that file itself.

Check mode tests the reviewed registry against the catalogue. It exits with
code 1 on errors (missing, extra or duplicate codes, invalid values) and only
prints warnings for overlapping groups, missing signs or priorities.

Usage (from the repo root):
    python scripts/make_rws_registry.py --catalogue data/raw/rws/catalogue_locations.csv
    python scripts/make_rws_registry.py --catalogue data/raw/rws/catalogue_locations.csv --check
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from pyproj import Transformer

CLUSTER_DISTANCE_M = 150       # closer than this: same structure (draft)
NAME_CHECK_DISTANCE_M = 2000   # same place name within this: flag for review

# Processing methods to keep, in order of preference: daily mean, then raw values.
METHOD_PREFERENCE = {"GEM24H": 0, "NVT": 1}

# Words in a station's name or description that mark one part of a structure.
PART_WORDS = (
    "pomp", "gemaal", "schuif", "klep", "kolk", "schutten", "spui", "inlaat",
    "uitlaat", "aflaat", "aftapduiker", "overstort", "bypass",
    "voedingskanaal", "malen",
)

REGISTRY_COLUMNS = [
    "code", "group_id", "kind", "sign", "priority", "include",
    "review", "review_reason", "note",
    "name", "description", "method", "unit", "lat", "lon", "x_rd", "y_rd",
]


# --------------------------------------------------------------------------- #
# Catalogue
# --------------------------------------------------------------------------- #

def load_discharge_stations(path: Path) -> pd.DataFrame:
    """Measured discharge in m3/s from the saved catalogue, one row per station."""
    cat = pd.read_csv(path, sep=None, engine="python", dtype=str)
    if "Code" not in cat.columns:  # index saved without a name
        cat = cat.rename(columns={cat.columns[0]: "Code"})

    keep = (
        cat["Grootheid.Code"].eq("Q")
        & cat["ProcesType"].eq("meting")
        & cat["Eenheid.Code"].eq("m3/s")
        & cat["Groepering.Code"].fillna("").eq("")
        & cat["WaardeBewerkingsMethode.Code"].isin(list(METHOD_PREFERENCE))
    )
    q = cat.loc[keep].copy()
    q["_rank"] = q["WaardeBewerkingsMethode.Code"].map(METHOD_PREFERENCE)
    q = q.sort_values(["Code", "_rank"]).drop_duplicates("Code")

    to_rd = Transformer.from_crs("EPSG:4258", "EPSG:28992", always_xy=True)
    lat = q["Lat"].astype(float).to_numpy()
    lon = q["Lon"].astype(float).to_numpy()
    x, y = to_rd.transform(lon, lat)

    return pd.DataFrame({
        "code": q["Code"].to_numpy(),
        "name": q["Naam"].fillna("").to_numpy(),
        "description": q["Omschrijving"].fillna("").to_numpy(),
        "method": q["WaardeBewerkingsMethode.Code"].to_numpy(),
        "unit": q["Eenheid.Code"].to_numpy(),
        "lat": lat, "lon": lon,
        "x_rd": np.round(x, 1), "y_rd": np.round(y, 1),
    }).reset_index(drop=True)


# --------------------------------------------------------------------------- #
# Draft
# --------------------------------------------------------------------------- #

def cluster_labels(x: np.ndarray, y: np.ndarray, max_dist: float) -> np.ndarray:
    """Connected components of 'closer than max_dist' (single linkage)."""
    near = np.hypot(x[:, None] - x[None, :], y[:, None] - y[None, :]) <= max_dist
    labels = np.full(len(x), -1)
    k = 0
    for start in range(len(x)):
        if labels[start] >= 0:
            continue
        labels[start] = k
        stack = [start]
        while stack:
            i = stack.pop()
            for j in np.flatnonzero(near[i] & (labels < 0)):
                labels[j] = k
                stack.append(j)
        k += 1
    return labels


def group_name(codes: list[str]) -> str:
    """Shared leading part of the codes, or the shortest code."""
    common = []
    for segment in zip(*(c.split(".") for c in codes)):
        if len(set(segment)) > 1:
            break
        common.append(segment[0])
    name = ".".join(common) if common else min(codes, key=len)
    return name.replace(".", "_")


def draft_kind(text: str, group_size: int) -> str:
    if "nettobalans" in text:
        return "net"
    if group_size > 1 and any(w in text for w in PART_WORDS):
        return "part"
    return "whole"


def draft_sign(text: str, kind: str) -> float:
    flat = text.replace(" ", "")
    if kind == "net":
        if "nettobalansin" in flat:
            return 1.0
        if "nettobalansuit" in flat:
            return -1.0
    if kind == "part":
        if "uitlaat" in flat or "aflaat" in flat:
            return -1.0
        if "inlaat" in flat:
            return 1.0
    return np.nan


def build_draft(stations: pd.DataFrame) -> pd.DataFrame:
    reg = stations.copy()
    reg["_group"] = cluster_labels(reg["x_rd"].to_numpy(), reg["y_rd"].to_numpy(),
                                   CLUSTER_DISTANCE_M)
    size = reg.groupby("_group")["code"].transform("size")
    text = (reg["name"] + " " + reg["description"]).str.lower()

    names = reg.groupby("_group")["code"].apply(lambda c: group_name(list(c)))
    reg["group_id"] = reg["_group"].map(names)
    reg["kind"] = [draft_kind(t, s) for t, s in zip(text, size)]
    reg["sign"] = [draft_sign(t, k) for t, k in zip(text, reg["kind"])]
    reg["priority"] = np.where(
        reg["kind"].eq("whole"),
        np.where(reg["description"].str.lower().str.contains("voorheen"), 2, 1),
        np.nan,
    )
    reg["include"] = "yes"
    reg["review"] = size > 1
    reg["review_reason"] = ""
    reg["note"] = ""

    for _, idx in reg.groupby("_group").groups.items():
        g = reg.loc[idx]
        kinds = set(g["kind"])
        reasons = []
        if len(g) > 1:
            reasons.append(f"{len(g)} stations within {CLUSTER_DISTANCE_M} m")
        if len(kinds) > 1:
            reasons.append(f"mixes {'/'.join(sorted(kinds))}: overlapping series, "
                           "pick one value per link when used")
        whole_first = g[(g["kind"] == "whole") & (g["priority"] == 1)]
        if len(whole_first) > 1:
            reasons.append("several whole series: separate channels or successors?")
        if g.loc[g["kind"].isin(["part", "net"]), "sign"].isna().any():
            reasons.append("sign missing")
        reg.loc[g.index, "review_reason"] = "; ".join(reasons)

    # Same place name in another group nearby: a renamed or moved station
    # ("voorheen" = formerly), another part of the same structure, or a
    # separate channel. Only a person can tell, so flag it.
    first = reg["code"].str.split(".").str[0]
    x, y = reg["x_rd"].to_numpy(), reg["y_rd"].to_numpy()
    dist = np.hypot(x[:, None] - x[None, :], y[:, None] - y[None, :])
    labels = reg["_group"].to_numpy()
    for i in range(len(reg)):
        twins = np.flatnonzero((first.to_numpy() == first.iat[i])
                               & (labels != labels[i])
                               & (dist[i] <= NAME_CHECK_DISTANCE_M))
        if len(twins):
            others = ", ".join(reg["code"].iloc[twins])
            reason = f"same name within {NAME_CHECK_DISTANCE_M} m: {others}"
            old = reg["review_reason"].iat[i]
            reg.iat[i, reg.columns.get_loc("review_reason")] = f"{old}; {reason}" if old else reason
            reg.iat[i, reg.columns.get_loc("review")] = True

    # Group ids must be unique across clusters: fall back to the shortest code,
    # then to a numbered suffix.
    for gid in reg.loc[reg.groupby("group_id")["_group"].transform("nunique") > 1, "group_id"].unique():
        for idx in reg[reg["group_id"] == gid].groupby("_group").groups.values():
            reg.loc[idx, "group_id"] = min(reg.loc[idx, "code"], key=len).replace(".", "_")
    dup = reg.groupby("group_id")["_group"].transform("nunique") > 1
    reg.loc[dup, "group_id"] = reg.loc[dup, "group_id"] + "_" + reg.loc[dup, "_group"].astype(str)

    reg = reg.sort_values(["group_id", "kind", "code"])
    return reg[REGISTRY_COLUMNS]


# --------------------------------------------------------------------------- #
# Check
# --------------------------------------------------------------------------- #

def check_registry(reg: pd.DataFrame,
                   catalogue_codes: set[str]) -> tuple[list[str], list[str]]:
    """Errors and warnings for a reviewed registry.

    Errors break the registry: every catalogue code must appear exactly once,
    with valid values. Warnings mark groups whose series overlap or are not
    fully described yet; they matter only where a series is used (Phase 2-3).
    """
    errors, warnings = [], []
    codes = reg["code"]
    if codes.duplicated().any():
        errors.append(f"codes listed twice: {sorted(codes[codes.duplicated()])}")
    missing = catalogue_codes - set(codes)
    if missing:
        errors.append(f"catalogue codes missing from the registry: {sorted(missing)}")
    extra = set(codes) - catalogue_codes
    if extra:
        errors.append(f"registry codes not in the catalogue: {sorted(extra)}")
    if not reg["include"].isin(["yes", "no"]).all():
        errors.append("include must be 'yes' or 'no'")
    if not reg["kind"].isin(["whole", "part", "net"]).all():
        errors.append("kind must be 'whole', 'part' or 'net'")
    if reg["group_id"].fillna("").eq("").any():
        errors.append("empty group_id")

    used = reg[reg["include"] == "yes"]
    for gid, g in used.groupby("group_id"):
        if g["kind"].nunique() > 1:
            warnings.append(f"{gid}: mixes {sorted(set(g['kind']))}; "
                            "pick one value per link when used")
        signed = g[g["kind"].isin(["part", "net"])]
        if signed["sign"].isna().any():
            warnings.append(f"{gid}: part or net rows without a sign")
        whole = g[g["kind"] == "whole"]
        if whole["priority"].isna().any() or whole["priority"].duplicated().any():
            warnings.append(f"{gid}: whole rows without unique priorities")
    return errors, warnings


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--catalogue", type=Path, required=True,
                    help="saved Rijkswaterstaat catalogue (ddlpy.locations() as CSV)")
    ap.add_argument("--config-dir", type=Path, default=Path("config"))
    ap.add_argument("--check", action="store_true",
                    help="check config/rws_stations.csv instead of writing a draft")
    args = ap.parse_args()

    stations = load_discharge_stations(args.catalogue)
    final = args.config_dir / "rws_stations.csv"

    if args.check:
        if not final.exists():
            print(f"{final} does not exist yet. Review the draft and save it there.")
            return 1
        errors, warnings = check_registry(pd.read_csv(final), set(stations["code"]))
        for w in warnings:
            print("WARNING:", w)
        for e in errors:
            print("ERROR:", e)
        print(f"{len(errors)} error(s), {len(warnings)} warning(s).")
        return 1 if errors else 0

    draft = build_draft(stations)
    args.config_dir.mkdir(parents=True, exist_ok=True)
    out = args.config_dir / "rws_stations_draft.csv"
    draft.to_csv(out, index=False)

    print(f"{len(draft)} stations, {draft['group_id'].nunique()} groups, "
          f"{draft['review'].sum()} rows to review -> {out}")
    if final.exists():
        print(f"Note: {final} exists and was not touched. Run with --check to test it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())