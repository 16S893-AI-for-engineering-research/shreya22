# Sensitivity of the hub-and-spoke vs point-to-point difference: national v2 (all US domestic airports; 2019 Q1; national2019 hubs; adr0009; leg fill; LF guard; ground on; baseline gauge observed)

Difference = hub-and-spoke minus point-to-point; relative to point-to-point. 'Survives' = sign equals the baseline sign. Outputs of a modelled prototype, not findings.

## Baseline

Share of passengers on segments absent from the T-100 mix (their fuel is NOT computed): P2P +0.00%, hub-and-spoke +0.00%.
A level with a different missing share is not like-for-like.

| metric | P2P | hub-and-spoke | HS - P2P | relative | sign |
|---|---|---|---|---|---|
| fuel_kg | 7.41747e+09 | 8.37511e+09 | 9.57639e+08 | +12.91% | +1 |
| nox_kg | 1.02178e+08 | 1.14538e+08 | 1.23607e+07 | +12.10% | +1 |
| exposure_proxy_NOx | 2.18929e+13 | 2.99864e+13 | 8.09341e+12 | +36.97% | +1 |
| exposure_proxy_NOx@R10 | 4.82934e+12 | 6.59709e+12 | 1.76776e+12 | +36.60% | +1 |
| exposure_proxy_NOx@R50 | 4.33849e+13 | 6.04988e+13 | 1.71139e+13 | +39.45% | +1 |
| exposure_proxy_NOx@origin0 | 2.19184e+13 | 3.01932e+13 | 8.27485e+12 | +37.75% | +1 |
| exposure_proxy_NOx@origin1 | 2.18675e+13 | 2.97795e+13 | 7.91198e+12 | +36.18% | +1 |
| exposure_proxy_nvPM | 1.08466e+11 | 1.5897e+11 | 5.05049e+10 | +46.56% | +1 |
| exposure_proxy_nvPM@R10 | 2.4482e+10 | 3.55726e+10 | 1.10906e+10 | +45.30% | +1 |
| exposure_proxy_nvPM@R50 | 2.14467e+11 | 3.21675e+11 | 1.07208e+11 | +49.99% | +1 |
| exposure_proxy_nvPM@origin0 | 1.10746e+11 | 1.63443e+11 | 5.26967e+10 | +47.58% | +1 |
| exposure_proxy_nvPM@origin1 | 1.06185e+11 | 1.54498e+11 | 4.83131e+10 | +45.50% | +1 |

## Does the sign survive?

