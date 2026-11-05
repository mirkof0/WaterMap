# Water Map of the Netherlands

A personal portfolio project. It builds a seasonal flow dataset for the Dutch surface water network, models water movement on that network as an absorbing Markov chain, and maps both. The goal is a clear, honest, well-documented result that an outsider understands in ten seconds, not a production hydrological model.

> **The plan changed on 5 November 2026 (D036).** Anything from the earlier plan that the dataset does not use is deprecated. Don't reintroduce it unless I ask.

## How to work on this project

- **Be pragmatic.** This is a personal project, so a degree of flexibility is fine. Don't be nit-picky with data cleaning. Prefer a simple, reasonable rule plus a row in `decisions.csv` over chasing every edge case. Flag oddities and move on unless they change the results.
- **Warnings are not blockers.** Only stop for things that would clearly break the model (for example a water unit with no path to an absorbing state, which makes I - T singular).
- **Log every manual choice** in `decisions.csv` (id, date, phase, scope, item, decision, reason, status). Statuses: `decided`, `proposed`, `open`. Check it before proposing something that may already be settled.
- **I write most of the code myself.** Explain what to do and why. Write code when I ask for it, keep it short, and put reusable logic in `scripts/` (later `src/`), not in notebooks.
- **Never edit `data/raw/`.** Everything else must be rebuildable from it by code.

## The plan (details in Plans.md)

1. **Dataset: done.** `data/processed/flow_map.gpkg`, built by `scripts/build_flow_map.py`.
2. **Model: next.** I build an absorbing Markov chain model from the dataset. The absorbing states are the sea and inland basins, where water can be used, especially in summer (D041).
3. **Validation: none for now.**
4. **Visualization.** Maps of both the dataset and the model outputs.

## Repo layout

| Path | Contents |
| --- | --- |
| `Plans.md` | The phases and the dataset on one page |
| `decisions.csv` | Modelling and data decisions still in force, with status |
| `data/raw/` | Downloads as received, never edited |
| `data/processed/` | `flow_map.gpkg`, `flow_map_station_links.csv`, `flow_map.log` |
| `config/rws_stations.csv` | Rijkswaterstaat station registry: machine-drafted, not hand-reviewed |
| `scripts/build_flow_map.py` | Builds everything in `data/processed/` |
| `notebooks/phase1.ipynb` | Maps of the basins, the raw links and the stations behind the flows |

Environment: Windows, conda env `geo_env2` for everything. CRS everywhere: EPSG:28992 (RD New).

## The dataset

Three layers in `flow_map.gpkg`:

- `links`: LinkID, xfrom, yfrom, xto, yto, season, LineString geometry. One row per link per season in which it carries water.
- `basins`: BasinID (NodeID from the basin file), polygon geometry.
- `flows`: LinkID, flow_m3s, season. Multi-year seasonal mean, 1989-2024, positive in the link's direction.

Links are connections, not waterways, and only links with a station have a flow: 135 of 60,270 link-season rows (D038).

## Input data

### Network: KRW-Verkenner national schematisation LKM24 (`data/raw/`)

- `KrwLdS_Basins_011` (8,508 polygons): basins. The file has no .prj: assign EPSG:28992 (D009).
- `Links_LKM24_GIS` (30,839 directed links, no reverse duplicates). Coordinates are stored as text. Tags:
    - `Basin_MZ`: basin to its water unit
    - `MZ_MZ`: regional unit to unit
    - `LSM_LSM`: main system
    - `AfvAanv10` / `01` / `11`: regional to main system; drainage only / supply only / both. Supply flows against the arrow.
- In winter, 1,557 of 27,329 units with an outflow split their water; all others send everything down one link.
- About 110 nodes have no outgoing link. The network has 67 separate pieces; the largest holds 27,288 of 27,443 nodes.

### Rijkswaterstaat discharge (`data/raw/rws/series/`)

- `<code>__<method>.parquet`: measured discharge in m3/s. Value column `Meetwaarde.Waarde_Numeriek`, quality column `WaarnemingMetadata.Kwaliteitswaardecode`, time index in UTC+01:00.
- 148 of the 198 registry stations have a series. One series per station: daily mean (`GEM24H`) first, raw (`NVT`) second (D014).
- Stations at one structure can overlap (pumps, gates, net balance). Each station group gives one series (D015).
- 80 stations have data only from about one month in 2021.

### Not used

Kept in `data/raw/` but don't build on them: `Basins.zip`, `KrwLdS_SWUs_012.zip`, `SWU_LKM24_GIS.zip`, `bp2018_LHM_REF2017` and its zip, `rws/rws_locations.csv`. The `used_in_model` column in `MANIFEST.csv` predates this plan.

## Current status

Phase 1 is done. Phase 2 is next, and I write that model myself.

Proposed, still to confirm: D037 (cases the flow specification left open). The licence of the KRW-Verkenner files is still an open question to the data provider.

## Useful Dutch terms

afvoer / aanvoer: drainage / supply · debiet: discharge · gemaal: pumping station · stuw: weir · sluis: lock or sluice · kolk: lock chamber · schutten: locking · spuien: sluicing · peilgebied: level-controlled area · voorheen: formerly · verwachting: forecast
