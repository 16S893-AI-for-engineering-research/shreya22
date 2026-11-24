# Conditions map (NW-61, ADR 0014)

Where does hub-and-spoke (HS) or constructed point-to-point (P2P) have less **fuel**, and less of the **interim NOx
population-proximity proxy** (ADR 0013), market by market; interpretable rules for it; candidate hybrid rules for NW-62.
**Every "proxy" number here is the ADR 0013 proxy (near-ground NOx kg x persons within R km of the airports). It is not
exposure and not health burden.** Fuel and proxy are reported on separate axes; no exchange rate is assumed.

Inputs: the committed NW-59 market tables `data/market/national-2019Q1-{observed,responsive}` (national Q1 2019, 65,642
markets, 2019 carrier hubs, `--p2p-rule adr0009`, ground on). `responsive` is the ADR 0015 intent (the pipeline default is
still `observed`, pending review); both are shown. Code: `project/src/conditions.py`, `project/scripts/run_conditions.py`
(this directory), `project/scripts/conditions_variants.py` (robustness reruns, scratch only), tests
`project/tests/test_conditions.py`. Rerunning `run_conditions.py` reproduces every file here byte for byte.

## Read this first

* **Attribution is average cost per passenger on each leg** (non-unique on shared legs). NW-59 checked it against
  whole-pipeline marginal reruns on 33 markets: under the **responsive gauge the average attribution differs from marginal
  by a median 3-13 % per market (max about 50 %)**, depending on metric and structure (observed gauge: agrees to rounding).
  Everything below inherits that error. A boundary fitted here is a **candidate** for the full-pipeline hybrid run (NW-62), not a result.
* **Decision set** = markets that P2P flies nonstop and HS connects through a hub (`routing_case = p2p_nonstop_hs_connecting`):
  17,814 markets, **28.3 % of passengers**. Only there can a hybrid choose. 68.7 % of passengers are nonstop in both
  structures (values differ only through leg loads, not a market-level choice). 1.5 % of passengers are
  HS-nonstop/P2P-connecting (HS lower on fuel for 70-83 % of them, on the proxy for 96-98 %): P2P is forced to connect there by
  the ADR 0009 range/floor rule, so P2P's own rule decides, not conditions. Those and the 1.6 % identical-connecting markets are not in the rules.
* Totals of the decision set are 24 % (fuel) and 17 % (proxy) of the P2P network totals; a hybrid acts on that part only.
  So -2.6 % on the decision set is about -0.6 % of the whole P2P network.
* Fuel = flight-phase fuel (`fuel_kg`, CO2-proportional). The proxy columns used are NOx, R = 25 km (R = 10 and 50 in the robustness table).

## Files

| file | content |
|---|---|
| `heatmap_distance_demand.{svg,png}` | HS/P2P ratio of fuel and of the proxy by stage length x demand/day, both gauges (figure AC1) |
| `tradeoff_scatter.{svg,png}` | per-market log2 fuel ratio vs log2 proxy ratio, quadrant passenger shares |
| `heatmap_data.csv` | the numbers behind the heatmaps (cell totals, counts, ratio, `shown`) |
| `conditions_table_{observed,responsive}.csv` | decision-set markets by distance x demand x detour x endpoint class: counts, passengers, fuel/proxy totals and ratios, share of passengers where P2P is lower |
| `rules_summary.json` | single-metric rules: depth-3 trees (3 fit weightings), logistic on 4 log features, passenger-weighted accuracy, baseline, cross-validated accuracy |
| `hybrid_rules/*.json`, `index.json` | machine-readable candidate hybrid rules for NW-62 (below) |
| `robustness.json` | AC3: every variant, refitted boundaries, transfer of the base hybrids |
| `results_tables.md` | all of the above as tables |

Figure encoding: colour is log2(sum of HS / sum of P2P) of the cell (cells with fewer than 10 markets are blank; the printed number is
the ratio). Purple = ratio below 1 (HS lower), orange = ratio above 1 (P2P lower). Truth tests check the plotted QuadMesh values, scatter offsets and
quadrant labels against the market tables. Figures use Matplotlib with fixed rc and no timestamps; SVG and PNG are byte-stable.

## What the data say (model outputs, not findings)

Decision set, passenger shares by which structure is lower (fuel / proxy):

