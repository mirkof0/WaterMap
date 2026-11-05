# Project Plans

> **The plan changed on 5 November 2026 (D036).** The project now has four phases, starting from a seasonal flow dataset. Anything from the earlier plan that the dataset does not use is deprecated.

## Phases

1. **Dataset: done.** A seasonal flow dataset for the whole Dutch network, `data/processed/flow_map.gpkg`, built by `scripts/build_flow_map.py`.
2. **Model: next.** I build an absorbing Markov chain model from the dataset. The absorbing states are the sea and inland basins, where water can be used, especially in summer (D041).
3. **Validation: none for now.**
4. **Visualization.** Maps of both the dataset and the model outputs.

## Phase 1: the dataset

CRS everywhere: EPSG:28992.

| Layer | Columns | Rows |
| --- | --- | --- |
| `links` | LinkID, xfrom, yfrom, xto, yto, season, LineString geometry | 29,431 winter, 30,839 summer |
| `basins` | BasinID, polygon geometry | 8,508 |
| `flows` | LinkID, flow_m3s, season | 57 winter, 78 summer |

The same script writes `flow_map_station_links.csv`, to check the snapping, and `flow_map.log` to `data/processed/`.

**Seasons (D019):** winter October-March, summer April-September, by the date of each measurement.

**Link direction by tag (D020):**
- `AfvAanv01` (supply only): summer only, with from and to swapped.
- `AfvAanv11` (drainage and supply): winter as drawn, summer with from and to swapped.
- All other tags, including `AfvAanv10`: both seasons as drawn.

**Flows:**
1. Clean each series up to 2025-01-01 00:00. Quality code 99, absolute values of 10,000 or more (D039) and empty values are missing. Daily means (`GEM24H`) are shifted back one day; raw series (`NVT`) are averaged to daily means.
2. Make one series per station group: `whole` rows by priority, else the signed sum of `net` rows, else the signed sum of `part` rows on days where all parts have a value (D015).
3. Take the seasonal mean of all daily values in 1989-2024.
4. Attach each group to the nearest link within 500 m. Flows are reported as positive; a negative mean is flipped and noted in the log.

Cases the specification left open are in D037.

**What the dataset is and isn't (D038):**
- Links are connections, not waterways. They are straight lines between node centres, so a station can snap to a link that looks unrelated, for example Lobith on `VL597_to_LSM46`.
- Only links with a station have a flow: 135 of the 60,270 link-season rows.
- 25 of the 87 station groups with data have under 180 days, mostly about 23 days from summer 2021. `flow_map_station_links.csv` has the day counts.
- Two groups are further than 500 m from any link, so they have no flow.

## Phase 2: the model

An absorbing Markov chain built from the dataset. Assumptions carried over as a starting point: water moves between units as an absorbing Markov chain (D001), with perfect mixing and a steady state within each season (D002). There are two kinds of absorbing state (D041): the sea, which absorbs all water reaching it (D003), and inland basins, where water can be used, especially in summer. Sea water coming in isn't tracked (D004).

Points to settle when building it:
- The `links` layer has no node IDs or tags, so nodes have to be identified from the link coordinates.
- Nothing in the dataset marks which nodes are the sea or abroad.
- Which inland basins absorb water isn't decided, nor whether the set differs by season, and nothing in the dataset marks them. An absorbing state keeps all the water that reaches it, so a basin that uses only part of its water needs another approach, such as a separate use state.
- About 110 nodes have no outgoing link, and the network has 67 separate pieces. Every unit needs a path to an absorbing state, or I - T is singular.

## Open items

- Confirm how the dataset handles the cases the specification left open (D037).
- Ask the data provider about the licence of the KRW-Verkenner files.
