# Sensitivity of the hub-and-spoke vs point-to-point difference: national v2 (all US domestic airports; 2019 Q1; national2019 hubs; adr0009; leg fill; LF guard; ground on; baseline gauge responsive)

Difference = hub-and-spoke minus point-to-point; relative to point-to-point. 'Survives' = sign equals the baseline sign. Outputs of a modelled prototype, not findings.

## Baseline

Share of passengers on segments absent from the T-100 mix (their fuel is NOT computed): P2P +0.00%, hub-and-spoke +0.00%.
A level with a different missing share is not like-for-like.

| metric | P2P | hub-and-spoke | HS - P2P | relative | sign |
|---|---|---|---|---|---|
| fuel_kg | 7.59348e+09 | 8.18455e+09 | 5.91067e+08 | +7.78% | +1 |
| nox_kg | 1.02645e+08 | 1.15351e+08 | 1.27068e+07 | +12.38% | +1 |
| exposure_proxy_NOx | 2.21399e+13 | 2.98384e+13 | 7.69849e+12 | +34.77% | +1 |
| exposure_proxy_NOx@R10 | 4.8817e+12 | 6.54491e+12 | 1.66321e+12 | +34.07% | +1 |
| exposure_proxy_NOx@R50 | 4.39014e+13 | 6.01895e+13 | 1.6288e+13 | +37.10% | +1 |
| exposure_proxy_NOx@origin0 | 2.19985e+13 | 2.96698e+13 | 7.67128e+12 | +34.87% | +1 |
| exposure_proxy_NOx@origin1 | 2.22813e+13 | 3.0007e+13 | 7.72569e+12 | +34.67% | +1 |
| exposure_proxy_nvPM | 1.16108e+11 | 1.386e+11 | 2.24922e+10 | +19.37% | +1 |
| exposure_proxy_nvPM@R10 | 2.599e+10 | 3.05429e+10 | 4.55297e+09 | +17.52% | +1 |
| exposure_proxy_nvPM@R50 | 2.30577e+11 | 2.79861e+11 | 4.92836e+10 | +21.37% | +1 |
| exposure_proxy_nvPM@origin0 | 1.15982e+11 | 1.38073e+11 | 2.20909e+10 | +19.05% | +1 |
| exposure_proxy_nvPM@origin1 | 1.16234e+11 | 1.39128e+11 | 2.28935e+10 | +19.70% | +1 |

## Does the sign survive?