| gauge | P2P lower on both | HS lower fuel, P2P lower proxy | P2P lower fuel, HS lower proxy | HS lower on both |
|---|---|---|---|---|
| observed | 97.3 % | 2.1 % | 0.0 % | 0.7 % |
| responsive | 92.9 % | 6.3 % | 0.0 % | 0.8 % |

* **Proxy: P2P is lower for 99.3 % (observed) / 99.1 % (responsive) of decision-set passengers.** The proxy heatmap has no cell with HS lower in
  the observed gauge and one thin cell (15 markets, 0.99) in the responsive one. The cause is not decomposed here; one mechanism
  not excluded by this analysis is that a hub connection adds a second landing/take-off and ground phase at a populous airport (untested). No tree, weighted any way, beats "always nonstop" on the proxy.
* **Fuel: HS is lower mainly at long stage lengths and thin demand.** HS/P2P cell ratios below 1 (observed gauge) at 1,500-2,000 nm (0.78-0.94
  for demand under 8/day, 0.80 at 32-64/day), 2,000-3,000 nm (0.64-0.90 under 8/day) and over 3,000 nm (0.30-0.50); above ~2,000 nm demand
  above 16/day is P2P. Under the responsive gauge the same cells plus the thinnest short markets under 250 nm (0.85 at under 2/day, 0.98 at 2-4/day) are also below 1; the cause is not decomposed.
  Short and dense markets are P2P in both.
* **Trade-off:** where fuel prefers HS the proxy prefers P2P for 2.1 % / 6.3 % of decision-set passengers (the "HS lower fuel, P2P lower proxy" column). The reverse never happens
  in this data. That is the part of the market set where the two axes disagree and where a hybrid that connects trades proxy for fuel.

## Interpretable rules and accuracy (passenger-weighted)

Depth <= 3 CART (own implementation, weighted Gini, <= 4 features: distance, demand/day, HS detour, number of small endpoints) and a logistic
model on the same four (logs). Accuracy is passenger-weighted, next to the majority baseline; cross-validated by market pair (a market and its reverse share a fold).

| gauge | metric | baseline (always the winner by passengers) | tree fitted on passengers | tree fitted on stake |x| = |HS - P2P| | logistic |
|---|---|---|---|---|---|
| observed | fuel | 97.27 % (always nonstop) | 97.27 % (collapses to the baseline) | 95.27 % (CV 95.67 %) | 97.26 % |
| observed | proxy R25 | 99.32 % | 99.32 % | 99.32 % | 99.32 % |
| responsive | fuel | 92.88 % | 92.88 % | 91.10 % (CV 90.92 %) | 92.60 % |
| responsive | proxy R25 | 99.14 % | 99.14 % | 99.14 % | 99.14 % |

**Honest reading: no rule beats the always-nonstop baseline on passenger-weighted accuracy.** The classes are very imbalanced (HS lower for
2.7 % / 7.1 % of fuel passengers), so accuracy is dominated by the baseline. The stake-weighted tree is *less* accurate than the baseline by
construction: it gives up accuracy to capture fuel where the differences are large. Hence the useful score is attributed totals, not accuracy:

* Fuel, stake-weighted tree (`fuel_led`): connects 3.4 % (observed) / 4.3 % (responsive) of decision-set passengers and captures 34 % / 38 %
  of the possible fuel saving in sample (CV: 7 % / 32 %). The observed-gauge boundary is **not stable out of sample**; the responsive one is.
* Proxy: no rule captures any of the possible proxy saving (the proxy oracle is 2.2 % / 1.2 % below all-nonstop; unreachable with <= 3 splits on these features).
* "Share of possible gain captured" = (best pure structure - rule) / (best pure structure - per-market oracle), attributed totals.

Fuel boundary (responsive, `hybrid_rules/responsive_fuel_led.json`): market demand <= 76.7 passengers/day **and** distance > 1,329 nm **and** HS
detour <= 1.046 -> connect through the hub; everything else nonstop. Observed: distance > 1,501 nm and demand <= 86.2/day and detour <= 1.046.
Several fitted distance thresholds (1,501, 1,489, 1,500 nm) sit on the 1,500 nm stage-length band edge used by the ADR 0009 construction and the
gauge calibration (edges 1,000 / 1,500 / 2,000 nm), so part of the boundary may be a model artefact rather than a market property. Not tested here.

