# Hybrid networks evaluated with the full pipeline (NW-62, ADR 0014)

A **hybrid network** is a third network run through the same pipeline as hub-and-spoke (HS) and the constructed
point-to-point network (P2P, ADR 0009): nonstop where a market-level rule from NW-61 (`data/conditions/hybrid_rules/`) says so,
otherwise the market's HS route. It is not an optimiser (ADR 0001). National Q1 2019, 65,642 markets, 133.5 M passengers, 2019 carrier hubs,
`--p2p-rule adr0009`, all species, ground on, default floors.
**"proxy" everywhere = the ADR 0013 interim NOx population-proximity proxy (near-ground NOx kg x persons within R km of the airports).
It is not exposure and not health burden, and no exchange rate is assumed between it and fuel.** All numbers are model outputs, not findings.
**Headline = `--gauge observed` (ADR 0015 update).** The responsive gauge and every other group below are labelled sensitivity.

## Read this first

* **Fuel and proxy move in opposite directions for both headline hybrids.** `fuel_led`: fuel **-0.70 %**, proxy R25 **+0.99 %** against P2P.
  `both_axes`: fuel **-0.70 %**, proxy R25 **+0.86 %**. Hub-and-spoke is +12.9 % fuel and +37.0 % proxy on the same scale, so a hybrid sits
  within about 1 % of P2P on both axes. The effect is small because the rule acts on 3.4 % / 3.0 % of the decision set (1.3 M / 1.1 M passengers of 133.5 M).
* **Prediction check (AC2).** The whole-network hybrid agrees with the attributed prediction
  (`conditions.apply_rules_json` on the NW-59 table of the same configuration) to **1e-5 relative** under the observed gauge
  (fuel -8.9e-6, NOx all phases -8.5e-6, proxy R10/25/50 -5.4e-6 / -5.9e-6 / -6.5e-6; the hybrid is slightly *lower*). The gap is 0.13 % of the fuel effect it qualifies
  and 0.06 % of the proxy R25 effect (NOx all phases is a near-zero effect, -0.02 %: ratio 0.04). It sits on 8 legs of 30,061 where P2P-sourced and HS-sourced traffic share a leg whose aircraft come from one
  network (below). Under the **responsive** gauge (sensitivity) it is 1.9e-4 (fuel) and 3.7e-4 (proxy R25) of the total, 3 % of the effect, on 1,303 legs; NOx all phases
  has a gap of 0.46 of its (near-zero, +0.09 % predicted vs +0.05 % rerun) effect, so the *sign* of the NOx change is not reliable there.
  NW-59 expected the average attribution to be exact for the observed gauge and not for the responsive one; this confirms it at whole-network level.
* **Outside-the-decision-set routing is a stated choice and it matters more than the rule.** Markets the HS network flies nonstop but the ADR 0009 construction
  connects (6,492 markets, 1.5 % of passengers) keep their **P2P** route by default (`--hybrid-outside p2p`). Taking their **HS** nonstop route instead
  (`--hybrid-outside hs`) changes the headline hybrid from fuel -0.70 % / proxy +0.99 % to **-1.18 % / -0.60 %**; the reference rule "never connect" with outside = HS
  alone gives -0.48 % / -1.60 %. That change comes from the ADR 0009 floor and range rule, not from the conditions rule. With outside = HS the whole-network total equals the prediction to
  rounding (1e-11), which validates the construction. The hybrid-vs-P2P comparison therefore depends on which of the two pure networks is the reference for those markets.
* **The 1,500 nm threshold is partly a band-edge artefact** (last section; the step in point-to-point fuel per passenger-nm that creates it is made by the origin-band pricing pool): moving the ADR 0009 edge moves the step in point-to-point fuel and the fitted rule; the best fuel saving of a
  distance cut-off falls from -2.9 % to -1.0 to -2.2 % of the decision set when the edges are shifted, and the threshold itself moves with a single shifted edge, while the sign of the trade-off (fuel down, proxy up) holds in every variant.

## Files

| file | content |
|---|---|
| `tradeoff.{svg,png}` | **AC3 figure**: fuel vs proxy (R = 25 km); left absolute (P2P, HS, hybrids; headline and sensitivity), right hybrids as % change vs the run's own P2P (HS off scale, stated in the title) |
| `points.csv` | the numbers plotted: run, group, structure, label, fuel (Mt), proxy (1e13 kg-persons), % change vs the run's own P2P |
| `gap.csv`, `results.json` | per run and metric (fuel, NOx all phases, proxy R10/25/50): P2P, HS, hybrid totals; attributed prediction; gap; per-leg location of the fuel gap |
| `results_tables.md` | the same as tables, plus the band-edge tables |
| `band_edges.json`, `band_edges_fits.json`, `band_edge_scan.{svg,png,csv}`, `rules/bandedge_*.json` | the band-edge study (refitted rules, scans, same-market comparisons, step by mix source) |
| `rules/always_nonstop.json` | reference rule (never connect) used with outside = HS |
| `runs/<run>.json` | compact manifest of each national run (inputs sha256, parameters, hybrid block with the rule hash and decision counts, output sha256) |
| `routes/<run>.csv.gz` | the route of every market in the three networks and the rule's answer (headline runs) |
| `MODEL.txt` | modelling choices and limits |