| axis | metric | levels | survive | all survive | relative-difference range |
|---|---|---|---|---|---|
| openap_fuel_bias | fuel_kg | 9 | 9 | yes | +11.93% to +15.81% |
| openap_fuel_bias | nox_kg | 9 | 9 | yes | +11.21% to +14.29% |
| openap_fuel_bias | exposure_proxy_NOx | 9 | 9 | yes | +36.03% to +37.66% |
| openap_fuel_bias | exposure_proxy_nvPM | 9 | 9 | yes | +45.98% to +46.76% |
| load_factor | fuel_kg | 4 | 4 | yes | +9.27% to +16.19% |
| load_factor | nox_kg | 4 | 4 | yes | +8.54% to +15.30% |
| load_factor | exposure_proxy_NOx | 4 | 4 | yes | +33.84% to +39.63% |
| load_factor | exposure_proxy_nvPM | 4 | 4 | yes | +43.37% to +49.17% |
| lf_guard | fuel_kg | 5 | 5 | yes | +12.64% to +14.41% |
| lf_guard | nox_kg | 5 | 5 | yes | +11.94% to +13.57% |
| lf_guard | exposure_proxy_NOx | 5 | 5 | yes | +35.70% to +43.96% |
| lf_guard | exposure_proxy_nvPM | 5 | 5 | yes | +45.18% to +61.15% |
| unmapped_treatment | fuel_kg | 1 | 1 | yes | +13.55% to +13.55% |
| unmapped_treatment | nox_kg | 1 | 1 | yes | +12.08% to +12.08% |
| unmapped_treatment | exposure_proxy_NOx | 1 | 1 | yes | +35.96% to +35.96% |
| unmapped_treatment | exposure_proxy_nvPM | 1 | 1 | yes | +44.78% to +44.78% |
| gauge | fuel_kg | 3 | 3 | yes | +7.10% to +8.93% |
| gauge | nox_kg | 3 | 3 | yes | +11.21% to +14.01% |
| gauge | exposure_proxy_NOx | 3 | 3 | yes | +33.80% to +36.40% |
| gauge | exposure_proxy_nvPM | 3 | 3 | yes | +14.55% to +26.88% |
| ground | fuel_kg | 3 | 3 | yes | +12.91% to +12.91% |
| ground | nox_kg | 3 | 3 | yes | +12.10% to +12.10% |
| ground | exposure_proxy_NOx | 3 | 3 | yes | +34.69% to +36.69% |
| ground | exposure_proxy_nvPM | 3 | 3 | yes | +41.28% to +46.69% |
| proxy_radius_R | exposure_proxy_NOx | 2 | 2 | yes | +36.60% to +39.45% |
| proxy_radius_R | exposure_proxy_nvPM | 2 | 2 | yes | +45.30% to +49.99% |
| proxy_origin_share | exposure_proxy_NOx | 2 | 2 | yes | +36.18% to +37.75% |
| proxy_origin_share | exposure_proxy_nvPM | 2 | 2 | yes | +45.50% to +47.58% |
| p2p_adr0009_params | fuel_kg | 3 | 3 | yes | +12.39% to +13.01% |
| p2p_adr0009_params | nox_kg | 3 | 3 | yes | +11.46% to +12.24% |
| p2p_adr0009_params | exposure_proxy_NOx | 3 | 3 | yes | +34.13% to +37.59% |
| p2p_adr0009_params | exposure_proxy_nvPM | 3 | 3 | yes | +43.19% to +47.40% |
| p2p_rule | fuel_kg | 2 | 2 | yes | +10.21% to +14.13% |
| p2p_rule | nox_kg | 2 | 2 | yes | +9.14% to +12.79% |
| p2p_rule | exposure_proxy_NOx | 2 | 2 | yes | +27.98% to +41.82% |
| p2p_rule | exposure_proxy_nvPM | 2 | 2 | yes | +34.30% to +52.78% |
| leg_fill_fallback | fuel_kg | 1 | 1 | yes | +10.62% to +10.62% |
| leg_fill_fallback | nox_kg | 1 | 1 | yes | +9.08% to +9.08% |
| leg_fill_fallback | exposure_proxy_NOx | 1 | 1 | yes | +36.17% to +36.17% |
| leg_fill_fallback | exposure_proxy_nvPM | 1 | 1 | yes | +45.94% to +45.94% |
| hub_set | fuel_kg | 4 | 4 | yes | +12.18% to +25.13% |
| hub_set | nox_kg | 4 | 4 | yes | +14.65% to +30.01% |
| hub_set | exposure_proxy_NOx | 4 | 4 | yes | +33.09% to +86.39% |
| hub_set | exposure_proxy_nvPM | 4 | 4 | yes | +36.62% to +84.22% |
| hub_assign | fuel_kg | 1 | 1 | yes | +116.99% to +116.99% |
| hub_assign | nox_kg | 1 | 1 | yes | +161.82% to +161.82% |
| hub_assign | exposure_proxy_NOx | 1 | 1 | yes | +9.02% to +9.02% |
| hub_assign | exposure_proxy_nvPM | 1 | 0 | NO | -1.58% to -1.58% |
| demand_scale | fuel_kg | 2 | 2 | yes | +12.90% to +12.91% |
| demand_scale | nox_kg | 2 | 2 | yes | +12.08% to +12.10% |
| demand_scale | exposure_proxy_NOx | 2 | 2 | yes | +36.88% to +36.97% |
| demand_scale | exposure_proxy_nvPM | 2 | 2 | yes | +46.45% to +46.56% |

## openap_fuel_bias