## Candidate hybrids for NW-62 (`hybrid_rules/`)

Each JSON lists `features`, `leaves[{if:[{feature, op, threshold}], nonstop}]` and `applies_to` (decision-set markets only; all other markets keep their
routing). Evaluate with `conditions.apply_rules_json(spec, market_table)`; the file also carries the fit-data scores. Totals are attributed (average cost), vs all decision-set markets nonstop.

| gauge | candidate | connected pax share | fuel | proxy | meaning |
|---|---|---|---|---|---|
| observed | `fuel_led` | 3.4 % | -2.9 % | **+5.9 %** | connect where the stake-weighted tree says HS burns less fuel |
| observed | `both_axes` | 3.0 % | -2.9 % | **+5.1 %** | connect only where HS is lower on fuel **and** proxy |
| responsive | `fuel_led` | 4.3 % | -2.6 % | **+7.6 %** | as above |
| responsive | `both_axes` | 0.04 % | -0.8 % | -0.0 % | as above; with <= 3 splits the rule finds almost no market (CV proxy +4.5 %: unstable) |
| both | `proxy_led` | 0 % | 0 | 0 | the tree for the proxy is "always nonstop" |

Fuel and proxy move in opposite directions for `fuel_led`: that is the trade-off the project reports (ADR 0013). `both_axes` is
named for its label (market where HS wins both); in the observed gauge the tree still raises the proxy by 5.1 % because a depth-3 rule on four
features cannot isolate those markets (HS lower on both is only 0.7 % of decision-set passengers). **A rule that never worsens the proxy does not exist at this
depth**. NW-62 should evaluate `fuel_led` (both gauges) and `both_axes` with the full pipeline and report both axes.

## Robustness (AC3; `robustness.json`, `results_tables.md`)

National reruns of the full pipeline (`run_pipeline`) + market table in /tmp via `scripts/conditions_variants.py`; the base case rerun reproduces
the committed NW-59 tables exactly (max relative difference 0). Not committed: the 12 scratch market tables (~12 MB each). R = 10 / 50 need no rerun
(columns of the same tables). Variants: LF/seats guard off; fuel and NOx +15 % per departure (NW-46 per-departure bias); hub set = top-26 and
top-10 airports by demand; gauge elasticity x0.5 and x1.5 (responsive only).

* **Network ratio** (HS/P2P fuel; proxy): 1.07-1.21 and 1.18-1.59 across all 12 runs: HS higher on both axes in every run (signs robust, as NW-60 saw).
* **Proxy: P2P lower for 95.6-99.6 % of decision-set passengers in every variant and radius** (R = 10: 95.6-98.8 %; R = 25: 98.2-99.5 %; R = 50: 98.8-99.6 %).
  "P2P wins the proxy" is robust to everything tried; so is "no rule beats always-nonstop on the proxy" (one refit, LF guard off + responsive, finds a small
  demand < 38.7/day, large-endpoint, low-detour region; it does not hold out of sample here and was not examined further).
* **Fuel: the share of passengers for whom P2P is lower** ranges 88.0 % (top-10 hubs, responsive) to 98.1 % (+15 % per-departure bias, observed). Per-departure bias
  raises it (98.1 % vs 97.3 % observed); the top-26 and top-10 hub sets lower it (95.2 / 93.8 % observed, 89.4 / 88.0 % responsive); mechanisms not decomposed.
  The **root split** is not stable: `distance` in 6 of 12 fits (1,020-1,500 nm), `demand/day` (38.7-91.9) in the other 6; the same boundary can be written either way
  because long markets are thin. A `hs_detour <= 1.01-1.05` condition appears in every refit tree (15 occurrences).
* **Transfer of the base `fuel_led` rule to each variant's own totals:** fuel change -1.8 % to -4.9 %, proxy change +3.5 % to +14.1 % (always positive, largest with top-26 hubs).
  The sign of the trade-off (fuel down, proxy up) holds in all 12 runs. The responsive `both_axes` rule connects 0.04-0.5 % in the base-case-fitted form and is
  near zero everywhere.

Limits: one-at-a-time variants, no interaction; scratch tables for variants are not committed; only the base case has marginal-attribution evidence (NW-59, 33 markets).
No uncertainty intervals on the thresholds (the CV above is the only out-of-sample check). The `top-N` hub sets are not carrier hubs (ADR 0010).