| axis | metric | levels | survive | all survive | relative-difference range |
|---|---|---|---|---|---|
| openap_fuel_bias | fuel_kg | 9 | 9 | yes | +6.74% to +9.88% |
| openap_fuel_bias | nox_kg | 9 | 9 | yes | +10.97% to +14.66% |
| openap_fuel_bias | exposure_proxy_NOx | 9 | 9 | yes | +33.02% to +36.71% |
| openap_fuel_bias | exposure_proxy_nvPM | 9 | 9 | yes | +18.77% to +20.13% |
| load_factor | fuel_kg | 4 | 4 | yes | +4.99% to +10.54% |
| load_factor | nox_kg | 4 | 4 | yes | +8.90% to +15.68% |
| load_factor | exposure_proxy_NOx | 4 | 4 | yes | +32.49% to +37.08% |
| load_factor | exposure_proxy_nvPM | 4 | 4 | yes | +18.47% to +20.62% |
| lf_guard | fuel_kg | 5 | 5 | yes | +7.45% to +8.39% |
| lf_guard | nox_kg | 5 | 5 | yes | +12.11% to +12.92% |
| lf_guard | exposure_proxy_NOx | 5 | 5 | yes | +34.64% to +37.20% |
| lf_guard | exposure_proxy_nvPM | 5 | 5 | yes | +19.06% to +24.37% |
| unmapped_treatment | fuel_kg | 1 | 1 | yes | +9.58% to +9.58% |
| unmapped_treatment | nox_kg | 1 | 1 | yes | +13.51% to +13.51% |
| unmapped_treatment | exposure_proxy_NOx | 1 | 1 | yes | +36.05% to +36.05% |
| unmapped_treatment | exposure_proxy_nvPM | 1 | 1 | yes | +21.95% to +21.95% |
| gauge | fuel_kg | 3 | 3 | yes | +7.10% to +12.91% |
| gauge | nox_kg | 3 | 3 | yes | +11.21% to +14.01% |
| gauge | exposure_proxy_NOx | 3 | 3 | yes | +33.80% to +36.97% |
| gauge | exposure_proxy_nvPM | 3 | 3 | yes | +14.55% to +46.56% |
| ground | fuel_kg | 3 | 3 | yes | +7.78% to +7.78% |
| ground | nox_kg | 3 | 3 | yes | +12.38% to +12.38% |
| ground | exposure_proxy_NOx | 3 | 3 | yes | +34.34% to +36.38% |
| ground | exposure_proxy_nvPM | 3 | 3 | yes | +19.13% to +21.33% |
| proxy_radius_R | exposure_proxy_NOx | 2 | 2 | yes | +34.07% to +37.10% |
| proxy_radius_R | exposure_proxy_nvPM | 2 | 2 | yes | +17.52% to +21.37% |
| proxy_origin_share | exposure_proxy_NOx | 2 | 2 | yes | +34.67% to +34.87% |
| proxy_origin_share | exposure_proxy_nvPM | 2 | 2 | yes | +19.05% to +19.70% |
| p2p_adr0009_params | fuel_kg | 3 | 3 | yes | +7.78% to +7.84% |
| p2p_adr0009_params | nox_kg | 3 | 3 | yes | +11.92% to +12.48% |
| p2p_adr0009_params | exposure_proxy_NOx | 3 | 3 | yes | +32.28% to +35.40% |
| p2p_adr0009_params | exposure_proxy_nvPM | 3 | 3 | yes | +18.00% to +20.03% |
| p2p_rule | fuel_kg | 2 | 2 | yes | +7.38% to +8.08% |
| p2p_rule | nox_kg | 2 | 2 | yes | +11.01% to +13.64% |
| p2p_rule | exposure_proxy_NOx | 2 | 2 | yes | +26.91% to +39.21% |
| p2p_rule | exposure_proxy_nvPM | 2 | 2 | yes | +13.83% to +22.45% |
| leg_fill_fallback | fuel_kg | 1 | 1 | yes | +5.33% to +5.33% |
| leg_fill_fallback | nox_kg | 1 | 1 | yes | +9.78% to +9.78% |
| leg_fill_fallback | exposure_proxy_NOx | 1 | 1 | yes | +33.93% to +33.93% |
| leg_fill_fallback | exposure_proxy_nvPM | 1 | 1 | yes | +18.28% to +18.28% |
| hub_set | fuel_kg | 4 | 4 | yes | +7.94% to +26.48% |
| hub_set | nox_kg | 4 | 4 | yes | +14.53% to +60.53% |
| hub_set | exposure_proxy_NOx | 4 | 4 | yes | +28.46% to +119.03% |
| hub_set | exposure_proxy_nvPM | 4 | 4 | yes | +15.81% to +35.37% |
| hub_assign | fuel_kg | 1 | 1 | yes | +133.78% to +133.78% |
| hub_assign | nox_kg | 1 | 1 | yes | +222.75% to +222.75% |
| hub_assign | exposure_proxy_NOx | 1 | 1 | yes | +13.96% to +13.96% |
| hub_assign | exposure_proxy_nvPM | 1 | 0 | NO | -1.59% to -1.59% |
| demand_scale | fuel_kg | 2 | 2 | yes | +7.46% to +8.14% |
| demand_scale | nox_kg | 2 | 2 | yes | +11.54% to +13.08% |
| demand_scale | exposure_proxy_NOx | 2 | 2 | yes | +33.93% to +35.59% |
| demand_scale | exposure_proxy_nvPM | 2 | 2 | yes | +18.87% to +19.98% |

## openap_fuel_bias