Proxy: OpenAP per-flight fuel/NOx is biased low vs BTS T-2 (8-15%, NW-22 check)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| uniform +8.0% | fuel_kg | 8.01087e+09 | 9.04512e+09 | +12.91% | +0.00% | yes | +0.00% / +0.00% |
| uniform +8.0% | nox_kg | 1.10352e+08 | 1.23701e+08 | +12.10% | +0.00% | yes | +0.00% / +0.00% |
| uniform +8.0% | exposure_proxy_NOx | 2.3257e+13 | 3.18236e+13 | +36.83% | -0.13% | yes | +0.00% / +0.00% |
| uniform +8.0% | exposure_proxy_nvPM | 1.13001e+11 | 1.65379e+11 | +46.35% | -0.21% | yes | +0.00% / +0.00% |
| uniform +11.5% | fuel_kg | 8.27048e+09 | 9.33825e+09 | +12.91% | -0.00% | yes | +0.00% / +0.00% |
| uniform +11.5% | nox_kg | 1.13928e+08 | 1.2771e+08 | +12.10% | +0.00% | yes | +0.00% / +0.00% |
| uniform +11.5% | exposure_proxy_NOx | 2.38538e+13 | 3.26274e+13 | +36.78% | -0.19% | yes | +0.00% / +0.00% |
| uniform +11.5% | exposure_proxy_nvPM | 1.14986e+11 | 1.68182e+11 | +46.26% | -0.30% | yes | +0.00% / +0.00% |
| uniform +15.0% | fuel_kg | 8.53009e+09 | 9.63138e+09 | +12.91% | +0.00% | yes | +0.00% / +0.00% |
| uniform +15.0% | nox_kg | 1.17504e+08 | 1.31719e+08 | +12.10% | +0.00% | yes | +0.00% / +0.00% |
| uniform +15.0% | exposure_proxy_NOx | 2.44506e+13 | 3.34312e+13 | +36.73% | -0.24% | yes | +0.00% / +0.00% |
| uniform +15.0% | exposure_proxy_nvPM | 1.1697e+11 | 1.70986e+11 | +46.18% | -0.38% | yes | +0.00% / +0.00% |
| per-departure +8.0% | fuel_kg | 8.02674e+09 | 9.19544e+09 | +14.56% | +1.65% | yes | +0.00% / +0.00% |
| per-departure +8.0% | nox_kg | 1.10168e+08 | 1.24864e+08 | +13.34% | +1.24% | yes | +0.00% / +0.00% |
| per-departure +8.0% | exposure_proxy_NOx | 2.3257e+13 | 3.18236e+13 | +36.83% | -0.13% | yes | +0.00% / +0.00% |
| per-departure +8.0% | exposure_proxy_nvPM | 1.13001e+11 | 1.65379e+11 | +46.35% | -0.21% | yes | +0.00% / +0.00% |
| per-departure +15.0% | fuel_kg | 8.55985e+09 | 9.91323e+09 | +15.81% | +2.90% | yes | +0.00% / +0.00% |
| per-departure +15.0% | nox_kg | 1.1716e+08 | 1.33898e+08 | +14.29% | +2.19% | yes | +0.00% / +0.00% |
| per-departure +15.0% | exposure_proxy_NOx | 2.44506e+13 | 3.34312e+13 | +36.73% | -0.24% | yes | +0.00% / +0.00% |
| per-departure +15.0% | exposure_proxy_nvPM | 1.1697e+11 | 1.70986e+11 | +46.18% | -0.38% | yes | +0.00% / +0.00% |
| T-2-measured types only +8.0% | fuel_kg | 7.72008e+09 | 8.67493e+09 | +12.37% | -0.54% | yes | +0.00% / +0.00% |
| T-2-measured types only +8.0% | nox_kg | 1.06371e+08 | 1.18716e+08 | +11.61% | -0.49% | yes | +0.00% / +0.00% |
| T-2-measured types only +8.0% | exposure_proxy_NOx | 2.2632e+13 | 3.08821e+13 | +36.45% | -0.51% | yes | +0.00% / +0.00% |
| T-2-measured types only +8.0% | exposure_proxy_nvPM | 1.11358e+11 | 1.62854e+11 | +46.24% | -0.32% | yes | +0.00% / +0.00% |
| T-2-measured types only +15.0% | fuel_kg | 7.98485e+09 | 8.93727e+09 | +11.93% | -0.98% | yes | +0.00% / +0.00% |
| T-2-measured types only +15.0% | nox_kg | 1.1004e+08 | 1.22371e+08 | +11.21% | -0.89% | yes | +0.00% / +0.00% |
| T-2-measured types only +15.0% | exposure_proxy_NOx | 2.32787e+13 | 3.16659e+13 | +36.03% | -0.94% | yes | +0.00% / +0.00% |
| T-2-measured types only +15.0% | exposure_proxy_nvPM | 1.13889e+11 | 1.66252e+11 | +45.98% | -0.59% | yes | +0.00% / +0.00% |
| unmeasured types only +8.0% | fuel_kg | 7.70827e+09 | 8.7453e+09 | +13.45% | +0.54% | yes | +0.00% / +0.00% |
| unmeasured types only +8.0% | nox_kg | 1.06159e+08 | 1.19524e+08 | +12.59% | +0.49% | yes | +0.00% / +0.00% |
| unmeasured types only +8.0% | exposure_proxy_NOx | 2.2518e+13 | 3.09279e+13 | +37.35% | +0.38% | yes | +0.00% / +0.00% |
| unmeasured types only +8.0% | exposure_proxy_nvPM | 1.10109e+11 | 1.61495e+11 | +46.67% | +0.11% | yes | +0.00% / +0.00% |
| unmeasured types only +15.0% | fuel_kg | 7.96271e+09 | 9.06922e+09 | +13.90% | +0.99% | yes | +0.00% / +0.00% |
| unmeasured types only +15.0% | nox_kg | 1.09642e+08 | 1.23887e+08 | +12.99% | +0.90% | yes | +0.00% / +0.00% |
| unmeasured types only +15.0% | exposure_proxy_NOx | 2.30648e+13 | 3.17517e+13 | +37.66% | +0.69% | yes | +0.00% / +0.00% |
| unmeasured types only +15.0% | exposure_proxy_nvPM | 1.11546e+11 | 1.63704e+11 | +46.76% | +0.20% | yes | +0.00% / +0.00% |

