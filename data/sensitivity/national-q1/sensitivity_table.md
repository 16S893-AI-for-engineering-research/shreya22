# Sensitivity of the hub-and-spoke vs point-to-point difference: national (all US domestic airports; 2019 Q1; PLACEHOLDER hubs, NW-34 undecided)

Difference = hub-and-spoke minus point-to-point; relative to point-to-point. 'Survives' = sign equals the baseline sign. Outputs of a modelled prototype, not findings.

## Baseline

Share of passengers on segments absent from the T-100 mix (their fuel is NOT computed): P2P +4.47%, hub-and-spoke +9.83%.
A level with a different missing share is not like-for-like.

| metric | P2P | hub-and-spoke | HS - P2P | relative | sign |
|---|---|---|---|---|---|
| fuel_kg | 7.93237e+09 | 1.14948e+10 | 3.56247e+09 | +44.91% | +1 |
| nox_kg | 1.05537e+08 | 1.65672e+08 | 6.01345e+07 | +56.98% | +1 |

## Does the sign survive?

| axis | metric | levels | survive | all survive | relative-difference range |
|---|---|---|---|---|---|
| openap_fuel_bias | fuel_kg | 9 | 9 | yes | +42.12% to +55.67% |
| openap_fuel_bias | nox_kg | 9 | 9 | yes | +53.61% to +65.55% |
| load_factor | fuel_kg | 4 | 4 | yes | +32.57% to +56.97% |
| load_factor | nox_kg | 4 | 4 | yes | +44.17% to +69.43% |
| unmapped_treatment | fuel_kg | 1 | 1 | yes | +52.83% to +52.83% |
| unmapped_treatment | nox_kg | 1 | 1 | yes | +62.05% to +62.05% |
| hub_assign | fuel_kg | 1 | 1 | yes | +66.83% to +66.83% |
| hub_assign | nox_kg | 1 | 1 | yes | +69.40% to +69.40% |
| hub_set | fuel_kg | 6 | 6 | yes | +28.53% to +49.82% |
| hub_set | nox_kg | 6 | 6 | yes | +37.97% to +61.13% |
| p2p_rule | fuel_kg | 1 | 1 | yes | +82.79% to +82.79% |
| p2p_rule | nox_kg | 1 | 1 | yes | +97.01% to +97.01% |
| demand_scale | fuel_kg | 2 | 2 | yes | +44.91% to +44.91% |
| demand_scale | nox_kg | 2 | 2 | yes | +56.98% to +56.98% |

## openap_fuel_bias

Proxy: OpenAP per-flight fuel/NOx is biased low vs BTS T-2 (8-15%, NW-22 check)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| uniform +8.0% | fuel_kg | 8.56696e+09 | 1.24144e+10 | +44.91% | +0.00% | yes | +4.47% / +9.83% |
| uniform +8.0% | nox_kg | 1.1398e+08 | 1.78925e+08 | +56.98% | -0.00% | yes | +4.47% / +9.83% |
| uniform +11.5% | fuel_kg | 8.84459e+09 | 1.28167e+10 | +44.91% | +0.00% | yes | +4.47% / +9.83% |
| uniform +11.5% | nox_kg | 1.17674e+08 | 1.84724e+08 | +56.98% | -0.00% | yes | +4.47% / +9.83% |
| uniform +15.0% | fuel_kg | 9.12222e+09 | 1.32191e+10 | +44.91% | -0.00% | yes | +4.47% / +9.83% |
| uniform +15.0% | nox_kg | 1.21368e+08 | 1.90522e+08 | +56.98% | -0.00% | yes | +4.47% / +9.83% |
| per-departure +8.0% | fuel_kg | 8.61182e+09 | 1.30078e+10 | +51.05% | +6.14% | yes | +4.47% / +9.83% |
| per-departure +8.0% | nox_kg | 1.14269e+08 | 1.84954e+08 | +61.86% | +4.88% | yes | +4.47% / +9.83% |
| per-departure +15.0% | fuel_kg | 9.20633e+09 | 1.43316e+10 | +55.67% | +10.76% | yes | +4.47% / +9.83% |
| per-departure +15.0% | nox_kg | 1.2191e+08 | 2.01827e+08 | +65.55% | +8.57% | yes | +4.47% / +9.83% |
| T-2-measured types only +8.0% | fuel_kg | 8.25429e+09 | 1.18345e+10 | +43.37% | -1.54% | yes | +4.47% / +9.83% |
| T-2-measured types only +8.0% | nox_kg | 1.09987e+08 | 1.70608e+08 | +55.12% | -1.86% | yes | +4.47% / +9.83% |
| T-2-measured types only +15.0% | fuel_kg | 8.53598e+09 | 1.21317e+10 | +42.12% | -2.79% | yes | +4.47% / +9.83% |
| T-2-measured types only +15.0% | nox_kg | 1.1388e+08 | 1.74928e+08 | +53.61% | -3.37% | yes | +4.47% / +9.83% |
| unmeasured types only +8.0% | fuel_kg | 8.24503e+09 | 1.20748e+10 | +46.45% | +1.54% | yes | +4.47% / +9.83% |
| unmeasured types only +8.0% | nox_kg | 1.0953e+08 | 1.73989e+08 | +58.85% | +1.87% | yes | +4.47% / +9.83% |
| unmeasured types only +15.0% | fuel_kg | 8.51861e+09 | 1.25822e+10 | +47.70% | +2.79% | yes | +4.47% / +9.83% |
| unmeasured types only +15.0% | nox_kg | 1.13024e+08 | 1.81266e+08 | +60.38% | +3.40% | yes | +4.47% / +9.83% |

