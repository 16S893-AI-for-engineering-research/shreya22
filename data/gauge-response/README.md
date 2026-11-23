# Demand-responsive aircraft size: calibration (NW-60, ADR 0015)

`gauge_params_2019.json` is produced by `project/scripts/calibrate_gauge.py` from the
12 monthly 2019 T-100 files (`data/bts-cache/t100_2019_01..12.csv`, passenger
configuration, US airport pairs with coordinates). `params` is what the pipeline
reads (`gauge.GaugeParams.from_file`); everything else is the evidence for it.
Regenerate (about 2 s):

    uv run --directory project -p 3.11 python scripts/calibrate_gauge.py \
        --cache "$PWD/data/bts-cache" --out "$PWD/data/gauge-response/gauge_params_2019.json"

## What is estimated

For directional segments in one stage-length band (the ADR 0009 bands),

    ln(seats per departure) = a(origin, band) + beta  x ln(passengers per day) + e
    ln(load factor)         = c(origin, band) + gamma x ln(passengers per day) + e

by departures-weighted least squares on within-(origin, band) deviations; standard
errors are a 300-draw bootstrap over origins. Because passengers = departures x seats
per departure x load factor, the **frequency elasticity is 1 - beta - gamma**. The origin
effect matters: big origins fly bigger aircraft and carry more traffic, so a pooled
regression overstates beta (shown in `tests/test_gauge_fit.py`). 8,020 of 23,092
segments with coordinates are used (flown 12+ times in 2019; 99.3 % of departures);
segments in an (origin, band) with no other segment cannot contribute.

## Result (2019, departures-weighted; SE in brackets)

| Band (nm) | segments | origins | seats beta | load factor gamma | within R2 seats | within R2 LF | LF range (5-95 %) |
|---|---|---|---|---|---|---|---|
| <250 | 1744 | 360 | 0.388 (0.022) | 0.091 (0.008) | 0.64 | 0.32 | 0.37-0.85 |
| 250-500 | 1572 | 204 | 0.269 (0.017) | 0.038 (0.004) | 0.51 | 0.17 | 0.65-0.87 |
| 500-750 | 1409 | 167 | 0.208 (0.016) | 0.029 (0.003) | 0.43 | 0.23 | 0.73-0.89 |
| 750-1000 | 1191 | 149 | 0.180 (0.017) | 0.029 (0.004) | 0.38 | 0.22 | 0.77-0.90 |
| 1000-1500 | 943 | 125 | 0.148 (0.022) | 0.026 (0.004) | 0.30 | 0.20 | 0.80-0.91 |
| 1500+ (bands 5-8) | 632 | 62 | 0.042 (0.008) | 0.014 (0.002) | 0.14 | 0.10 | 0.81-0.92 |

Bands of 1500 nm and more (four ADR 0009 bands, 632 segments) are fitted together because
each alone has under 250 segments (merging rule: `MIN_SEGMENTS_PER_GROUP` in the script).
No elasticity needed clamping to the admissible region (beta, gamma >= 0, beta + gamma <= 1).
The frequency elasticity is 0.52 (under 250 nm), 0.69, 0.76, 0.79, 0.83 and 0.94 (1500+ nm).
Pooled over all bands: beta 0.280 (0.017), gamma 0.052 (0.004), frequency 0.667.

## How good is the fit

* Within-group R2 of ln(seats per departure): 0.14 to 0.64 (highest on short stages).
  Of load factor: 0.10 to 0.32.
* **Skill for the use made of it.** The pipeline applies only the *relative* response to a
  leg's own reference state, so the score is: predict a held-out segment's ln(seats) from the
  departures-weighted mean of the *other* segments of its (origin, band), with and without
  the traffic response; skill = 1 - SSE(with) / SSE(without) (0 = no help, 1 = perfect).
  Fitted on 4/5 of the origins and scored on the other 1/5 (5-fold, 7,491 segments):
  **seats 0.35, load factor 0.28** (in-sample leave-one-out 0.35 and 0.29). By band, seats
  0.33-0.37 below 1500 nm, 0.24 at 1500-2000 nm, -0.03 at 2000-2500 nm and 0.09-0.10 beyond (238, 34
  and 9 segments: little response, little data; fitted jointly with 1500-2000 nm).
* So the traffic response explains roughly a third of the within-origin variation in gauge
  and a quarter of that in load factor. The rest is carrier, route and schedule detail this
  rule does not model.

## Caveats

* **Cross-section, not a causal experiment.** The elasticities compare different segments of
  the same origin and band. They are transferred to a counterfactual (the same leg carrying
  more or fewer passengers). A time-series cross-check (month-to-month variation within one
  segment, `monthly_within_segment_cross_check` in the JSON) gives smaller seat elasticities
  (0.07-0.15 below 1500 nm; 0.02-0.04 in bands 5-6) and larger load-factor ones (0.12-0.30). Seasonal
  swings are met by flying fuller aircraft and adding flights before changing the aircraft
  type, which is expected over a few months; a permanent rise in traffic on a leg is a
  long-run response, which the cross-section represents better. The two bracket the truth:
  `--gauge-scale 0.5 / 1.5` runs both sides (national Q1 results are in the ADR).
* LF range per band is the departures-weighted 5th-95th percentile of 2019 segment load
  factors; a leg whose reference load factor is outside it keeps its own reference as bound.
* Pool reference traffic for legs priced from an origin-band pool (no T-100 of their own) is the
  departures-weighted geometric mean of the pool's segments.
* Types are never invented: the mix moves along types observed at the leg's origin in its band
  (network band pool if the origin has none above/below), after the ADR 0009 payload-range check.