## load_factor

Proxy: load factor from T-100 passengers/seats (flight count = load / (seats x LF))

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| load factor x0.9 | fuel_kg | 8.19516e+09 | 9.25718e+09 | +12.96% | +0.05% | yes | +0.00% / +0.00% |
| load factor x0.9 | nox_kg | 1.13049e+08 | 1.26742e+08 | +12.11% | +0.02% | yes | +0.00% / +0.00% |
| load factor x0.9 | exposure_proxy_NOx | 2.42387e+13 | 3.31602e+13 | +36.81% | -0.16% | yes | +0.00% / +0.00% |
| load factor x0.9 | exposure_proxy_nvPM | 1.19695e+11 | 1.75157e+11 | +46.34% | -0.23% | yes | +0.00% / +0.00% |
| load factor x1.1 | fuel_kg | 6.81501e+09 | 7.68941e+09 | +12.83% | -0.08% | yes | +0.00% / +0.00% |
| load factor x1.1 | nox_kg | 9.38337e+07 | 1.05163e+08 | +12.07% | -0.02% | yes | +0.00% / +0.00% |
| load factor x1.1 | exposure_proxy_NOx | 2.00443e+13 | 2.74719e+13 | +37.06% | +0.09% | yes | +0.00% / +0.00% |
| load factor x1.1 | exposure_proxy_nvPM | 9.95397e+10 | 1.45895e+11 | +46.57% | +0.01% | yes | +0.00% / +0.00% |
| load factor hub tilt +10.0% | fuel_kg | 7.08262e+09 | 7.73892e+09 | +9.27% | -3.64% | yes | +0.00% / +0.00% |
| load factor hub tilt +10.0% | nox_kg | 9.74794e+07 | 1.05806e+08 | +8.54% | -3.56% | yes | +0.00% / +0.00% |
| load factor hub tilt +10.0% | exposure_proxy_NOx | 2.06847e+13 | 2.76837e+13 | +33.84% | -3.13% | yes | +0.00% / +0.00% |
| load factor hub tilt +10.0% | exposure_proxy_nvPM | 1.02571e+11 | 1.47052e+11 | +43.37% | -3.20% | yes | +0.00% / +0.00% |
| load factor hub tilt -10.0% | fuel_kg | 7.92248e+09 | 9.20538e+09 | +16.19% | +3.28% | yes | +0.00% / +0.00% |
| load factor hub tilt -10.0% | nox_kg | 1.09337e+08 | 1.26068e+08 | +15.30% | +3.21% | yes | +0.00% / +0.00% |
| load factor hub tilt -10.0% | exposure_proxy_NOx | 2.35911e+13 | 3.29412e+13 | +39.63% | +2.67% | yes | +0.00% / +0.00% |
| load factor hub tilt -10.0% | exposure_proxy_nvPM | 1.16628e+11 | 1.73974e+11 | +49.17% | +2.61% | yes | +0.00% / +0.00% |

## lf_guard