Proxy: OpenAP per-flight fuel/NOx is biased low vs BTS T-2 (8-15%, NW-22 check)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| uniform +8.0% | fuel_kg | 8.20096e+09 | 8.83931e+09 | +7.78% | -0.00% | yes | +0.00% / +0.00% |
| uniform +8.0% | nox_kg | 1.10856e+08 | 1.2458e+08 | +12.38% | +0.00% | yes | +0.00% / +0.00% |
| uniform +8.0% | exposure_proxy_NOx | 2.35066e+13 | 3.17024e+13 | +34.87% | +0.09% | yes | +0.00% / +0.00% |
| uniform +8.0% | exposure_proxy_nvPM | 1.20827e+11 | 1.44326e+11 | +19.45% | +0.08% | yes | +0.00% / +0.00% |
| uniform +11.5% | fuel_kg | 8.46673e+09 | 9.12577e+09 | +7.78% | -0.00% | yes | +0.00% / +0.00% |
| uniform +11.5% | nox_kg | 1.14449e+08 | 1.28617e+08 | +12.38% | +0.00% | yes | +0.00% / +0.00% |
| uniform +11.5% | exposure_proxy_NOx | 2.41046e+13 | 3.25179e+13 | +34.90% | +0.13% | yes | +0.00% / +0.00% |
| uniform +11.5% | exposure_proxy_nvPM | 1.22892e+11 | 1.46831e+11 | +19.48% | +0.11% | yes | +0.00% / +0.00% |
| uniform +15.0% | fuel_kg | 8.7325e+09 | 9.41223e+09 | +7.78% | -0.00% | yes | +0.00% / +0.00% |
| uniform +15.0% | nox_kg | 1.18041e+08 | 1.32654e+08 | +12.38% | -0.00% | yes | +0.00% / +0.00% |
| uniform +15.0% | exposure_proxy_NOx | 2.47025e+13 | 3.33334e+13 | +34.94% | +0.17% | yes | +0.00% / +0.00% |
| uniform +15.0% | exposure_proxy_nvPM | 1.24956e+11 | 1.49336e+11 | +19.51% | +0.14% | yes | +0.00% / +0.00% |
| per-departure +8.0% | fuel_kg | 8.23427e+09 | 8.97351e+09 | +8.98% | +1.19% | yes | +0.00% / +0.00% |
| per-departure +8.0% | nox_kg | 1.10811e+08 | 1.25961e+08 | +13.67% | +1.29% | yes | +0.00% / +0.00% |
| per-departure +8.0% | exposure_proxy_NOx | 2.35066e+13 | 3.17024e+13 | +34.87% | +0.09% | yes | +0.00% / +0.00% |
| per-departure +8.0% | exposure_proxy_nvPM | 1.20827e+11 | 1.44326e+11 | +19.45% | +0.08% | yes | +0.00% / +0.00% |
| per-departure +15.0% | fuel_kg | 8.79497e+09 | 9.66384e+09 | +9.88% | +2.10% | yes | +0.00% / +0.00% |
| per-departure +15.0% | nox_kg | 1.17957e+08 | 1.35245e+08 | +14.66% | +2.28% | yes | +0.00% / +0.00% |
| per-departure +15.0% | exposure_proxy_NOx | 2.47025e+13 | 3.33334e+13 | +34.94% | +0.17% | yes | +0.00% / +0.00% |
| per-departure +15.0% | exposure_proxy_nvPM | 1.24956e+11 | 1.49336e+11 | +19.51% | +0.14% | yes | +0.00% / +0.00% |
| T-2-measured types only +8.0% | fuel_kg | 7.88673e+09 | 8.45519e+09 | +7.21% | -0.58% | yes | +0.00% / +0.00% |
| T-2-measured types only +8.0% | nox_kg | 1.06693e+08 | 1.19075e+08 | +11.61% | -0.77% | yes | +0.00% / +0.00% |
| T-2-measured types only +8.0% | exposure_proxy_NOx | 2.28539e+13 | 3.05815e+13 | +33.81% | -0.96% | yes | +0.00% / +0.00% |
| T-2-measured types only +8.0% | exposure_proxy_nvPM | 1.19071e+11 | 1.41744e+11 | +19.04% | -0.33% | yes | +0.00% / +0.00% |
| T-2-measured types only +15.0% | fuel_kg | 8.14331e+09 | 8.69199e+09 | +6.74% | -1.05% | yes | +0.00% / +0.00% |
| T-2-measured types only +15.0% | nox_kg | 1.10236e+08 | 1.22334e+08 | +10.97% | -1.40% | yes | +0.00% / +0.00% |
| T-2-measured types only +15.0% | exposure_proxy_NOx | 2.34786e+13 | 3.12317e+13 | +33.02% | -1.75% | yes | +0.00% / +0.00% |
| T-2-measured types only +15.0% | exposure_proxy_nvPM | 1.21663e+11 | 1.44495e+11 | +18.77% | -0.60% | yes | +0.00% / +0.00% |
| unmeasured types only +8.0% | fuel_kg | 7.90772e+09 | 8.56868e+09 | +8.36% | +0.57% | yes | +0.00% / +0.00% |
| unmeasured types only +8.0% | nox_kg | 1.06808e+08 | 1.20856e+08 | +13.15% | +0.77% | yes | +0.00% / +0.00% |
| unmeasured types only +8.0% | exposure_proxy_NOx | 2.27927e+13 | 3.09593e+13 | +35.83% | +1.06% | yes | +0.00% / +0.00% |
| unmeasured types only +8.0% | exposure_proxy_nvPM | 1.17865e+11 | 1.41182e+11 | +19.78% | +0.41% | yes | +0.00% / +0.00% |
| unmeasured types only +15.0% | fuel_kg | 8.18267e+09 | 8.90479e+09 | +8.82% | +1.04% | yes | +0.00% / +0.00% |
| unmeasured types only +15.0% | nox_kg | 1.1045e+08 | 1.25672e+08 | +13.78% | +1.40% | yes | +0.00% / +0.00% |
| unmeasured types only +15.0% | exposure_proxy_NOx | 2.33638e+13 | 3.19401e+13 | +36.71% | +1.94% | yes | +0.00% / +0.00% |
| unmeasured types only +15.0% | exposure_proxy_nvPM | 1.19402e+11 | 1.43441e+11 | +20.13% | +0.76% | yes | +0.00% / +0.00% |

