# Water Connectivity Map of the Netherlands

A personal portfolio project. It models the Dutch surface water network as an absorbing Markov chain and maps, per season, how strongly water units are connected: where water from a unit travels, and which upstream units connect to it. The goal is a clear, honest, well-documented result that an outsider understands in ten seconds, not a production hydrological model.

> **The primary question changed on 4 November 2026 (D031).** The model maps connectivity only. Local input (precipitation, evaporation, seepage), losses and origin shares by volume are out of scope. Don't reintroduce them unless I ask.

## How to work on this project

- **Be pragmatic.** This is a personal project, so a degree of flexibility is fine. Don't be nit-picky with data cleaning. Prefer a simple, reasonable rule plus a row in `decisions.csv` over chasing every edge case. Flag oddities and move on unless they change the results.
- **Warnings are not blockers.** Only stop for things that would clearly break the model (for example a water unit with no path to an absorbing state, which makes I - T singular).
- **Log every manual choice** in `decisions.csv` (id, date, phase, scope, item, decision, reason, status). Statuses: `decided`, `proposed`, `open`. Check it before proposing something that may already be settled.
- **I write most of the code myself.** Explain what to do and why. Write code when I ask for it, keep it short, and put reusable logic in `scripts/` (later `src/`), not in notebooks.
- **Never edit `data/raw/`.** Everything else must be rebuildable from it by code.

## Repo layout

| Path | Contents |
| --- | --- |
| `Plans.md` | The model on one page: scope, questions, assumptions, outputs |
| `decisions.csv` | Every modelling and data decision, with status |
| `docs/build_guide.md` | Step-by-step plan, phases 1 to 7 (written before D031: ignore its local-input parts) |
| `data/raw/` | Downloads as received, never edited |
| `data/interim/` | Cleaned and aggregated intermediate files |
| `data/processed/` | Model inputs and outputs |
| `config/rws_stations.csv` | Hand-reviewed Rijkswaterstaat station registry |
| `scripts/make_rws_registry.py` | Drafts and checks that registry |
| `notebooks/` | Data management notebook; paths built from `ROOT = Path("..").resolve()` |

Environment: Windows, conda env `geo_env2` (pandas, geopandas, xarray, ddlpy, pyproj). CRS everywhere: EPSG:28992 (RD New).

## The model (details in Plans.md)

- **Transient states:** basins (land drainage units, each draining into its water unit) and surface water units (SWUs).
- **Absorbing states:** the sea, grouped into outlet regions, and abroad. No loss state.
- **Assumptions:** perfect instant mixing within a unit; steady state within a season (winter Oct-Mar, summer Apr-Sep); connectivity weighted by split fractions only, not by volume.
- **Transition matrix:** T = F, the split fractions: measured at the Rhine bifurcations, equal (1/k) elsewhere.
- **Forward readout (primary):** h_ij = N_ij / N_jj, the probability that water from i passes through j, and d_ij = -log h_ij. N_jj = 1 for units not on a cycle.
- **Backward readout:** column j of h, for every upstream unit the probability its water passes through j.
- **Exit probabilities:** per sea region and abroad, solve (I - T) b_k = R_k.
- **Headline map:** h from Lobith in winter and in summer (the reach of Rhine water).
- **Numerics:** never invert. Factorise I - T once with a sparse LU and solve for the vectors needed.

## Data

### Network: KRW-Verkenner national schematisation LKM24 (`data/raw/`)

- `KrwLdS_Basins_011` (8,508 polygons) and `Basin_LKM24_GIS` (points): basins, i.e. LHM local surface waters. Numeric IDs (`LSWNR`), district `DWNR`, type P (level-controlled), V (free-draining), O. The polygon file has no .prj: assign EPSG:28992. `Restim_d` above 3,650 days is an artefact.
- `KrwLdS_SWUs_012` (18,935 polygons) and `SWU_LKM24_GIS` (points): water units. ID prefixes:
    - `LSM`: main system stretches (Landelijk Sobek Model)
    - `KL`: regional water on a WFD water body
    - `VL`: virtual SWU, a dummy 10 m circle (about 313 m2), no real area
    - `KRWb`: WFD water body outside any basin
    - `BLLSM`, `BLTN`, `BLDW`: inflows from abroad (a few BLTN nodes receive water)
    - `TN`: terminal nodes
    - Sea = SWUs with WFD type K or O, plus the Wadden and Eems terminal nodes.
- `Links_LKM24_GIS` (30,839 directed links, no reverse duplicates). Tags:
    - `Basin_MZ`: basin to its SWU
    - `MZ_MZ`: regional SWU to SWU
    - `LSM_LSM`: main system
    - `AfvAanv10` / `01` / `11`: regional to main system; drainage only / supply only / both. Supply flows against the arrow.
- In winter, 1,557 of 27,329 units with an outflow split their water; all others send everything down one link.
- About 110 nodes have no outgoing link. The network has 67 separate pieces; the largest holds 27,288 of 27,443 nodes.
- No flow values in these files (`WATERVOL` etc. are placeholders of 1). The matching KRW-Verkenner hydrology files would give split fractions everywhere; they and the licence are open questions to the person who provided the data.

### Rijkswaterstaat discharge (`data/raw/rws/`): used for split fractions and checks

- Catalogue saved as `rws_locations.csv` (from `ddlpy.locations()`). Discharge = `Grootheid.Code` Q, `ProcesType` meting (never `verwachting`, which is a forecast), m3/s.
- All 198 discharge stations are kept (D014, D015): one series per station, daily mean (`GEM24H`) first, raw (`NVT`) second.
- Stations at one structure can overlap (pumps, gates, net balance). Where a series is used, each link takes exactly one value from its group: net balance or sum of complete parts, never both.
- Key stations (D029): Rhine `lobith.bovenrijn.tolkamer` (check on the first split), Maas `eijsden.grens`, Waal `millingenaanderijn.pannerdensekop`, Pannerdensch Kanaal `pannerden.pannerdenschkanaal`, IJssel `westervoort.ijsselkop`, Nederrijn `driel.boven`.
- All key stations have complete daily means for 1989-2011 and data through 2024 (D016). Coverage per year: `data/interim/rws_coverage_by_year.csv`.

### Not used

`data/raw/bp2018_LHM_REF2017/` (LHM results) was downloaded for local input, which D031 removed. Keep it in raw and in the manifest, but don't build on it.

## Current status

Phase 1 (data retrieval) is nearly done. Remaining:

- [x] Completeness check of the key stations, 1989-2011
- [ ] Save the reviewed registry as `config/rws_stations.csv`; the check must show 0 errors
- [ ] Download every series with data between 1989 and 2024 into `data/raw/rws/`, one file per code
- [ ] Write `data/raw/MANIFEST.csv`
- [ ] Ask the data provider about the hydrology files and the licence

Open decisions: D030 (years for the Rhine split fractions). Proposed, still to confirm: D019-D024 (seasons, link direction, sea nodes, lakes, dummy geometries, Restim_d), D027 (split rule), D032 (validation of equal splits).

## Useful Dutch terms

afvoer / aanvoer: drainage / supply · debiet: discharge · gemaal: pumping station · stuw: weir · sluis: lock or sluice · kolk: lock chamber · schutten: locking · spuien: sluicing · peilgebied: level-controlled area · voorheen: formerly · verwachting: forecast