Proxy: flight-count guard on degenerate T-100 load factors (NW-57)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| unguarded (lf_floor 0, min seats 0) | fuel_kg | 7.89552e+09 | 9.03339e+09 | +14.41% | +1.50% | yes | +0.00% / +0.00% |
| unguarded (lf_floor 0, min seats 0) | nox_kg | 1.06678e+08 | 1.21153e+08 | +13.57% | +1.47% | yes | +0.00% / +0.00% |
| unguarded (lf_floor 0, min seats 0) | exposure_proxy_NOx | 2.26169e+13 | 3.25594e+13 | +43.96% | +6.99% | yes | +0.00% / +0.00% |
| unguarded (lf_floor 0, min seats 0) | exposure_proxy_nvPM | 1.165e+11 | 1.87738e+11 | +61.15% | +14.59% | yes | +0.00% / +0.00% |
| lf_floor 0.3 | fuel_kg | 7.56696e+09 | 8.52321e+09 | +12.64% | -0.27% | yes | +0.00% / +0.00% |
| lf_floor 0.3 | nox_kg | 1.03542e+08 | 1.15971e+08 | +12.00% | -0.09% | yes | +0.00% / +0.00% |
| lf_floor 0.3 | exposure_proxy_NOx | 2.21044e+13 | 3.03617e+13 | +37.36% | +0.39% | yes | +0.00% / +0.00% |
| lf_floor 0.3 | exposure_proxy_nvPM | 1.11011e+11 | 1.62646e+11 | +46.51% | -0.05% | yes | +0.00% / +0.00% |
| lf_floor 0.7 | fuel_kg | 7.24479e+09 | 8.17727e+09 | +12.87% | -0.04% | yes | +0.00% / +0.00% |
| lf_floor 0.7 | nox_kg | 1.00443e+08 | 1.12437e+08 | +11.94% | -0.16% | yes | +0.00% / +0.00% |
| lf_floor 0.7 | exposure_proxy_NOx | 2.14971e+13 | 2.91723e+13 | +35.70% | -1.26% | yes | +0.00% / +0.00% |
| lf_floor 0.7 | exposure_proxy_nvPM | 1.05187e+11 | 1.52714e+11 | +45.18% | -1.38% | yes | +0.00% / +0.00% |
| min seats 5 | fuel_kg | 7.4405e+09 | 8.39038e+09 | +12.77% | -0.14% | yes | +0.00% / +0.00% |
| min seats 5 | nox_kg | 1.02361e+08 | 1.1466e+08 | +12.02% | -0.08% | yes | +0.00% / +0.00% |
| min seats 5 | exposure_proxy_NOx | 2.1922e+13 | 3.00101e+13 | +36.89% | -0.07% | yes | +0.00% / +0.00% |
| min seats 5 | exposure_proxy_nvPM | 1.08944e+11 | 1.59364e+11 | +46.28% | -0.28% | yes | +0.00% / +0.00% |
| min seats 20 | fuel_kg | 7.25122e+09 | 8.22612e+09 | +13.44% | +0.53% | yes | +0.00% / +0.00% |
| min seats 20 | nox_kg | 1.00864e+08 | 1.13314e+08 | +12.34% | +0.25% | yes | +0.00% / +0.00% |
| min seats 20 | exposure_proxy_NOx | 2.17202e+13 | 2.97148e+13 | +36.81% | -0.16% | yes | +0.00% / +0.00% |
| min seats 20 | exposure_proxy_nvPM | 1.0567e+11 | 1.54549e+11 | +46.26% | -0.31% | yes | +0.00% / +0.00% |

## unmapped_treatment

Proxy: aircraft with no OpenAP model (~12% of national departures, NW-37)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| exclude | fuel_kg | 6.82633e+09 | 7.75114e+09 | +13.55% | +0.64% | yes | +0.00% / +0.00% |
| exclude | nox_kg | 9.67346e+07 | 1.08424e+08 | +12.08% | -0.01% | yes | +0.00% / +0.00% |
| exclude | exposure_proxy_NOx | 2.09342e+13 | 2.84615e+13 | +35.96% | -1.01% | yes | +0.00% / +0.00% |
| exclude | exposure_proxy_nvPM | 9.9589e+10 | 1.44186e+11 | +44.78% | -1.78% | yes | +0.00% / +0.00% |

## gauge

Proxy: aircraft size responds to leg demand (ADR 0015, NW-60)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| gauge responsive | fuel_kg | 7.59348e+09 | 8.18455e+09 | +7.78% | -5.13% | yes | +0.00% / +0.00% |
| gauge responsive | nox_kg | 1.02645e+08 | 1.15351e+08 | +12.38% | +0.28% | yes | +0.00% / +0.00% |
| gauge responsive | exposure_proxy_NOx | 2.21399e+13 | 2.98384e+13 | +34.77% | -2.20% | yes | +0.00% / +0.00% |
| gauge responsive | exposure_proxy_nvPM | 1.16108e+11 | 1.386e+11 | +19.37% | -27.19% | yes | +0.00% / +0.00% |
| gauge responsive x0.5 | fuel_kg | 7.47441e+09 | 8.14216e+09 | +8.93% | -3.98% | yes | +0.00% / +0.00% |
| gauge responsive x0.5 | nox_kg | 1.02058e+08 | 1.13502e+08 | +11.21% | -0.88% | yes | +0.00% / +0.00% |
| gauge responsive x0.5 | exposure_proxy_NOx | 2.19428e+13 | 2.936e+13 | +33.80% | -3.17% | yes | +0.00% / +0.00% |
| gauge responsive x0.5 | exposure_proxy_nvPM | 1.11217e+11 | 1.41114e+11 | +26.88% | -19.68% | yes | +0.00% / +0.00% |
| gauge responsive x1.5 | fuel_kg | 7.76537e+09 | 8.31673e+09 | +7.10% | -5.81% | yes | +0.00% / +0.00% |
| gauge responsive x1.5 | nox_kg | 1.03908e+08 | 1.18461e+08 | +14.01% | +1.91% | yes | +0.00% / +0.00% |
| gauge responsive x1.5 | exposure_proxy_NOx | 2.24608e+13 | 3.06366e+13 | +36.40% | -0.57% | yes | +0.00% / +0.00% |
| gauge responsive x1.5 | exposure_proxy_nvPM | 1.23082e+11 | 1.40984e+11 | +14.55% | -32.02% | yes | +0.00% / +0.00% |

