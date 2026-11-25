# Aircraft size responds to leg demand in both structures

Status: accepted as a sensitivity case; superseded as the headline by the update below (observed fleet)

Currently every leg inherits the observed T-100 aircraft mix for that segment
(or the origin's mix in its distance band, `0009`) and its observed load
factor. Consolidating traffic at hubs then cannot produce larger or fuller
aircraft unless T-100 already shows them. Thin new nonstops likewise cannot
get smaller aircraft than the origin already flies. This biases the
comparison, and it is the main mechanism behind "conditions" (`0014`).

Decision: the aircraft on each leg responds to the passenger demand routed
onto it, in both structures. Legs with much more demand than observed shift
toward larger types. Legs with much less shift toward smaller types. Both are
limited to types the payload-range check allows (`0009`) and, where
possible, to types observed at that origin or in that distance band. Load
factor is kept within an observed plausible range, not inherited from a
segment whose traffic changed. The observed-mix model is kept as a
sensitivity case.

The exact rule (frequency vs gauge split, choice of size ladder, and
calibration against T-100 relationships between seats per departure and
segment demand) is chosen at implementation, made a parameter, and recorded
here or in a follow-up record.

## Method chosen (NW-60)

Implemented in `project/src/gauge.py` (rule), `gauge_fit.py` (calibration) and
`project/scripts/calibrate_gauge.py`; parameters and evidence in
`data/gauge-response/`. The pipeline option is `--gauge observed|responsive`
(plus `--gauge-scale`, a multiplier on both elasticities). **The option default
stays `observed` until the rule is reviewed**; flipping it is one constant
(`pipeline.DEFAULT_GAUGE`). Everything below is a modelling choice made under
the intent above; the parameters can be changed without touching code.

**Rule.** A leg has a reference state: the mix entry and the traffic $q_{ref}$
it was observed with (its own T-100 passengers; for a leg priced from an
origin-band pool, `0009`/NW-56, the departures-weighted geometric mean traffic
of the pool's segments). With routed traffic $q$ and $r=q/q_{ref}$, and band
elasticities $\beta$ (seats per departure) and $\gamma$ (load factor):

$$\mathrm{LF}^* = \mathrm{clip}\!\left(\mathrm{LF}_{ref}\, r^{\gamma}\right),\quad
s^* = s_{ref}\, r^{\beta},\quad \text{flights} = q / (s^*\,\mathrm{LF}^*)$$

so flights scale as $r^{1-\beta-\gamma}$. The load-factor clip is the band's
observed departures-weighted 5th to 95th percentile, widened to contain
$\mathrm{LF}_{ref}$. The type mix that delivers $s^*$ moves along a path of
observed types only: reference mix, then the origin's band types on the needed
side of the reference seats, then the single largest (smallest) such type. Each
candidate must pass the `0009` payload-range test at its seats times $\mathrm{LF}^*$.
Where the origin has no such type, the network band pool is used. If the
types cannot reach $s^*$ the seats are clamped and the leg is reported
(`limited_by_types` / `limited_by_range` in `coverage.json`). At $r=1$ the
reference entry is returned unchanged, so legs whose routed demand equals
observed traffic reproduce the observed mix exactly (tested at unit and pipeline
level). The `0013`/NW-57 load-factor and seats floors are applied afterwards and
still bound flights per passenger. Demand never changes.

**Calibration** (2019 T-100, 12 months, 8,020 segments flown 12+ times). Within
each (origin, stage-length band), weighted least squares of $\ln$ seats per
departure and $\ln$ load factor on $\ln$ passengers per day; origin-by-band
fixed effects; bootstrap standard errors over origins. Passengers equal
departures times seats times load factor, so the frequency elasticity is
$1-\beta-\gamma$.

| Band (nm) | segments | $\beta$ seats (SE) | $\gamma$ load factor (SE) | frequency | within R² seats / LF |
|---|---|---|---|---|---|
| under 250 | 1744 | 0.388 (0.022) | 0.091 (0.008) | 0.52 | 0.64 / 0.32 |
| 250–500 | 1572 | 0.269 (0.017) | 0.038 (0.004) | 0.69 | 0.51 / 0.17 |
| 500–750 | 1409 | 0.208 (0.016) | 0.029 (0.003) | 0.76 | 0.43 / 0.23 |
| 750–1000 | 1191 | 0.180 (0.017) | 0.029 (0.004) | 0.79 | 0.38 / 0.22 |
| 1000–1500 | 943 | 0.148 (0.022) | 0.026 (0.004) | 0.83 | 0.30 / 0.20 |
| 1500 and over (four bands fitted together) | 632 | 0.042 (0.008) | 0.014 (0.002) | 0.94 | 0.14 / 0.10 |

Gauge responds most on short stages and hardly at all on long ones; frequency
carries most of any change in traffic everywhere. No estimate needed clamping to
$\beta,\gamma\ge0$, $\beta+\gamma\le1$.

**Fit statistics for the use made of it.** Because the pipeline applies only the
relative response to a leg's own reference state, skill is scored that way:
predict a held-out segment's $\ln$ seats (or $\ln$ LF) from the weighted mean of
the other segments of its (origin, band), with and without the traffic
response, $1-\mathrm{SSE}_{with}/\mathrm{SSE}_{without}$. Fitting on 80 % of
origins and scoring the other 20 % (5-fold, 7,491 segments): **0.35 for seats,
0.28 for load factor** (leave-one-out in sample: 0.35, 0.29). Per band, seats
skill is 0.33–0.37 below 1500 nm, 0.24 at 1500–2000 nm and about zero beyond.
Roughly a third of the within-origin variation in aircraft size is explained by
traffic; the rest (carrier, schedule, route specifics) is not modelled.

**Limits of the calibration, stated with the results.**

* The estimates are cross-sectional (different segments of one origin and band).
  They are applied to a counterfactual (the same leg carrying other traffic). A
  month-to-month within-segment cross-check gives smaller seat elasticities
  (0.07–0.15 below 1500 nm) and larger load-factor ones (0.12–0.30), as expected
  when seasonal swings are absorbed by load factor and frequency before gauge.
  `--gauge-scale 0.5` and `1.5` bracket this (below).
* The threshold for fitting a band on its own (250 segments) was set after seeing
  that 300 made the cross-validation folds merge bands differently from the full
  fit. It is a tuning choice, not a result.
* Types come only from the origin's T-100 (network band pool as fallback), so a
  leg cannot get a type nobody flies in that band. Legs whose mix has types with
  no seat data (cargo-coded rows) are left unchanged and counted (`no_type_stats`,
  1.1 % of hub-and-spoke passenger-legs, 0.002 % of point-to-point).

**National Q1 2019 result** (65,642 demand pairs, 133.5 M
passengers, 2019 carrier hubs, `--p2p-rule adr0009`, default floors; run in
`/tmp`, not committed). The interim exposure proxy (`0013`, NW-58) is not in this
branch; ground-level (LTO-phase) NOx is shown as a stand-in for the near-ground
quantity the proxy weights.

| | observed | responsive | scale 0.5 | scale 1.5 |
|---|---|---|---|---|
| point-to-point fuel (Mt) | 7.417 | 7.593 | 7.474 | 7.765 |
| hub-and-spoke fuel (Mt) | 8.375 | 8.185 | 8.142 | 8.317 |
| **HS / P2P fuel** | **1.129** | **1.078** | 1.089 | 1.071 |
| point-to-point NOx (kt) | 102.2 | 102.6 | | |
| hub-and-spoke NOx (kt) | 114.5 | 115.4 | | |
| **HS / P2P NOx** | **1.121** | **1.124** | 1.112 | 1.140 |
| HS / P2P LTO NOx | 1.265 | 1.286 | | |
| HS / P2P flights | 1.440 | 1.087 | 1.194 | 1.019 |

Hub consolidation now buys larger aircraft (passenger-weighted seats per
departure on hub-and-spoke legs 135 to 153) and thin point-to-point legs get
smaller ones (146 to 136), so the structures' flight counts converge (1.44 to 1.09
times) and the fuel advantage of point-to-point shrinks from 13 % to 8 %. Total
NOx barely moves (ratio 1.121 to 1.124); the cause was not decomposed here. The
ground-level (LTO) NOx ratio stays high, 1.27 to 1.29. Neither the fuel sign nor
the NOx sign flips across the scale range tested. These are model outputs, not
findings.

## Update: main research question uses the observed fleet

Decided by the user after the NW-60 results. For the project's main question
("under what conditions is one structure better"), the **observed** gauge is
the headline. Each leg flies the aircraft its carriers actually operate on that
segment in 2019 T-100, or the origin's observed mix in that distance band
(`0009`), with the NW-57 floors. The pipeline default stays
`--gauge observed`.

The demand-responsive gauge described above is kept as a sensitivity case
only. It answers a different question (what if fleets re-gauged to the new
network) and depends on cross-sectional elasticities applied to a
counterfactual. Headline results, conditions maps and the hybrid are
reported for the observed gauge. Responsive results may appear only as
labelled sensitivity.