## load_factor

Proxy: load factor from T-100 passengers/seats (flight count = load / (seats x LF))

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| load factor x0.9 | fuel_kg | 8.28081e+09 | 8.92924e+09 | +7.83% | +0.05% | yes | +0.00% / +0.00% |
| load factor x0.9 | nox_kg | 1.12694e+08 | 1.26847e+08 | +12.56% | +0.18% | yes | +0.00% / +0.00% |
| load factor x0.9 | exposure_proxy_NOx | 2.43292e+13 | 3.26406e+13 | +34.16% | -0.61% | yes | +0.00% / +0.00% |
| load factor x0.9 | exposure_proxy_nvPM | 1.24584e+11 | 1.4862e+11 | +19.29% | -0.08% | yes | +0.00% / +0.00% |
| load factor x1.1 | fuel_kg | 7.04279e+09 | 7.60756e+09 | +8.02% | +0.24% | yes | +0.00% / +0.00% |
| load factor x1.1 | nox_kg | 9.486e+07 | 1.06618e+08 | +12.39% | +0.02% | yes | +0.00% / +0.00% |
| load factor x1.1 | exposure_proxy_NOx | 2.03873e+13 | 2.77034e+13 | +35.89% | +1.11% | yes | +0.00% / +0.00% |
| load factor x1.1 | exposure_proxy_nvPM | 1.08995e+11 | 1.30784e+11 | +19.99% | +0.62% | yes | +0.00% / +0.00% |
| load factor hub tilt +10.0% | fuel_kg | 7.2758e+09 | 7.63904e+09 | +4.99% | -2.79% | yes | +0.00% / +0.00% |
| load factor hub tilt +10.0% | nox_kg | 9.82886e+07 | 1.07036e+08 | +8.90% | -3.48% | yes | +0.00% / +0.00% |
| load factor hub tilt +10.0% | exposure_proxy_NOx | 2.09697e+13 | 2.77835e+13 | +32.49% | -2.28% | yes | +0.00% / +0.00% |
| load factor hub tilt +10.0% | exposure_proxy_nvPM | 1.10674e+11 | 1.31117e+11 | +18.47% | -0.90% | yes | +0.00% / +0.00% |
| load factor hub tilt -10.0% | fuel_kg | 8.04778e+09 | 8.89575e+09 | +10.54% | +2.75% | yes | +0.00% / +0.00% |
| load factor hub tilt -10.0% | nox_kg | 1.09264e+08 | 1.264e+08 | +15.68% | +3.30% | yes | +0.00% / +0.00% |
| load factor hub tilt -10.0% | exposure_proxy_NOx | 2.37473e+13 | 3.25517e+13 | +37.08% | +2.30% | yes | +0.00% / +0.00% |
| load factor hub tilt -10.0% | exposure_proxy_nvPM | 1.22917e+11 | 1.48264e+11 | +20.62% | +1.25% | yes | +0.00% / +0.00% |

## lf_guard