Runs (every one a whole-network rerun with `cli pipeline --structure hybrid`; proxy by `cli exposure-proxy` on its `segments.csv`):

| run | rule | gauge | outside | group |
|---|---|---|---|---|
| `observed_fuel_led` | `observed_fuel_led.json` | observed | p2p | **headline** |
| `observed_both_axes` | `observed_both_axes.json` | observed | p2p | **headline** |
| `responsive_fuel_led` | `responsive_fuel_led.json` | responsive | p2p | sensitivity (ADR 0015) |
| `observed_fuel_led_hsout` | `observed_fuel_led.json` | observed | hs | sensitivity |
| `always_nonstop_hsout` | `rules/always_nonstop.json` | observed | hs | reference |
| `bandedge_*` | `rules/bandedge_*_fuel_led.json` (refitted) | observed | p2p | sensitivity (band edges) |

## Results (changes against the same run's own point-to-point network)

| run | connected (decision-set pax) | fuel | NOx all phases | proxy R10 | proxy R25 | proxy R50 |
|---|---|---|---|---|---|---|
| `observed_fuel_led` (headline) | 3.4 % | -0.70 % | -0.02 % | +0.89 % | +0.99 % | +1.03 % |
| `observed_both_axes` (headline) | 3.0 % | -0.70 % | -0.04 % | +0.78 % | +0.86 % | +0.88 % |
| `responsive_fuel_led` (sensitivity) | 4.3 % | -0.65 % | +0.05 % | +1.16 % | +1.26 % | +1.33 % |
| `observed_fuel_led_hsout` (sensitivity) | 3.4 % | -1.18 % | -0.24 % | -0.66 % | -0.60 % | -0.65 % |

Prediction vs rerun (fuel / proxy R25, % of the P2P network): headline `fuel_led` predicted -0.698 / +0.996, rerun -0.700 / +0.995;
`both_axes` -0.695 / +0.862 vs -0.696 / +0.861; responsive `fuel_led` -0.633 / +1.299 vs -0.651 / +1.262. Full table in `results_tables.md`.

**Where the observed-gauge gap sits** (`results.json` `leg_gap`): a leg's aircraft in the hybrid are those of one network. If P2P-sourced and HS-sourced routes share a leg, the
other network's passengers are costed at the P2P entry. 8 legs differ by more than 1e-6 (LAX-CVG -52 t, LIH-HNL -10 t, MGM-SLC -2.6 t, HNL-LIH -0.5 t, four of 1-2 kg); every one carries
both kinds of traffic and costs like the P2P network. The responsive gauge also changes the aircraft with each leg's own load, so 1,303 legs differ (532 like HS, 769 like neither).

## Verification

`tests/test_hybrid.py` (pipeline, hand numbers, limits: always-nonstop hybrid = P2P leg by leg, always-connect with outside = HS = HS leg by leg, conservation, floors, responsive
gauge, default output byte-identical to main), `tests/test_hybrid_report.py` (prediction, points, figure truth tests: plotted offsets equal the points table), `tests/test_hybrid_data.py` (committed files
recomputed from the committed NW-59 tables and rule files). Mutation checks: 10 + 8 planted bugs, all caught (`MODEL.txt`).

## Is the 1,500 nm threshold a band-edge artefact? (NW-61 flagged it)

The ADR 0009 stage-length bands (250, 500, 750, 1,000, **1,500**, 2,000, 2,500, 3,500 nm) decide which origin pool prices every point-to-point leg that no carrier flew nonstop
in 2019 (20,096 of 27,191 P2P nonstop markets, 11.6 % of P2P nonstop passengers, are priced this way), and they feed the payload-range test. Four reruns of the full pipeline (observed gauge, each
with its own NW-59 market table, refitted NW-61 rule and a hybrid whole-network run): the 1,500 edge moved to **1,250** and **1,750** nm, and all eight edges scaled by **5/6** and **7/6**
(1,500 -> 1,250 / 1,750 and every other edge shifted too). Gauge-calibration edges are not involved under `--gauge observed` and the calibration (fitted per band) was not redone, so no responsive variant was run.
The base rerun reproduces the committed NW-59 table exactly (max relative difference 0).

