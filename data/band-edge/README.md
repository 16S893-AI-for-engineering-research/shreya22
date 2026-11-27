# Origin-band pricing jump at the 1,500 nm band edge (NW-63)

Follows the NW-62 band-edge scan (`data/hybrid/README.md`). **Headline gauge = observed** (ADR 0015 update). National Q1 2019, 65,642 markets, 2019 carrier hubs,
`--p2p-rule adr0009`, all species, ground on, default floors. "proxy" = the ADR 0013 interim NOx proximity proxy (R = 25 km): not exposure, not health burden,
no exchange rate to fuel. All numbers are model outputs, not findings.
**Nothing here changes a default.** The ADR 0009 pooling stays the default; the two alternatives are parameters, labelled proposals (see the backlog comment on NW-63).

## 1. What the origin-band pool assigns either side of the edge (AC1)

Point-to-point nonstop markets, 100 nm either side of the edge, split by where the leg's aircraft came from (`decomposition.json`; ADR 0009 pooling):

| 1,500 nm edge | legs below / above | flight-weighted seats per departure below -> above | flights in <= 20-seat types below -> above | fuel per passenger-nm above / below |
|---|---|---|---|---|
| observed T-100 mix | 122 / 121 | 156 -> 136 | 3 % -> 21 % | **1.07** |
| ADR 0009 origin-band pool | 771 / 538 | 139 -> **84** | 3 % -> **52 %** | **1.64** |

The jump is not widebodies. The pool does not add long-haul types just over the edge; the network-wide pools of the two bands have almost the same composition (151-200 seat narrowbodies 65 % -> 80 %, widebodies > 260 seats 0.6 % -> 1.1 %).
It is **business jets** (Global 5000, Challenger 300, Gulfstream G-V, Challenger 3; 8 to 13 seats per departure; T-100 codes `688`, `609`, `667`, `515`, flown in Q1 2019 by small carriers such as 27Q and 3EQ) taken from **thin origin pools**:

* A pool is the origin's own T-100 departures in the band. In 1,500 to 2,000 nm, 92 origins have one; 26 of them have under 10 departures and 13 have half or more of their departures in <= 20-seat types
  (in 1,000 to 1,500 nm: 168 origins, 25 thin, 5 business-jet-dominated). A pool of one business-jet departure becomes 100 % of the mix of every leg of that origin in the band.