Proxy: flight-count guard on degenerate T-100 load factors (NW-57)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| unguarded (lf_floor 0, min seats 0) | fuel_kg | 7.89014e+09 | 8.50063e+09 | +7.74% | -0.05% | yes | +0.00% / +0.00% |
| unguarded (lf_floor 0, min seats 0) | nox_kg | 1.05973e+08 | 1.18961e+08 | +12.26% | -0.12% | yes | +0.00% / +0.00% |
| unguarded (lf_floor 0, min seats 0) | exposure_proxy_NOx | 2.26471e+13 | 3.10709e+13 | +37.20% | +2.42% | yes | +0.00% / +0.00% |
| unguarded (lf_floor 0, min seats 0) | exposure_proxy_nvPM | 1.20205e+11 | 1.49499e+11 | +24.37% | +5.00% | yes | +0.00% / +0.00% |
| lf_floor 0.3 | fuel_kg | 7.69786e+09 | 8.27145e+09 | +7.45% | -0.33% | yes | +0.00% / +0.00% |
| lf_floor 0.3 | nox_kg | 1.03708e+08 | 1.16268e+08 | +12.11% | -0.27% | yes | +0.00% / +0.00% |
| lf_floor 0.3 | exposure_proxy_NOx | 2.22999e+13 | 3.00256e+13 | +34.64% | -0.13% | yes | +0.00% / +0.00% |
| lf_floor 0.3 | exposure_proxy_nvPM | 1.17754e+11 | 1.40193e+11 | +19.06% | -0.32% | yes | +0.00% / +0.00% |
| lf_floor 0.7 | fuel_kg | 7.43829e+09 | 8.062e+09 | +8.39% | +0.60% | yes | +0.00% / +0.00% |
| lf_floor 0.7 | nox_kg | 1.00924e+08 | 1.13959e+08 | +12.92% | +0.54% | yes | +0.00% / +0.00% |
| lf_floor 0.7 | exposure_proxy_NOx | 2.17199e+13 | 2.93982e+13 | +35.35% | +0.58% | yes | +0.00% / +0.00% |
| lf_floor 0.7 | exposure_proxy_nvPM | 1.12962e+11 | 1.35603e+11 | +20.04% | +0.67% | yes | +0.00% / +0.00% |
| min seats 5 | fuel_kg | 7.59493e+09 | 8.18568e+09 | +7.78% | -0.01% | yes | +0.00% / +0.00% |
| min seats 5 | nox_kg | 1.02657e+08 | 1.15361e+08 | +12.38% | -0.00% | yes | +0.00% / +0.00% |
| min seats 5 | exposure_proxy_NOx | 2.21415e+13 | 2.98399e+13 | +34.77% | -0.00% | yes | +0.00% / +0.00% |
| min seats 5 | exposure_proxy_nvPM | 1.16137e+11 | 1.38626e+11 | +19.36% | -0.01% | yes | +0.00% / +0.00% |
| min seats 20 | fuel_kg | 7.51491e+09 | 8.13423e+09 | +8.24% | +0.46% | yes | +0.00% / +0.00% |
| min seats 20 | nox_kg | 1.02005e+08 | 1.14933e+08 | +12.67% | +0.30% | yes | +0.00% / +0.00% |
| min seats 20 | exposure_proxy_NOx | 2.20651e+13 | 2.97662e+13 | +34.90% | +0.13% | yes | +0.00% / +0.00% |
| min seats 20 | exposure_proxy_nvPM | 1.14933e+11 | 1.37466e+11 | +19.61% | +0.23% | yes | +0.00% / +0.00% |

## unmapped_treatment

Proxy: aircraft with no OpenAP model (~12% of national departures, NW-37)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| exclude | fuel_kg | 7.01698e+09 | 7.68931e+09 | +9.58% | +1.80% | yes | +0.00% / +0.00% |
| exclude | nox_kg | 9.72915e+07 | 1.10432e+08 | +13.51% | +1.13% | yes | +0.00% / +0.00% |
| exclude | exposure_proxy_NOx | 2.10712e+13 | 2.86666e+13 | +36.05% | +1.27% | yes | +0.00% / +0.00% |
| exclude | exposure_proxy_nvPM | 1.05716e+11 | 1.28926e+11 | +21.95% | +2.58% | yes | +0.00% / +0.00% |

## gauge

Proxy: aircraft size responds to leg demand (ADR 0015, NW-60)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| gauge observed | fuel_kg | 7.41747e+09 | 8.37511e+09 | +12.91% | +5.13% | yes | +0.00% / +0.00% |
| gauge observed | nox_kg | 1.02178e+08 | 1.14538e+08 | +12.10% | -0.28% | yes | +0.00% / +0.00% |
| gauge observed | exposure_proxy_NOx | 2.18929e+13 | 2.99864e+13 | +36.97% | +2.20% | yes | +0.00% / +0.00% |
| gauge observed | exposure_proxy_nvPM | 1.08466e+11 | 1.5897e+11 | +46.56% | +27.19% | yes | +0.00% / +0.00% |
| gauge responsive x0.5 | fuel_kg | 7.47441e+09 | 8.14216e+09 | +8.93% | +1.15% | yes | +0.00% / +0.00% |
| gauge responsive x0.5 | nox_kg | 1.02058e+08 | 1.13502e+08 | +11.21% | -1.17% | yes | +0.00% / +0.00% |
| gauge responsive x0.5 | exposure_proxy_NOx | 2.19428e+13 | 2.936e+13 | +33.80% | -0.97% | yes | +0.00% / +0.00% |
| gauge responsive x0.5 | exposure_proxy_nvPM | 1.11217e+11 | 1.41114e+11 | +26.88% | +7.51% | yes | +0.00% / +0.00% |
| gauge responsive x1.5 | fuel_kg | 7.76537e+09 | 8.31673e+09 | +7.10% | -0.68% | yes | +0.00% / +0.00% |
| gauge responsive x1.5 | nox_kg | 1.03908e+08 | 1.18461e+08 | +14.01% | +1.63% | yes | +0.00% / +0.00% |
| gauge responsive x1.5 | exposure_proxy_NOx | 2.24608e+13 | 3.06366e+13 | +36.40% | +1.63% | yes | +0.00% / +0.00% |
| gauge responsive x1.5 | exposure_proxy_nvPM | 1.23082e+11 | 1.40984e+11 | +14.55% | -4.83% | yes | +0.00% / +0.00% |