| variant | edge | best cut-off T (fuel scan) | saving at best T | saving at T = 1,500 | refitted fuel_led threshold | refitted rule: fuel / proxy R25 (attributed) | full-pipeline hybrid: fuel / proxy R25 |
|---|---|---|---|---|---|---|---|
| base | 1,500 | 1,500 | -2.91 % | -2.91 % | 1,501 | -2.91 % / +5.94 % | -0.70 % / +0.99 % |
| edge -> 1,250 | 1,250 | 1,350 | -1.64 % | -1.59 % | 1,262 | -1.74 % / +8.77 % | -0.42 % / +1.47 % |
| edge -> 1,750 | 1,750 | 1,650 | -2.15 % | -1.87 % | 1,668 | -1.67 % / +5.84 % | -0.40 % / +0.98 % |
| all x 5/6 | 1,250 | 1,650 | -1.04 % | -0.94 % | 1,332 | -1.33 % / +2.18 % | -0.31 % / +0.36 % |
| all x 7/6 | 1,750 | 1,650 | -1.10 % | -1.00 % | 1,332 | -1.12 % / +7.95 % | -0.27 % / +1.32 % |

(saving = attributed fuel change of the decision set vs all nonstop when markets longer than T connect, with the base rule's demand <= 86.2 pax/day and detour <= 1.046 conditions; the scan curves are in `band_edge_scan.*`.)

1. **The distance threshold follows the edge when only that edge moves, and does not when all edges scale.** Moving only the 1,500 edge to 1,250 / 1,750 nm moves the refitted threshold from 1,501 to **1,262 / 1,668**
   (12 nm above and 82 nm below the new edge). Scaling all edges by 5/6 and 7/6 puts the edge at 1,250 / 1,750 and the refitted threshold at **1,332 in both** (82 nm above and 418 nm below the edge). A boundary that were a pure
   artefact would sit on the edge in both pairs; one that were a market property would not move. The single-edge test says artefact (at least in part); the scaled test is ambiguous because those variants also move every other edge, the 1,000 nm one included.
2. **The size of the effect falls.** The best fuel saving of a distance cut-off drops from -2.91 % to between -1.04 and -2.15 % of the decision-set total, and the whole-network hybrid saving from -0.70 % to -0.27 to -0.42 %.
   The `both_axes` rule connects 3.0 % of decision-set passengers at the base edges but 0.0 to 0.07 % in all four shifted variants (its distance split goes to 3,516 nm, 1,380 nm with 0.07 % of passengers, or disappears), so it is **not stable**.
3. **Mechanism, tested.** Per passenger-nautical-mile, point-to-point nonstop markets burn 1.19 times as much fuel in [1,500, 1,600) nm as in [1,400, 1,500) nm at the base edges; 1.07 and 1.05 when the edge is moved to
   1,250 / 1,750. Splitting by where the leg's aircraft came from: the step in **origin-band-priced** legs is 1.64 at the base edge, 1.04 / 0.99 at 1,500 when the edge is elsewhere, and 1.16 / 1.14 at the new edge
   (1,250 / 1,750). In legs with an **observed T-100** mix it is a mild 1.07 whatever the edge. So most of the step in P2P fuel at 1,500 nm, which makes long thin markets look better connected just above 1,500 nm, comes from the pool
   switch of the ADR 0009 origin-band pricing, not from the aircraft observed flying those distances. Observed legs keep a real but small step (about 7 %). Why the origin-band pool changes so much at that edge (which types it adds or
   drops) was not decomposed.
4. **What survives.** In every variant a distance-plus-demand rule still saves some decision-set fuel (1.0 to 2.9 % attributed) and connects markets of 1,250 to 1,700 nm and above; the proxy always rises (+0.4 to +1.5 % of the network P2P
   proxy at R25 for the full-pipeline hybrids); every refitted fuel rule has a thin-demand condition (at most 76.7 to 87.8 pax/day) and four of five also have a low-detour condition (`hs_detour` at most 1.007 to 1.048). So "hub-and-spoke saves fuel for long, thin
   markets whose hub detour is small" is stable. "The boundary is at 1,500 nm" is not: it is somewhere between about 1,250 and 1,700 nm, and the base value sits where the pricing pool changes.

Limits: one rerun per variant, no uncertainty intervals on the thresholds; the shift test does not separate the payload-range test from the pool pricing (both use the edges); band edges of the responsive-gauge calibration were not shifted.

## Reproduce

    source .tools/env.sh && bash project/scripts/hybrid_runs.sh /tmp/nw62         # the nine national runs, scratch, about 6 minutes warm
    for v in base e1500_1250 e1500_1750 scale0.833 scale1.167; do
      uv run --directory project -p 3.11 python scripts/hybrid_band_edges.py run $v /tmp/nw62/band; done
    uv run --directory project -p 3.11 python scripts/hybrid_band_edges.py fit /tmp/nw62/band ../data/hybrid
    uv run --directory project -p 3.11 python scripts/hybrid_results.py --runs /tmp/nw62 --band /tmp/nw62/band
    uv run --directory project -p 3.11 pytest -q tests/test_hybrid.py tests/test_hybrid_report.py tests/test_hybrid_data.py

Note: `band_edges_fits.json` and `rules/bandedge_*` are written by `hybrid_band_edges.py fit` and must exist before `hybrid_runs.sh` (which uses the refitted rules) and `hybrid_results.py`; the committed ones are the
output of that order. The figures use fixed rc parameters and no timestamps (SVG/PNG are byte-stable, tested).
