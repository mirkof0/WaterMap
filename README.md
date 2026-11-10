# Where does the water go?

**A Markov-chain map of the Dutch surface water network.** Release a substance into any of the 8,508 drainage
basins of the Netherlands, and the model shows where the water carries it: which basins it passes through, and
whether it ends up in the sea or is used inland. The answer changes with the season.

[![Water entering at Lobith in winter and in summer](docs/img/hero.png)](https://mirkof0.github.io/WaterMap/dashboard.html)

**[Open the interactive map →](https://mirkof0.github.io/WaterMap/)** It runs in the browser, with nothing to install.

*Above: water entering at Lobith, where the Rhine crosses the border. In winter all of it reaches the sea,
passing through 728 other basins with a probability of at least 1 %. In summer supply links turn around to feed
the polders: less than 1 % reaches the sea and the rest is used inland.*

## What the model represents

1. **A network of basins.** The country is split into 8,508 drainage basins from the national KRW-Verkenner
   schematisation (LKM24). About 12,000 directed links connect them in winter and 13,000 in summer, when supply
   links run backwards.
2. **Water as a random walk.** A parcel of water in a basin leaves along one of its $k$ outgoing links, each with
   probability $1/k$. Where it goes next depends only on where it is now, so this is a Markov chain.
3. **Two ways out.** The walk ends in an absorbing state: the North Sea, reached from 362 coastal basins, or an
   inland basin without outflow, where the water is used (20 in winter, 457 in summer).
4. **Probabilities, not simulations.** With the transition matrix in standard form, $Q$ between transient basins
   and $R$ into the absorbing states, the fundamental matrix is $N = (I - Q)^{-1}$. The hitting probability
   $h_{ij} = N_{ij} / N_{jj}$ is the chance that water from basin $i$ ever passes through basin $j$, and
   $B = NR$ gives where it leaves the system.

The map colours every basin by the start's row of $H$ on a log scale from 0.1 % to 100 %; the side panel lists the
exits from $B$. Two animations show the water moving: pale grey particles walk the model's links with $1/k$
splits, and cyan particles drift downstream over the original LKM24 links.

## How it's built

| Step | What happens | Code |
| --- | --- | --- |
| 1. Dataset | The LKM24 network with drainage and supply directions per season, and Rijkswaterstaat discharge cleaned to 1989–2024 seasonal means | [`scripts/build_flow_map.py`](scripts/build_flow_map.py), [`notebooks/phase1.ipynb`](notebooks/phase1.ipynb) |
| 2. Model | Links snapped to basin centroids, $1/k$ transition matrix, a virtual sea state, sparse LU of $I - Q$, then $H$ and $B$ per season | [`notebooks/phase2.ipynb`](notebooks/phase2.ipynb) |
| 3. Notebook map | lonboard and ipywidgets dashboard: click a basin, switch season, toggle layers and animations | [`scripts/hitting_map.py`](scripts/hitting_map.py), [`scripts/flow_particles.py`](scripts/flow_particles.py), [`notebooks/phase3.ipynb`](notebooks/phase3.ipynb) |
| 4. Web map | Static deck.gl version. Each start's row of $H$ is kept down to 0.1 % as a log-scale byte (about 6 million values, 31 MB); reach counts and exits are exact | [`scripts/export_web.py`](scripts/export_web.py), [`docs/`](docs/) |

Every modelling and data choice is logged, with its reason, in [`decisions.csv`](decisions.csv).

## Run it yourself

Everything in `data/processed` and `docs/` is rebuilt from `data/raw` by code. The environment is a conda env with
geopandas, shapely 2.1 or newer, scipy, pandas, pyarrow, lonboard, ipywidgets and matplotlib.

Rebuild the web data and serve the site locally (opening the HTML file directly does not work, since the page
fetches its data):

```bash
python scripts/export_web.py
```

```bash
python -m http.server 8000 --directory docs
```

Then open <http://localhost:8000>. For the notebook version, run `notebooks/phase3.ipynb` in Jupyter; clicks and
the season switch need a running kernel.

## What it does not claim

- Every basin splits its water equally over its links. Measured discharges are in the dataset but not yet in the model.
- Links are connections between node centres, not the real waterways. Snapping them to basins merges some
  main-system water, such as the IJsselmeer, into shoreline basins.
- Each season is a steady state with perfect mixing, and the model has not been validated against measurements yet.

## Data and credits

- Network and basins: KRW-Verkenner national schematisation LKM24.
- Discharge: Rijkswaterstaat.
- Coastline: Natural Earth.
- Basemap: © CARTO, © OpenStreetMap contributors.