## ground

Proxy: taxi/idle and APU emissions at the airport (ADR 0012, NW-55)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| ground off | fuel_kg | 7.59348e+09 | 8.18455e+09 | +7.78% | +0.00% | yes | +0.00% / +0.00% |
| ground off | nox_kg | 1.02645e+08 | 1.15351e+08 | +12.38% | +0.00% | yes | +0.00% / +0.00% |
| ground off | exposure_proxy_NOx | 1.70839e+13 | 2.32998e+13 | +36.38% | +1.61% | yes | +0.00% / +0.00% |
| ground off | exposure_proxy_nvPM | 5.89883e+10 | 7.1573e+10 | +21.33% | +1.96% | yes | +0.00% / +0.00% |
| taxi source icao | fuel_kg | 7.59348e+09 | 8.18455e+09 | +7.78% | +0.00% | yes | +0.00% / +0.00% |
| taxi source icao | nox_kg | 1.02645e+08 | 1.15351e+08 | +12.38% | +0.00% | yes | +0.00% / +0.00% |
| taxi source icao | exposure_proxy_NOx | 2.20966e+13 | 2.96842e+13 | +34.34% | -0.43% | yes | +0.00% / +0.00% |
| taxi source icao | exposure_proxy_nvPM | 1.1599e+11 | 1.3818e+11 | +19.13% | -0.24% | yes | +0.00% / +0.00% |
| APU off | fuel_kg | 7.59348e+09 | 8.18455e+09 | +7.78% | +0.00% | yes | +0.00% / +0.00% |
| APU off | nox_kg | 1.02645e+08 | 1.15351e+08 | +12.38% | +0.00% | yes | +0.00% / +0.00% |
| APU off | exposure_proxy_NOx | 2.13294e+13 | 2.88158e+13 | +35.10% | +0.33% | yes | +0.00% / +0.00% |
| APU off | exposure_proxy_nvPM | 6.99418e+10 | 8.33778e+10 | +19.21% | -0.16% | yes | +0.00% / +0.00% |

## proxy_radius_R

Proxy: exposure proxy: radius R of the population weighting (ADR 0013)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| R = 10 km (proxy) | exposure_proxy_NOx | 4.8817e+12 | 6.54491e+12 | +34.07% | -0.70% | yes | +0.00% / +0.00% |
| R = 10 km (proxy) | exposure_proxy_nvPM | 2.599e+10 | 3.05429e+10 | +17.52% | -1.85% | yes | +0.00% / +0.00% |
| R = 50 km (proxy) | exposure_proxy_NOx | 4.39014e+13 | 6.01895e+13 | +37.10% | +2.33% | yes | +0.00% / +0.00% |
| R = 50 km (proxy) | exposure_proxy_nvPM | 2.30577e+11 | 2.79861e+11 | +21.37% | +2.00% | yes | +0.00% / +0.00% |

## proxy_origin_share

Proxy: exposure proxy: origin/destination split of LTO mass (NW-58)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| origin_share = 0 (proxy) | exposure_proxy_NOx | 2.19985e+13 | 2.96698e+13 | +34.87% | +0.10% | yes | +0.00% / +0.00% |
| origin_share = 0 (proxy) | exposure_proxy_nvPM | 1.15982e+11 | 1.38073e+11 | +19.05% | -0.32% | yes | +0.00% / +0.00% |
| origin_share = 1 (proxy) | exposure_proxy_NOx | 2.22813e+13 | 3.0007e+13 | +34.67% | -0.10% | yes | +0.00% / +0.00% |
| origin_share = 1 (proxy) | exposure_proxy_nvPM | 1.16234e+11 | 1.39128e+11 | +19.70% | +0.32% | yes | +0.00% / +0.00% |

## p2p_adr0009_params