## ground

Proxy: taxi/idle and APU emissions at the airport (ADR 0012, NW-55)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| ground off | fuel_kg | 7.41747e+09 | 8.37511e+09 | +12.91% | +0.00% | yes | +0.00% / +0.00% |
| ground off | nox_kg | 1.02178e+08 | 1.14538e+08 | +12.10% | +0.00% | yes | +0.00% / +0.00% |
| ground off | exposure_proxy_NOx | 1.70509e+13 | 2.29655e+13 | +34.69% | -2.28% | yes | +0.00% / +0.00% |
| ground off | exposure_proxy_nvPM | 5.66961e+10 | 8.0101e+10 | +41.28% | -5.28% | yes | +0.00% / +0.00% |
| taxi source icao | fuel_kg | 7.41747e+09 | 8.37511e+09 | +12.91% | +0.00% | yes | +0.00% / +0.00% |
| taxi source icao | nox_kg | 1.02178e+08 | 1.14538e+08 | +12.10% | +0.00% | yes | +0.00% / +0.00% |
| taxi source icao | exposure_proxy_NOx | 2.18459e+13 | 2.9861e+13 | +36.69% | -0.28% | yes | +0.00% / +0.00% |
| taxi source icao | exposure_proxy_nvPM | 1.08305e+11 | 1.5887e+11 | +46.69% | +0.12% | yes | +0.00% / +0.00% |
| APU off | fuel_kg | 7.41747e+09 | 8.37511e+09 | +12.91% | +0.00% | yes | +0.00% / +0.00% |
| APU off | nox_kg | 1.02178e+08 | 1.14538e+08 | +12.10% | +0.00% | yes | +0.00% / +0.00% |
| APU off | exposure_proxy_NOx | 2.11435e+13 | 2.88565e+13 | +36.48% | -0.49% | yes | +0.00% / +0.00% |
| APU off | exposure_proxy_nvPM | 6.61249e+10 | 9.4624e+10 | +43.10% | -3.46% | yes | +0.00% / +0.00% |

## proxy_radius_R

Proxy: exposure proxy: radius R of the population weighting (ADR 0013)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| R = 10 km (proxy) | exposure_proxy_NOx | 4.82934e+12 | 6.59709e+12 | +36.60% | -0.36% | yes | +0.00% / +0.00% |
| R = 10 km (proxy) | exposure_proxy_nvPM | 2.4482e+10 | 3.55726e+10 | +45.30% | -1.26% | yes | +0.00% / +0.00% |
| R = 50 km (proxy) | exposure_proxy_NOx | 4.33849e+13 | 6.04988e+13 | +39.45% | +2.48% | yes | +0.00% / +0.00% |
| R = 50 km (proxy) | exposure_proxy_nvPM | 2.14467e+11 | 3.21675e+11 | +49.99% | +3.42% | yes | +0.00% / +0.00% |

## proxy_origin_share

Proxy: exposure proxy: origin/destination split of LTO mass (NW-58)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| origin_share = 0 (proxy) | exposure_proxy_NOx | 2.19184e+13 | 3.01932e+13 | +37.75% | +0.78% | yes | +0.00% / +0.00% |
| origin_share = 0 (proxy) | exposure_proxy_nvPM | 1.10746e+11 | 1.63443e+11 | +47.58% | +1.02% | yes | +0.00% / +0.00% |
| origin_share = 1 (proxy) | exposure_proxy_NOx | 2.18675e+13 | 2.97795e+13 | +36.18% | -0.79% | yes | +0.00% / +0.00% |
| origin_share = 1 (proxy) | exposure_proxy_nvPM | 1.06185e+11 | 1.54498e+11 | +45.50% | -1.06% | yes | +0.00% / +0.00% |

## p2p_adr0009_params

