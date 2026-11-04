# Model Plans

> **The primary question changed on 4 November 2026 (decision D031).**
> The model no longer estimates where water comes from in volume terms. It maps how strongly water units are connected to each other, per season. Local input (precipitation, evaporation, seepage), losses and origin shares are out of scope.

## Scope

- The model takes the waterways of the Netherlands, grouped into water units, and maps the water-based connectivity between them.
- It uses only the topology of the waterways, the seasonal flow direction, and the split fractions where a unit sends water down more than one link.
- The model is limited to the Netherlands. Nodes where water enters from abroad (Rhine at Lobith, Maas at Eijsden, smaller streams) are kept as starting points.

## Questions

1. **Forward (primary):** if a dissolved substance enters this water body, which other water bodies will it pass through, and with what probability?
    - Answered as a probability h and a directed distance d = -log h. The distance from A to B is generally different from B to A.
    - The substance is dissolved and does not degrade or sorb. The model has no time dimension, so it gives no arrival times.
2. **Backward:** which upstream water bodies and border inflows connect to this water body, and how strongly?
    - Answered as the column of h for that water body: for every upstream unit, the probability that its water passes through here.
    - This replaces the former question "where does the water in this water body come from" (shares by volume).

Headline map: the reach of Rhine water from Lobith, in winter and in summer.

## Model

- Water movement between units is an absorbing Markov chain.
- **Transient states:** basins (land drainage units, which drain into their water unit) and the surface water units (SWUs).
- **Absorbing states:**
    - The sea, grouped into outlet regions. Any water reaching the sea is absorbed, with no distinction between open water and the coastal system, since we have no data on how much mixing happens there.
    - Outlets to outside the Netherlands.
- There is no loss state. Evaporation and extraction are ignored.
- In the base model we don't track water coming in from the sea.

## Assumptions

- Instant perfect mixing within each unit. This is what makes the Markov property hold: where water goes next doesn't depend on where it came from.
- Steady state within each season: winter October-March, summer April-September.
- Connectivity is weighted only by split fractions, not by flow volume.

## Outputs

- F_ij: share of what leaves unit i that goes to unit j (the split fraction). Measured at the Rhine bifurcations, equal (1/k) elsewhere.
- T = F between transient states. Each row of T plus its absorbing shares sums to 1.
- N = (I - T)^-1: expected number of visits. Never inverted: factorise I - T once with a sparse LU and solve for the vectors needed.
- h_ij = N_ij / N_jj: probability that water from i passes through j. N_jj = 1 for every unit not on a cycle.
- d_ij = -log h_ij: directed distance. 0 for a unit to itself, infinite if j can't be reached from i. Satisfies the triangle inequality.
- Exit probabilities: for each sea region and for abroad, the probability that water from i leaves through it.

## Open decisions

- Which years set the measured split fractions (D030).
- Whether to merge the lake meshes of the IJsselmeer, Markermeer and Randmeren (D022).

## Known limitations

- Without volumes, a large river and a small ditch weigh the same in the backward view.
- Evaporation and extraction are ignored, so summer connectivity may be overstated where water is lost along the way.
- Perfect mixing fails in large lakes and in long canals where water moves as a plug.
- The regional links carry no seasonal flag, so they keep one direction all year.
- Sea water entering through locks or with the tide is not tracked, so the model doesn't show salt intrusion.
- Sorption and degradation are left out of the forward readout.