Proxy: ADR 0009 P2P construction parameters (demand floor, reserve alternate)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| demand floor 0 pax/day | fuel_kg | 7.59376e+09 | 8.18455e+09 | +7.78% | -0.00% | yes | +0.00% / +0.00% |
| demand floor 0 pax/day | nox_kg | 1.02553e+08 | 1.15351e+08 | +12.48% | +0.10% | yes | +0.00% / +0.00% |
| demand floor 0 pax/day | exposure_proxy_NOx | 2.20376e+13 | 2.98384e+13 | +35.40% | +0.63% | yes | +0.00% / +0.00% |
| demand floor 0 pax/day | exposure_proxy_nvPM | 1.15475e+11 | 1.386e+11 | +20.03% | +0.65% | yes | +0.00% / +0.00% |
| demand floor 5 pax/day | fuel_kg | 7.58933e+09 | 8.18455e+09 | +7.84% | +0.06% | yes | +0.00% / +0.00% |
| demand floor 5 pax/day | nox_kg | 1.03066e+08 | 1.15351e+08 | +11.92% | -0.46% | yes | +0.00% / +0.00% |
| demand floor 5 pax/day | exposure_proxy_NOx | 2.25572e+13 | 2.98384e+13 | +32.28% | -2.49% | yes | +0.00% / +0.00% |
| demand floor 5 pax/day | exposure_proxy_nvPM | 1.1746e+11 | 1.386e+11 | +18.00% | -1.37% | yes | +0.00% / +0.00% |
| alternate 100 nm | fuel_kg | 7.59348e+09 | 8.18455e+09 | +7.78% | +0.00% | yes | +0.00% / +0.00% |
| alternate 100 nm | nox_kg | 1.02645e+08 | 1.15351e+08 | +12.38% | +0.00% | yes | +0.00% / +0.00% |
| alternate 100 nm | exposure_proxy_NOx | 2.21399e+13 | 2.98384e+13 | +34.77% | +0.00% | yes | +0.00% / +0.00% |
| alternate 100 nm | exposure_proxy_nvPM | 1.16108e+11 | 1.386e+11 | +19.37% | +0.00% | yes | +0.00% / +0.00% |

## p2p_rule

Proxy: P2P nonstop rule among the implemented rules

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| observed | fuel_kg | 7.6217e+09 | 8.18455e+09 | +7.38% | -0.40% | yes | +0.00% / +0.00% |
| observed | nox_kg | 1.03912e+08 | 1.15351e+08 | +11.01% | -1.37% | yes | +0.00% / +0.00% |
| observed | exposure_proxy_NOx | 2.3511e+13 | 2.98384e+13 | +26.91% | -7.86% | yes | +0.00% / +0.00% |
| observed | exposure_proxy_nvPM | 1.21762e+11 | 1.386e+11 | +13.83% | -5.54% | yes | +0.00% / +0.00% |
| all | fuel_kg | 7.57241e+09 | 8.18455e+09 | +8.08% | +0.30% | yes | +0.00% / +0.00% |
| all | nox_kg | 1.01506e+08 | 1.15351e+08 | +13.64% | +1.26% | yes | +0.00% / +0.00% |
| all | exposure_proxy_NOx | 2.14345e+13 | 2.98384e+13 | +39.21% | +4.44% | yes | +0.00% / +0.00% |
| all | exposure_proxy_nvPM | 1.13189e+11 | 1.386e+11 | +22.45% | +3.08% | yes | +0.00% / +0.00% |

## leg_fill_fallback

Proxy: aircraft mix of a leg the origin's band pool cannot price (NW-56)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| exclude network band | fuel_kg | 7.47973e+09 | 7.87853e+09 | +5.33% | -2.45% | yes | +0.66% / +2.06% |
| exclude network band | nox_kg | 1.00817e+08 | 1.10678e+08 | +9.78% | -2.60% | yes | +0.66% / +2.06% |
| exclude network band | exposure_proxy_NOx | 2.20004e+13 | 2.94644e+13 | +33.93% | -0.85% | yes | +0.66% / +2.06% |
| exclude network band | exposure_proxy_nvPM | 1.15347e+11 | 1.36428e+11 | +18.28% | -1.10% | yes | +0.66% / +2.06% |

## hub_set

