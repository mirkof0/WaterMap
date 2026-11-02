# Plans

## Scope

- The model takes the waterways of the Netherlands, groups them into water basins, and creates a map of the water-based connectivity between basins.
- The model only uses the topology of waterways, including seasonal direction, and the flow rate. The standardized unit of flow is m³/s.
- The model is limited to the Netherlands.
- Flows entering the Netherlands from outside (Rhine, Maas, smaller border rivers) are kept as source nodes. They don't change the forward distances. They are needed to say where water comes from.

## Questions

- Where does the water in this water body come from?
    - Answered as shares by source. Sources are the inflows from outside the Netherlands and the local input of each basin.
    - Origin means the last point where water entered the system.
- If a dissolved, non-degrading substance enters this water body, which other water bodies will it pass through, and with what probability?
    - The model has no time dimension, so it gives no arrival times.
    - Answered as a directed distance. The distance from A to B is generally different from B to A.

## Model

- Water movement between basins is an absorbing Markov chain. Basins are transient states.
- Absorbing states:
    - The sea. Any water going to the sea is absorbed. There is no distinction between open water and the coastal system, since we have no data on how much mixing happens there.
    - Outlets to outside the Netherlands.
    - Losses (evaporation, extraction).
- In the base model we don't track water coming in from the sea.
- Local input and losses come from the mass balance of each basin (outflow minus inflow). This gives only the net of rain, seepage, evaporation and extraction. The separate terms are unknown.
    - A positive residual is local input. A negative residual is routed to the loss state.
    - Check: a basin whose local input is far larger than rain could supply is probably missing an inflow.

## Assumptions

- Instant perfect mixing within each basin. This is what makes the Markov property hold: where water goes next doesn't depend on where it came from.
- Steady state within each season.
- For question 2, the substance is dissolved, doesn't degrade and doesn't sorb. It moves with the water.

## Outputs

- T_ij: share of basin i's outflow that goes to basin j.
- N = (I − T)⁻¹: expected number of visits to each basin.
- h_ij = N_ij / N_jj: probability that water from i passes through j.
- d_ij = −log h_ij: directed distance. 0 for a basin to itself, infinite if j can't be reached from i. Satisfies the triangle inequality.
- Origin share of source s in basin j: q_s · N_sj / Σ_s' q_s' · N_s'j, where q_s is the inflow at s.

## Open decisions

- Basin unit and grouping rule. Candidate: level-controlled areas (peilgebieden). Perfect mixing applies at this scale, so this choice shapes the results more than anything else.
- Seasons: which months belong to each season, and how flows are aggregated within a season (e.g. seasonal mean in m³/s).
- Which water bodies count as sea (the coastal system).

## Known limitations

- Perfect mixing fails in large lakes and in long canals where water moves as a plug.
- Sea water entering through locks or with the tide is not tracked, so the model doesn't show salt intrusion.
- Sorption and degradation are left out of question 2.