Proxy: ADR 0009 P2P construction parameters (demand floor, reserve alternate)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| demand floor 0 pax/day | fuel_kg | 7.41093e+09 | 8.37511e+09 | +13.01% | +0.10% | yes | +0.00% / +0.00% |
| demand floor 0 pax/day | nox_kg | 1.02048e+08 | 1.14538e+08 | +12.24% | +0.14% | yes | +0.00% / +0.00% |
| demand floor 0 pax/day | exposure_proxy_NOx | 2.17933e+13 | 2.99864e+13 | +37.59% | +0.63% | yes | +0.00% / +0.00% |
| demand floor 0 pax/day | exposure_proxy_nvPM | 1.07849e+11 | 1.5897e+11 | +47.40% | +0.84% | yes | +0.00% / +0.00% |
| demand floor 5 pax/day | fuel_kg | 7.45181e+09 | 8.37511e+09 | +12.39% | -0.52% | yes | +0.00% / +0.00% |
| demand floor 5 pax/day | nox_kg | 1.02764e+08 | 1.14538e+08 | +11.46% | -0.64% | yes | +0.00% / +0.00% |
| demand floor 5 pax/day | exposure_proxy_NOx | 2.23563e+13 | 2.99864e+13 | +34.13% | -2.84% | yes | +0.00% / +0.00% |
| demand floor 5 pax/day | exposure_proxy_nvPM | 1.11018e+11 | 1.5897e+11 | +43.19% | -3.37% | yes | +0.00% / +0.00% |
| alternate 100 nm | fuel_kg | 7.41747e+09 | 8.37511e+09 | +12.91% | +0.00% | yes | +0.00% / +0.00% |
| alternate 100 nm | nox_kg | 1.02178e+08 | 1.14538e+08 | +12.10% | +0.00% | yes | +0.00% / +0.00% |
| alternate 100 nm | exposure_proxy_NOx | 2.18929e+13 | 2.99864e+13 | +36.97% | +0.00% | yes | +0.00% / +0.00% |
| alternate 100 nm | exposure_proxy_nvPM | 1.08466e+11 | 1.5897e+11 | +46.56% | +0.00% | yes | +0.00% / +0.00% |

## p2p_rule

Proxy: P2P nonstop rule among the implemented rules

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| observed | fuel_kg | 7.59943e+09 | 8.37511e+09 | +10.21% | -2.70% | yes | +0.00% / +0.00% |
| observed | nox_kg | 1.04949e+08 | 1.14538e+08 | +9.14% | -2.96% | yes | +0.00% / +0.00% |
| observed | exposure_proxy_NOx | 2.34303e+13 | 2.99864e+13 | +27.98% | -8.99% | yes | +0.00% / +0.00% |
| observed | exposure_proxy_nvPM | 1.18374e+11 | 1.5897e+11 | +34.30% | -12.27% | yes | +0.00% / +0.00% |
| all | fuel_kg | 7.33812e+09 | 8.37511e+09 | +14.13% | +1.22% | yes | +0.00% / +0.00% |
| all | nox_kg | 1.01546e+08 | 1.14538e+08 | +12.79% | +0.70% | yes | +0.00% / +0.00% |
| all | exposure_proxy_NOx | 2.11433e+13 | 2.99864e+13 | +41.82% | +4.86% | yes | +0.00% / +0.00% |
| all | exposure_proxy_nvPM | 1.04052e+11 | 1.5897e+11 | +52.78% | +6.22% | yes | +0.00% / +0.00% |

## leg_fill_fallback

Proxy: aircraft mix of a leg the origin's band pool cannot price (NW-56)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| exclude network band | fuel_kg | 7.31241e+09 | 8.08862e+09 | +10.62% | -2.30% | yes | +0.66% / +2.06% |
| exclude network band | nox_kg | 1.00166e+08 | 1.09257e+08 | +9.08% | -3.02% | yes | +0.66% / +2.06% |
| exclude network band | exposure_proxy_NOx | 2.17623e+13 | 2.96333e+13 | +36.17% | -0.80% | yes | +0.66% / +2.06% |
| exclude network band | exposure_proxy_nvPM | 1.0801e+11 | 1.57625e+11 | +45.94% | -0.63% | yes | +0.66% / +2.06% |

## hub_set