## load_factor

Proxy: load factor from T-100 passengers/seats (flight count = load / (seats x LF))

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| load factor x0.9 | fuel_kg | 8.81374e+09 | 1.2772e+10 | +44.91% | -0.00% | yes | +4.47% / +9.83% |
| load factor x0.9 | nox_kg | 1.17263e+08 | 1.8408e+08 | +56.98% | -0.00% | yes | +4.47% / +9.83% |
| load factor x1.1 | fuel_kg | 7.25145e+09 | 1.05111e+10 | +44.95% | +0.04% | yes | +4.47% / +9.83% |
| load factor x1.1 | nox_kg | 9.64964e+07 | 1.51543e+08 | +57.05% | +0.07% | yes | +4.47% / +9.83% |
| load factor hub tilt +10.0% | fuel_kg | 7.92862e+09 | 1.05111e+10 | +32.57% | -12.34% | yes | +4.47% / +9.83% |
| load factor hub tilt +10.0% | nox_kg | 1.05115e+08 | 1.51543e+08 | +44.17% | -12.81% | yes | +4.47% / +9.83% |
| load factor hub tilt -10.0% | fuel_kg | 8.13657e+09 | 1.2772e+10 | +56.97% | +12.06% | yes | +4.47% / +9.83% |
| load factor hub tilt -10.0% | nox_kg | 1.08645e+08 | 1.8408e+08 | +69.43% | +12.45% | yes | +4.47% / +9.83% |

## unmapped_treatment

Proxy: aircraft with no OpenAP model (~12% of national departures, NW-37)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| exclude | fuel_kg | 6.91781e+09 | 1.05726e+10 | +52.83% | +7.92% | yes | +4.47% / +9.83% |
| exclude | nox_kg | 9.54405e+07 | 1.54657e+08 | +62.05% | +5.07% | yes | +4.47% / +9.83% |

## hub_assign

Proxy: hub assignment rule (nearest vs first; ADR pending, NW-34)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| first | fuel_kg | 7.93237e+09 | 1.32337e+10 | +66.83% | +21.92% | yes | +4.47% / +13.26% |
| first | nox_kg | 1.05537e+08 | 1.78777e+08 | +69.40% | +12.42% | yes | +4.47% / +13.26% |

## hub_set

Proxy: hub set (undecided, NW-34)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| top3-by-demand | fuel_kg | 7.96794e+09 | 1.12945e+10 | +41.75% | -3.16% | yes | +11.14% / +11.19% |
| top3-by-demand | nox_kg | 1.06184e+08 | 1.59672e+08 | +50.37% | -6.61% | yes | +11.14% / +11.19% |
| top5-by-demand | fuel_kg | 7.96794e+09 | 1.13887e+10 | +42.93% | -1.98% | yes | +11.14% / +9.24% |
| top5-by-demand | nox_kg | 1.06184e+08 | 1.58855e+08 | +49.60% | -7.38% | yes | +11.14% / +9.24% |
| top10-by-demand | fuel_kg | 7.96794e+09 | 1.19373e+10 | +49.82% | +4.91% | yes | +11.14% / +9.93% |
| top10-by-demand | nox_kg | 1.06184e+08 | 1.71098e+08 | +61.13% | +4.15% | yes | +11.14% / +9.93% |
| top15-by-demand | fuel_kg | 7.96665e+09 | 1.10069e+10 | +38.16% | -6.75% | yes | +11.14% / +12.58% |
| top15-by-demand | nox_kg | 1.06164e+08 | 1.60226e+08 | +50.92% | -6.06% | yes | +11.14% / +12.58% |
| top20-by-demand | fuel_kg | 7.96172e+09 | 1.02332e+10 | +28.53% | -16.38% | yes | +11.17% / +14.02% |
| top20-by-demand | nox_kg | 1.06105e+08 | 1.4639e+08 | +37.97% | -19.01% | yes | +11.17% / +14.02% |
| placeholder-10 (baseline) | fuel_kg | 7.93237e+09 | 1.14948e+10 | +44.91% | +0.00% | yes | +4.47% / +9.83% |
| placeholder-10 (baseline) | nox_kg | 1.05537e+08 | 1.65672e+08 | +56.98% | +0.00% | yes | +4.47% / +9.83% |

## p2p_rule

Proxy: P2P nonstop rule among the implemented rules

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| all | fuel_kg | 6.2885e+09 | 1.14948e+10 | +82.79% | +37.88% | yes | +14.26% / +9.83% |
| all | nox_kg | 8.40934e+07 | 1.65672e+08 | +97.01% | +40.03% | yes | +14.26% / +9.83% |

## demand_scale

Proxy: DB1B 10% sample x10 / demand coverage

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| demand x0.9 | fuel_kg | 7.13913e+09 | 1.03454e+10 | +44.91% | -0.00% | yes | +4.47% / +9.83% |
| demand x0.9 | nox_kg | 9.49834e+07 | 1.49105e+08 | +56.98% | +0.00% | yes | +4.47% / +9.83% |
| demand x1.1 | fuel_kg | 8.72561e+09 | 1.26443e+10 | +44.91% | -0.00% | yes | +4.47% / +9.83% |
| demand x1.1 | nox_kg | 1.16091e+08 | 1.82239e+08 | +56.98% | +0.00% | yes | +4.47% / +9.83% |

## Pending (not computed)

- axis **p2p_feasibility**: P2P range-feasibility rule (ADR 0007) - pending NW-32 / NW-33
- metric **exposure** - pending NW-43
- metric **mortality** - pending NW-44