Proxy: hub set (undecided, NW-34)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| top5-by-demand | fuel_kg | 7.55825e+09 | 9.55932e+09 | +26.48% | +18.69% | yes | +0.00% / +0.00% |
| top5-by-demand | nox_kg | 1.01963e+08 | 1.63677e+08 | +60.53% | +48.15% | yes | +0.00% / +0.00% |
| top5-by-demand | exposure_proxy_NOx | 2.22932e+13 | 4.88282e+13 | +119.03% | +84.26% | yes | +0.00% / +0.00% |
| top5-by-demand | exposure_proxy_nvPM | 1.16734e+11 | 1.58025e+11 | +35.37% | +16.00% | yes | +0.00% / +0.00% |
| top10-by-demand | fuel_kg | 7.5747e+09 | 8.62671e+09 | +13.89% | +6.10% | yes | +0.00% / +0.00% |
| top10-by-demand | nox_kg | 1.01901e+08 | 1.33977e+08 | +31.48% | +19.10% | yes | +0.00% / +0.00% |
| top10-by-demand | exposure_proxy_NOx | 2.20729e+13 | 3.51114e+13 | +59.07% | +24.30% | yes | +0.00% / +0.00% |
| top10-by-demand | exposure_proxy_nvPM | 1.15841e+11 | 1.36049e+11 | +17.44% | -1.93% | yes | +0.00% / +0.00% |
| top15-by-demand | fuel_kg | 7.5715e+09 | 8.26649e+09 | +9.18% | +1.40% | yes | +0.00% / +0.00% |
| top15-by-demand | nox_kg | 1.01813e+08 | 1.21014e+08 | +18.86% | +6.48% | yes | +0.00% / +0.00% |
| top15-by-demand | exposure_proxy_NOx | 2.23172e+13 | 3.26278e+13 | +46.20% | +11.43% | yes | +0.00% / +0.00% |
| top15-by-demand | exposure_proxy_nvPM | 1.17261e+11 | 1.45567e+11 | +24.14% | +4.77% | yes | +0.00% / +0.00% |
| top20-by-demand | fuel_kg | 7.57029e+09 | 8.17163e+09 | +7.94% | +0.16% | yes | +0.00% / +0.00% |
| top20-by-demand | nox_kg | 1.01668e+08 | 1.16441e+08 | +14.53% | +2.15% | yes | +0.00% / +0.00% |
| top20-by-demand | exposure_proxy_NOx | 2.2165e+13 | 2.84721e+13 | +28.46% | -6.32% | yes | +0.00% / +0.00% |
| top20-by-demand | exposure_proxy_nvPM | 1.16313e+11 | 1.34701e+11 | +15.81% | -3.56% | yes | +0.00% / +0.00% |

## hub_assign

Proxy: hub assignment rule (nearest vs first; ADR pending, NW-34)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| first | fuel_kg | 8.30684e+09 | 1.94201e+10 | +133.78% | +126.00% | yes | +0.00% / +0.00% |
| first | nox_kg | 1.1741e+08 | 3.78936e+08 | +222.75% | +210.37% | yes | +0.00% / +0.00% |
| first | exposure_proxy_NOx | 2.15497e+13 | 2.45573e+13 | +13.96% | -20.82% | yes | +0.00% / +0.00% |
| first | exposure_proxy_nvPM | 1.1236e+11 | 1.10571e+11 | -1.59% | -20.96% | NO | +0.00% / +0.00% |

## demand_scale

Proxy: DB1B 10% sample x10 / demand coverage

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| demand x0.9 | fuel_kg | 6.88345e+09 | 7.39712e+09 | +7.46% | -0.32% | yes | +0.00% / +0.00% |
| demand x0.9 | nox_kg | 9.26763e+07 | 1.03374e+08 | +11.54% | -0.84% | yes | +0.00% / +0.00% |
| demand x0.9 | exposure_proxy_NOx | 2.0008e+13 | 2.67964e+13 | +33.93% | -0.84% | yes | +0.00% / +0.00% |
| demand x0.9 | exposure_proxy_nvPM | 1.0706e+11 | 1.27268e+11 | +18.87% | -0.50% | yes | +0.00% / +0.00% |
| demand x1.1 | fuel_kg | 8.30188e+09 | 8.97747e+09 | +8.14% | +0.35% | yes | +0.00% / +0.00% |
| demand x1.1 | nox_kg | 1.12785e+08 | 1.27542e+08 | +13.08% | +0.70% | yes | +0.00% / +0.00% |
| demand x1.1 | exposure_proxy_NOx | 2.42802e+13 | 3.29211e+13 | +35.59% | +0.82% | yes | +0.00% / +0.00% |
| demand x1.1 | exposure_proxy_nvPM | 1.24974e+11 | 1.49939e+11 | +19.98% | +0.60% | yes | +0.00% / +0.00% |

## Pending (not computed)

- metric **exposure** - pending NW-43
- metric **mortality** - pending NW-44