Proxy: hub set (undecided, NW-34)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| top5-by-demand | fuel_kg | 7.38919e+09 | 9.24575e+09 | +25.13% | +12.21% | yes | +0.00% / +0.00% |
| top5-by-demand | nox_kg | 1.01388e+08 | 1.3181e+08 | +30.01% | +17.91% | yes | +0.00% / +0.00% |
| top5-by-demand | exposure_proxy_NOx | 2.20582e+13 | 4.11143e+13 | +86.39% | +49.42% | yes | +0.00% / +0.00% |
| top5-by-demand | exposure_proxy_nvPM | 1.09363e+11 | 2.01463e+11 | +84.22% | +37.65% | yes | +0.00% / +0.00% |
| top10-by-demand | fuel_kg | 7.40356e+09 | 8.95661e+09 | +20.98% | +8.07% | yes | +0.00% / +0.00% |
| top10-by-demand | nox_kg | 1.01304e+08 | 1.26996e+08 | +25.36% | +13.26% | yes | +0.00% / +0.00% |
| top10-by-demand | exposure_proxy_NOx | 2.18435e+13 | 3.38035e+13 | +54.75% | +17.79% | yes | +0.00% / +0.00% |
| top10-by-demand | exposure_proxy_nvPM | 1.08228e+11 | 1.72715e+11 | +59.58% | +13.02% | yes | +0.00% / +0.00% |
| top15-by-demand | fuel_kg | 7.39338e+09 | 8.4901e+09 | +14.83% | +1.92% | yes | +0.00% / +0.00% |
| top15-by-demand | nox_kg | 1.01181e+08 | 1.19274e+08 | +17.88% | +5.78% | yes | +0.00% / +0.00% |
| top15-by-demand | exposure_proxy_NOx | 2.20777e+13 | 3.31571e+13 | +50.18% | +13.22% | yes | +0.00% / +0.00% |
| top15-by-demand | exposure_proxy_nvPM | 1.09481e+11 | 1.69851e+11 | +55.14% | +8.58% | yes | +0.00% / +0.00% |
| top20-by-demand | fuel_kg | 7.39489e+09 | 8.29545e+09 | +12.18% | -0.73% | yes | +0.00% / +0.00% |
| top20-by-demand | nox_kg | 1.01062e+08 | 1.15869e+08 | +14.65% | +2.56% | yes | +0.00% / +0.00% |
| top20-by-demand | exposure_proxy_NOx | 2.19373e+13 | 2.91971e+13 | +33.09% | -3.87% | yes | +0.00% / +0.00% |
| top20-by-demand | exposure_proxy_nvPM | 1.08696e+11 | 1.485e+11 | +36.62% | -9.94% | yes | +0.00% / +0.00% |

## hub_assign

Proxy: hub assignment rule (nearest vs first; ADR pending, NW-34)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| first | fuel_kg | 8.1533e+09 | 1.76915e+10 | +116.99% | +104.08% | yes | +0.00% / +0.00% |
| first | nox_kg | 1.16783e+08 | 3.05764e+08 | +161.82% | +149.73% | yes | +0.00% / +0.00% |
| first | exposure_proxy_NOx | 2.13323e+13 | 2.32557e+13 | +9.02% | -27.95% | yes | +0.00% / +0.00% |
| first | exposure_proxy_nvPM | 1.04913e+11 | 1.03252e+11 | -1.58% | -48.15% | NO | +0.00% / +0.00% |

## demand_scale

Proxy: DB1B 10% sample x10 / demand coverage

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| demand x0.9 | fuel_kg | 6.67647e+09 | 7.5376e+09 | +12.90% | -0.01% | yes | +0.00% / +0.00% |
| demand x0.9 | nox_kg | 9.19764e+07 | 1.03085e+08 | +12.08% | -0.02% | yes | +0.00% / +0.00% |
| demand x0.9 | exposure_proxy_NOx | 1.97162e+13 | 2.69877e+13 | +36.88% | -0.09% | yes | +0.00% / +0.00% |
| demand x0.9 | exposure_proxy_nvPM | 9.76923e+10 | 1.43073e+11 | +46.45% | -0.11% | yes | +0.00% / +0.00% |
| demand x1.1 | fuel_kg | 8.15922e+09 | 9.21262e+09 | +12.91% | -0.00% | yes | +0.00% / +0.00% |
| demand x1.1 | nox_kg | 1.12395e+08 | 1.25992e+08 | +12.10% | +0.00% | yes | +0.00% / +0.00% |
| demand x1.1 | exposure_proxy_NOx | 2.40822e+13 | 3.2985e+13 | +36.97% | +0.00% | yes | +0.00% / +0.00% |
| demand x1.1 | exposure_proxy_nvPM | 1.19312e+11 | 1.74867e+11 | +46.56% | -0.00% | yes | +0.00% / +0.00% |

## Pending (not computed)

- metric **exposure** - pending NW-43
- metric **mortality** - pending NW-44