* 38 legs from 10 origins just above 1,500 nm are business-jet-dominated (3 just below). Aspen (8 legs, 12 % of the window's origin-band fuel), Grand Rapids (7, 6 %), Memphis (5, 2 %), Gunnison, West Palm Beach ...
  They carry 2.8 % of the window's passengers but 24.8 % of its fuel (0.53 kg per passenger-nm against 0.049 for the rest).
* Removing those legs leaves a step of **1.08** for origin-band legs, the same as the 1.07 of observed T-100 legs. So the whole excess of the 1.64 is this effect; the real (observed) step of about 7 % remains.
* The same mechanism, weaker, is at 2,000 nm (1.06 origin-band vs 1.14 observed there; 19 business-jet legs above) and absent at 1,000 nm (0.95; 10 legs). It is a feature of thin pools, not of the 1,500 edge as such;
  the edge matters because the 1,500 to 2,000 nm band has the most thin pools.
* Payload-range does not remove them: the types pass the ADR 0009 range test at these distances (the legs exist in the run with these mixes).
* These legs are real in the sense that the model is internally consistent, and wrong in the sense that Aspen to Albany is not flown by a Gulfstream with 130 passengers a quarter; the demand is small in absolute terms but fuel per passenger is ten times that of an airliner.
  ADR 0009 acknowledges the pool "can give a thin market an aircraft larger than its demand would justify"; this is the opposite case (smaller), which it did not consider.
  The responsive gauge uses the same pools for its reference traffic (not rerun here).

## 2. The fix, as parameters (AC2). Default unchanged.

`P2PParams.pool_prior_departures` (N0) and `P2PParams.pool_halfwidth_nm` (h); CLI `--p2p-pool-prior-departures`, `--p2p-pool-halfwidth-nm`; both 0 = ADR 0009 exactly (tested: default output
and manifests unchanged; the default run reproduces the committed NW-59 market table to relative difference 0).

* **prior (shrinkage)** `prior30`: the origin pool is added to the network pool of the band scaled to N0 = 30 departures. A pool of 3 departures is mostly the network mix; a pool of 190 (the median) moves by at most 14 %.
  Origins with no pool are untouched (no pool invented). Keeps the ADR 0009 idea (origin's own mix) and the bands.
* **window (overlapping bands)** `win250`: the pool is the origin's segments within 250 nm of the leg, triangular weights. Band edges no longer decide the pool at all (verified: market tables identical for all five edge variants).
  Does not fix thin pools by itself.
* `prior30win250`: both.

Pooling variants change the whole P2P network (not only the over-edge legs), because every pooled leg is repriced: point-to-point fuel 7.417 Mt (ADR 0009) -> 7.200 (`prior30`), 7.354 (`win250`), 7.182 (`prior30win250`).

## 3. Band-edge scan and conditions threshold, with and without the fix (AC3)

Observed gauge; each row is a full pipeline run, its NW-59 market table, a refitted NW-61 `fuel_led` rule, and a whole-network hybrid rerun (`cli pipeline --structure hybrid`) with that rule. Hybrid
changes are against the same run's own point-to-point network. The `adr0009` rows reproduce the committed NW-62 numbers (tested). `results_table.md`, `results.json`, `scan.csv`, `rules/`.

| pooling | edge | P2P fuel per pax-nm, above / below edge | refitted `fuel_led` distance threshold (nm) | hybrid fuel | hybrid proxy R25 |
|---|---|---|---|---|---|
| ADR 0009 (default) | 1,500 | 1.19 | 1,501 | **-0.70 %** | **+0.99 %** |
| | 1,500 -> 1,250 | 0.95 | 1,262 | -0.42 % | +1.47 % |
| | 1,500 -> 1,750 | 0.95 | 1,668 | -0.40 % | +0.98 % |
| | all x 5/6 | 0.94 | 1,332 | -0.31 % | +0.36 % |
| | all x 7/6 | 0.94 | 1,332 | -0.27 % | +1.32 % |
| `prior30` | 1,500 | 1.06 | 1,502 | **-0.28 %** | **+0.22 %** |
| | 1,500 -> 1,250 / 1,750 | 0.93 / 0.92 | 1,502 / 1,502 | -0.27 % / -0.27 % | +0.26 % / +0.35 % |
| | all x 5/6 / x 7/6 | 0.93 / 0.93 | 1,502 / 1,502 | -0.28 % / -0.27 % | +0.30 % / +0.26 % |
| `win250` | any of the five | 1.08 (at 1,500) | 1,380 (all five) | -0.42 % (all five) | +1.17 % (all five) |
| `prior30win250` | any of the five | 1.06 (at 1,500) | 1,502 (all five) | -0.27 % (all five) | +0.39 % (all five) |

(hybrid = whole-network rerun; "edge -> x" rows use that variant's own refitted rule, as in NW-62. Hybrid proxy rises in every row: the sign of the trade-off does not depend on the pooling.)

1. **The jump goes away with the prior.** With `prior30` the step at 1,500 is 1.06, and the observed-T-100 step is 1.07 either way. The scan's best distance cut-off (with the base rule's demand and detour conditions) collapses from -2.91 % to -0.07 % (at T = 1,650); the distance cut-off alone goes from -1.07 % (T = 2,500) to +0.10 %,
   i.e. no saving. With plausible aircraft on those legs, connecting markets just by length saves almost nothing.
2. **The fitted threshold becomes stable but means less.** With the prior the refitted threshold is 1,502 nm in all five edge variants (against 1,262 to 1,668), but the rule it sits in is a demand rule: its leaf is
   passengers per day <= 53.5 *and* distance > 1,502 (58 markets connect; the share of connected decision-set passengers falls from 3.4 % to 0.9 %), and a distance cut-off cross-validates at about zero (CV fuel change +0.8 %, against -0.6 % for the default).
   So the 1,500 nm value is retained at one decimal but is no longer the finding; the demand condition is. The tree is not unique: `win250` (no prior) puts the threshold at 1,380, `prior30win250` at 1,502.
3. **The hybrid fuel saving falls by more than the edge shifts did.** -0.70 % (default) -> -0.28 % (`prior30`) of point-to-point fuel; proxy +0.99 % -> +0.22 %. NW-62's edge shifts gave fuel -0.27 to -0.42 % (the fixed value is inside that range) and proxy +0.36 to +1.47 % (the fixed +0.22 % is below it), i.e. the shifted-edge results sit nearer the fixed value than the base does. Roughly 60 % of the base hybrid saving (0.70 to 0.28) goes away with the prior.
4. **Which side moves?** The pricing of thin point-to-point legs by business jets was inflating point-to-point fuel (7.417 Mt -> 7.200 with `prior30`, -2.9 %) more than hub-and-spoke fuel (8.375 -> 8.227, -1.8 %; the hub legs that use the pool shrink too). Hub-and-spoke fuel over
   point-to-point fuel rises from 1.129 to 1.143, i.e. point-to-point's fuel advantage was understated by 1.4 points. The proxy ratio is unchanged to the third digit (1.370 -> 1.373).
5. **What does not change.** The sign pair (fuel falls, proxy rises) and the HS-saves-on-thin-long-markets story: every refit has a thin-demand condition (<= 53.5 to 86 pax/day).

## Recommendation (flagged, not applied)

Use `pool_prior_departures = 30` as the proposed default for the origin-band pool, keeping ADR 0009's origin-and-band pool. Reasons: removes the artefact (step 1.64 -> 1.00 in origin-band legs), makes the fitted threshold edge-independent, a modest
size (N0 = 30 is 16 % of the median 1,000 to 1,500 nm pool of 188 departures; sensitivity `prior100` gives the same: all-market step 1.055, threshold 1,502). It changes the ADR 0009 rule, so it needs the user's decision (and a superseding ADR); this task does not make it. The default stays ADR 0009 in code,
CLI and every committed result outside this folder.

## Limits

* One rerun per row; no uncertainty on the thresholds. `prior30` and `win250` are one setting each (screening at the base edge: `results_screen.json`: `prior100`: attributed refitted-rule fuel -1.19 %, threshold 1,502, step 1.055; `win100`: -2.80 %, thresholds 1,456 and 2,031, step 1.095: a narrow window leaves more of the effect).
* The business-jet legs are identified by seats per departure of the T-100 aircraft code (<= 20), not by an independent operator list. Cargo-coded rows are already excluded (AIRCRAFT_CONFIG == 1). The business-jet departures are real 2019 T-100 flights (charter) so
  they are legitimate data in the pool; the issue is that they are used as the mix of unrelated commercial markets.
* Observed gauge only. The responsive gauge's reference traffic for pooled legs (`pool_reference_traffic`) uses the same pools and was not rerun. The calibration bands of the responsive gauge are not shifted.
* Hybrid whole-network totals were computed with the hybrid defaults (`--hybrid-outside p2p`, ADR 0017).
* The attribution of the 1.64 to business-jet-dominated legs (at least half of flights in <= 20-seat types) uses the market table's attributed P2P fuel (average attribution, ADR 0016) for fuel and the leg's own flights for composition.
* `window` mode does not renormalise for density: a window with few origin departures is a thin pool just like a band; it is intended to be used together with the prior.

## Reproduce

    source .tools/env.sh
    for m in adr0009 prior30 win250 prior30win250; do for v in base e1500_1250 e1500_1750 scale0.833 scale1.167; do
      uv run --directory project -p 3.11 python scripts/band_edge_pool.py run $m $v /tmp/nw63      # pipeline + market table (about 1.5 to 3 min each, warm)
      uv run --directory project -p 3.11 python scripts/band_edge_pool.py fit $m $v /tmp/nw63      # refit the fuel_led rule
      uv run --directory project -p 3.11 python scripts/band_edge_pool.py hybrid $m $v /tmp/nw63   # whole-network hybrid rerun + proxy
    done; done
    cd project && PYTHONPATH=scripts uv run -p 3.11 python scripts/band_edge_decompose.py --work /tmp/nw63 --out ../data/band-edge
    uv run -p 3.11 python scripts/band_edge_results.py --work /tmp/nw63 --out ../data/band-edge
    uv run -p 3.11 python scripts/band_edge_results.py --work /tmp/nw63 --out ../data/band-edge --modes adr0009,prior30,prior100,win100,win250 --variants base --tag _screen
    uv run -p 3.11 pytest -q tests/test_pool_mode.py tests/test_band_edge_data.py

Files: `decomposition.json` (per mode and edge 1,000 / 1,500 / 2,000 / 2,500: legs, seat classes, top types, steps, business-jet legs by origin; pool sizes), `results.json`, `results_table.md`, `scan.csv`, `results_screen.json`, `scan_screen.csv`, `results_table_screen.md`, `rules/`,
`mutation_check.txt`.
