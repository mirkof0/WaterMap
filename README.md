> **For a nicer view of this page, open the [project website](https://mirkof0.github.io/WaterMap/), with the interactive map.**

# Where does the water go?

**Math:** Absorbing Markov chains · Hitting and absorption probabilities · Sparse linear algebra (LU factorization)  
**Modelling:** Network modelling · Geospatial analysis · Time-series cleaning · Seasonal scenarios · Documented assumptions  
**Coding:** Python · pandas · NumPy · GeoPandas · Shapely · SciPy sparse · lonboard · deck.gl

This map shows how the water in the Netherlands is connected. Due to the topology of the Dutch network, some basins
are more closely linked than others. After you pick a starting point, the color of each basin shows how likely a
particle is to pass through it from the starting point. This can help, for example, to estimate how a contaminant
spreads, where it is carried, and whether it ends up in the sea or remains inland. The season decides which waterways
are in use and which way they flow. I defined summer as April to September and winter as October to March.

[![Water entering at Lobith in winter and in summer](docs/img/hero.png)](https://mirkof0.github.io/WaterMap/dashboard.html)

*Example. Water entering at Lobith, where the Rhine crosses the border.*

**[Open the interactive map →](https://mirkof0.github.io/WaterMap/dashboard.html)**

## What the model represents

The surface water of the Netherlands is a dense, managed network of rivers, canals, ditches, pumps and weirs. The
model follows one parcel of water through that network as a random walk, and reports the probability of the particle
to pass through each basin.

1. **A network of basins.** The country is split into 8,508 drainage basins from the national KRW-Verkenner
   schematisation (LKM24). About 12,000 directed links connect them in winter and 13,000 in summer, when some supply
   links run backwards.
2. **Water as a random walk.** A parcel of water in a basin leaves along one of its *k* outgoing links, each with
   probability 1/*k*. Where it goes next depends only on its current position. This is known as a Markov Chain model.
3. **Absorbing states.** The walk ends in an absorbing state: the North Sea, reached from 362 coastal basins, or an
   inland basin without outflow, where the water is used. I calculated 20 such basins in winter and 457 in summer.
4. **Hitting probability.** For any two basins, the hitting probability *h* is the chance that water released in the
   first ever passes through the second. At 100 % all of it does; at 0 % it can never get there.

### Where does the water go?

Start from one basin and follow its water downstream. Every other basin gets the chance that this water passes through
it, and the model also says where the water finally leaves the system.

### Where does the water come from?

Turn the question around: pick a destination and ask, for every other basin, how likely its water is to reach it. In
the interactive map you can decide to plot either the direct flow or the backward flow.

## Reading the map

Click a basin, or type its ID, to make it the start. Every other basin is then colored by how likely the start's water
is to pass through it. Switch between winter and summer to see the network change. Each layer can be turned on and
off, and both kinds of link can be animated.

- **Basins.** Colored by *h* on a log scale from 0.1 % to 100 %. Dark basins are not reached, or below 0.1 %. Basins
  where water is used show the share that ends there. Hover over a basin to read its value.
- **Links between basins.** The virtual links of the model, centroid to centroid. Animated, pale grey particles walk
  them with 1/*k* splits, exactly as the Markov chain moves water.
- **Waterways Network.** The original LKM24 links in their seasonal direction, for comparison. Animated cyan
  particles drift downstream over them.
- **Side panel.** The selected basin, how many other basins it reaches with at least a 1 % chance, and where its water
  leaves the system: how much goes to the sea, how much is used inland, and in which basins.

## How it's built

Three steps, all in Python and rebuildable from the raw downloads.

| Step | What happens | Code |
| --- | --- | --- |
| 1. Dataset | The LKM24 network with its drainage and supply directions per season, and Rijkswaterstaat discharge series cleaned to 1989–2024 seasonal means on 135 link-seasons | [`scripts/build_flow_map.py`](scripts/build_flow_map.py), [`notebooks/phase1.ipynb`](notebooks/phase1.ipynb) |
| 2. Model | Links snapped to basin centroids, a transition matrix with 1/*k* splits, a virtual sea state, and a sparse LU factorization that solves the chain exactly for the hitting and absorption probabilities | [`notebooks/phase2.ipynb`](notebooks/phase2.ipynb) |
| 3. Maps | A lonboard dashboard in Jupyter, and a static deck.gl version for the website. It keeps every probability of at least 0.1 %, about 6 million values in 31 MB | [`scripts/hitting_map.py`](scripts/hitting_map.py), [`scripts/flow_particles.py`](scripts/flow_particles.py), [`notebooks/phase3.ipynb`](notebooks/phase3.ipynb), [`scripts/export_web.py`](scripts/export_web.py), [`docs/`](docs/) |

Every modelling and data choice is logged, with
its reason, in [`decisions.csv`](decisions.csv).

## Modeling decisions and limitations

- Every basin splits its water equally over its links. Measured discharges are not enough to precisely define most splits.
- Links are connections between node centers, not the real waterways. They show which water basins are directly connected.
- Water arriving from abroad is not tracked, only Dutch water basins are shown.
- Each season is a steady state with perfect mixing, and the model has not been validated against measurements.

## Run it yourself

Rebuild the web data and serve the site locally (opening the HTML file directly does not work, since the page
fetches its data):

```bash
python scripts/export_web.py
```

```bash
python -m http.server 8000 --directory docs
```

Then open <http://localhost:8000>. For the notebook version, run `notebooks/phase3.ipynb` in Jupyter; clicks and the
season switch need a running kernel.

## Data and credits

- Network and basins: KRW-Verkenner national schematisation LKM24.
- Discharge: Rijkswaterstaat.
- Coastline: Natural Earth.
- Basemap: © CARTO, © OpenStreetMap contributors.
