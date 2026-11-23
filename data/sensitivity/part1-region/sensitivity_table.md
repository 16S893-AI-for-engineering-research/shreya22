# Sensitivity of the hub-and-spoke vs point-to-point difference: part1-region (BOS,DEN,DTW,MSP,ORD,SFO; 2019 Q1 baseline)

Difference = hub-and-spoke minus point-to-point; relative to point-to-point. 'Survives' = sign equals the baseline sign. Outputs of a modelled prototype, not findings.

## Baseline

Share of passengers on segments absent from the T-100 mix (their fuel is NOT computed): P2P +0.00%, hub-and-spoke +0.00%.
A level with a different missing share is not like-for-like.

| metric | P2P | hub-and-spoke | HS - P2P | relative | sign |
|---|---|---|---|---|---|
| fuel_kg | 1.40678e+08 | 1.52041e+08 | 1.13632e+07 | +8.08% | +1 |
| nox_kg | 2.01307e+06 | 2.23371e+06 | 220,639 | +10.96% | +1 |

## Does the sign survive?

| axis | metric | levels | survive | all survive | relative-difference range |
|---|---|---|---|---|---|
| openap_fuel_bias | fuel_kg | 9 | 9 | yes | +6.52% to +16.25% |
| openap_fuel_bias | nox_kg | 9 | 9 | yes | +9.21% to +18.01% |
| load_factor | fuel_kg | 4 | 3 | NO | -1.49% to +17.48% |
| load_factor | nox_kg | 4 | 4 | yes | +2.05% to +19.57% |
| unmapped_treatment | fuel_kg | 1 | 1 | yes | +6.04% to +6.04% |
| unmapped_treatment | nox_kg | 1 | 1 | yes | +9.15% to +9.15% |
| quarter | fuel_kg | 5 | 5 | yes | +8.08% to +14.42% |
| quarter | nox_kg | 5 | 5 | yes | +10.96% to +32.18% |
| hub_assign | fuel_kg | 1 | 1 | yes | +25.24% to +25.24% |
| hub_assign | nox_kg | 1 | 1 | yes | +37.43% to +37.43% |
| hub_set | fuel_kg | 21 | 21 | yes | +8.08% to +146.43% |
| hub_set | nox_kg | 21 | 21 | yes | +4.08% to +139.93% |
| p2p_rule | fuel_kg | 1 | 1 | yes | +8.08% to +8.08% |
| p2p_rule | nox_kg | 1 | 1 | yes | +10.96% to +10.96% |
| demand_scale | fuel_kg | 2 | 2 | yes | +8.08% to +8.08% |
| demand_scale | nox_kg | 2 | 2 | yes | +10.96% to +10.96% |

## openap_fuel_bias

Proxy: OpenAP per-flight fuel/NOx is biased low vs BTS T-2 (8-15%, NW-22 check)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| uniform +8.0% | fuel_kg | 1.51932e+08 | 1.64204e+08 | +8.08% | +0.00% | yes | +0.00% / +0.00% |
| uniform +8.0% | nox_kg | 2.17412e+06 | 2.41241e+06 | +10.96% | -0.00% | yes | +0.00% / +0.00% |
| uniform +11.5% | fuel_kg | 1.56856e+08 | 1.69526e+08 | +8.08% | +0.00% | yes | +0.00% / +0.00% |
| uniform +11.5% | nox_kg | 2.24457e+06 | 2.49059e+06 | +10.96% | +0.00% | yes | +0.00% / +0.00% |
| uniform +15.0% | fuel_kg | 1.61779e+08 | 1.74847e+08 | +8.08% | +0.00% | yes | +0.00% / +0.00% |
| uniform +15.0% | nox_kg | 2.31503e+06 | 2.56877e+06 | +10.96% | +0.00% | yes | +0.00% / +0.00% |
| per-departure +8.0% | fuel_kg | 1.50799e+08 | 1.69942e+08 | +12.69% | +4.62% | yes | +0.00% / +0.00% |
| per-departure +8.0% | nox_kg | 2.15656e+06 | 2.47871e+06 | +14.94% | +3.98% | yes | +0.00% / +0.00% |
| per-departure +15.0% | fuel_kg | 1.59655e+08 | 1.85606e+08 | +16.25% | +8.18% | yes | +0.00% / +0.00% |
| per-departure +15.0% | nox_kg | 2.28211e+06 | 2.69309e+06 | +18.01% | +7.05% | yes | +0.00% / +0.00% |
| T-2-measured types only +8.0% | fuel_kg | 1.46251e+08 | 1.59321e+08 | +8.94% | +0.86% | yes | +0.00% / +0.00% |
| T-2-measured types only +8.0% | nox_kg | 2.08617e+06 | 2.33512e+06 | +11.93% | +0.97% | yes | +0.00% / +0.00% |
| T-2-measured types only +15.0% | fuel_kg | 1.51127e+08 | 1.65691e+08 | +9.64% | +1.56% | yes | +0.00% / +0.00% |
| T-2-measured types only +15.0% | nox_kg | 2.15013e+06 | 2.42385e+06 | +12.73% | +1.77% | yes | +0.00% / +0.00% |
| unmeasured types only +8.0% | fuel_kg | 1.46359e+08 | 1.56924e+08 | +7.22% | -0.86% | yes | +0.00% / +0.00% |
| unmeasured types only +8.0% | nox_kg | 2.10102e+06 | 2.311e+06 | +9.99% | -0.97% | yes | +0.00% / +0.00% |
| unmeasured types only +15.0% | fuel_kg | 1.5133e+08 | 1.61197e+08 | +6.52% | -1.56% | yes | +0.00% / +0.00% |
| unmeasured types only +15.0% | nox_kg | 2.17798e+06 | 2.37863e+06 | +9.21% | -1.75% | yes | +0.00% / +0.00% |

## load_factor

Proxy: load factor from T-100 passengers/seats (flight count = load / (seats x LF))

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| load factor x0.9 | fuel_kg | 1.56309e+08 | 1.68934e+08 | +8.08% | +0.00% | yes | +0.00% / +0.00% |
| load factor x0.9 | nox_kg | 2.23675e+06 | 2.4819e+06 | +10.96% | +0.00% | yes | +0.00% / +0.00% |
| load factor x1.1 | fuel_kg | 1.2814e+08 | 1.38553e+08 | +8.13% | +0.05% | yes | +0.00% / +0.00% |
| load factor x1.1 | nox_kg | 1.83356e+06 | 2.03544e+06 | +11.01% | +0.05% | yes | +0.00% / +0.00% |
| load factor hub tilt +10.0% | fuel_kg | 1.40646e+08 | 1.38553e+08 | -1.49% | -9.57% | NO | +0.00% / +0.00% |
| load factor hub tilt +10.0% | nox_kg | 1.99456e+06 | 2.03544e+06 | +2.05% | -8.91% | yes | +0.00% / +0.00% |
| load factor hub tilt -10.0% | fuel_kg | 1.43803e+08 | 1.68934e+08 | +17.48% | +9.40% | yes | +0.00% / +0.00% |
| load factor hub tilt -10.0% | nox_kg | 2.07575e+06 | 2.4819e+06 | +19.57% | +8.61% | yes | +0.00% / +0.00% |

## unmapped_treatment

Proxy: aircraft with no OpenAP model (~12% of national departures, NW-37)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| exclude | fuel_kg | 1.37954e+08 | 1.46291e+08 | +6.04% | -2.03% | yes | +0.00% / +0.00% |
| exclude | nox_kg | 1.97444e+06 | 2.15515e+06 | +9.15% | -1.81% | yes | +0.00% / +0.00% |

## quarter

Proxy: season: DB1B quarter and T-100 months

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| Q1 | fuel_kg | 1.40678e+08 | 1.52041e+08 | +8.08% | +0.00% | yes | +0.00% / +0.00% |
| Q1 | nox_kg | 2.01307e+06 | 2.23371e+06 | +10.96% | +0.00% | yes | +0.00% / +0.00% |
| Q2 | fuel_kg | 1.79237e+08 | 1.95768e+08 | +9.22% | +1.15% | yes | +0.00% / +0.00% |
| Q2 | nox_kg | 2.49989e+06 | 3.00652e+06 | +20.27% | +9.31% | yes | +0.00% / +0.00% |
| Q3 | fuel_kg | 1.92972e+08 | 2.19909e+08 | +13.96% | +5.88% | yes | +0.00% / +0.00% |
| Q3 | nox_kg | 2.7124e+06 | 3.58525e+06 | +32.18% | +21.22% | yes | +0.00% / +0.00% |
| Q4 | fuel_kg | 1.758e+08 | 2.01156e+08 | +14.42% | +6.35% | yes | +0.00% / +0.00% |
| Q4 | nox_kg | 2.45214e+06 | 3.05616e+06 | +24.63% | +13.67% | yes | +0.00% / +0.00% |
| annual | fuel_kg | 6.88687e+08 | 7.68874e+08 | +11.64% | +3.57% | yes | +0.00% / +0.00% |
| annual | nox_kg | 9.67751e+06 | 1.18816e+07 | +22.78% | +11.82% | yes | +0.00% / +0.00% |

## hub_assign

Proxy: hub assignment rule (nearest vs first; ADR pending, NW-34)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| first | fuel_kg | 1.40678e+08 | 1.7619e+08 | +25.24% | +17.17% | yes | +0.00% / +0.00% |
| first | nox_kg | 2.01307e+06 | 2.76663e+06 | +37.43% | +26.47% | yes | +0.00% / +0.00% |

## hub_set

Proxy: hub set (undecided, NW-34)

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| BOS | fuel_kg | 1.40678e+08 | 2.90794e+08 | +106.71% | +98.63% | yes | +0.00% / +0.00% |
| BOS | nox_kg | 2.01307e+06 | 3.87997e+06 | +92.74% | +81.78% | yes | +0.00% / +0.00% |
| DEN | fuel_kg | 1.40678e+08 | 1.68481e+08 | +19.76% | +11.69% | yes | +0.00% / +0.00% |
| DEN | nox_kg | 2.01307e+06 | 2.42219e+06 | +20.32% | +9.36% | yes | +0.00% / +0.00% |
| DTW | fuel_kg | 1.40678e+08 | 1.84747e+08 | +31.33% | +23.25% | yes | +0.00% / +0.00% |
| DTW | nox_kg | 2.01307e+06 | 2.34155e+06 | +16.32% | +5.36% | yes | +0.00% / +0.00% |
| MSP | fuel_kg | 1.40678e+08 | 1.61389e+08 | +14.72% | +6.64% | yes | +0.00% / +0.00% |
| MSP | nox_kg | 2.01307e+06 | 2.12588e+06 | +5.60% | -5.36% | yes | +0.00% / +0.00% |
| ORD | fuel_kg | 1.40678e+08 | 1.7619e+08 | +25.24% | +17.17% | yes | +0.00% / +0.00% |
| ORD | nox_kg | 2.01307e+06 | 2.76663e+06 | +37.43% | +26.47% | yes | +0.00% / +0.00% |
| SFO | fuel_kg | 1.40678e+08 | 3.32279e+08 | +136.20% | +128.12% | yes | +0.00% / +0.00% |
| SFO | nox_kg | 2.01307e+06 | 4.83004e+06 | +139.93% | +128.97% | yes | +0.00% / +0.00% |
| BOS+DEN | fuel_kg | 1.40678e+08 | 2.05281e+08 | +45.92% | +37.85% | yes | +0.00% / +0.00% |
| BOS+DEN | nox_kg | 2.01307e+06 | 2.96879e+06 | +47.48% | +36.52% | yes | +0.00% / +0.00% |
| BOS+DTW | fuel_kg | 1.40678e+08 | 1.84747e+08 | +31.33% | +23.25% | yes | +0.00% / +0.00% |
| BOS+DTW | nox_kg | 2.01307e+06 | 2.34155e+06 | +16.32% | +5.36% | yes | +0.00% / +0.00% |
| BOS+MSP | fuel_kg | 1.40678e+08 | 1.61389e+08 | +14.72% | +6.64% | yes | +0.00% / +0.00% |
| BOS+MSP | nox_kg | 2.01307e+06 | 2.12588e+06 | +5.60% | -5.36% | yes | +0.00% / +0.00% |
| BOS+ORD | fuel_kg | 1.40678e+08 | 1.7619e+08 | +25.24% | +17.17% | yes | +0.00% / +0.00% |
| BOS+ORD | nox_kg | 2.01307e+06 | 2.76663e+06 | +37.43% | +26.47% | yes | +0.00% / +0.00% |
| BOS+SFO | fuel_kg | 1.40678e+08 | 3.4667e+08 | +146.43% | +138.35% | yes | +0.00% / +0.00% |
| BOS+SFO | nox_kg | 2.01307e+06 | 4.79924e+06 | +138.40% | +127.44% | yes | +0.00% / +0.00% |
| DEN+DTW | fuel_kg | 1.40678e+08 | 1.71008e+08 | +21.56% | +13.48% | yes | +0.00% / +0.00% |
| DEN+DTW | nox_kg | 2.01307e+06 | 2.48749e+06 | +23.57% | +12.61% | yes | +0.00% / +0.00% |
| DEN+MSP | fuel_kg | 1.40678e+08 | 1.56783e+08 | +11.45% | +3.37% | yes | +0.00% / +0.00% |
| DEN+MSP | nox_kg | 2.01307e+06 | 2.38863e+06 | +18.66% | +7.70% | yes | +0.00% / +0.00% |
| DEN+ORD | fuel_kg | 1.40678e+08 | 1.52041e+08 | +8.08% | +0.00% | yes | +0.00% / +0.00% |
| DEN+ORD | nox_kg | 2.01307e+06 | 2.23371e+06 | +10.96% | +0.00% | yes | +0.00% / +0.00% |
| DEN+SFO | fuel_kg | 1.40678e+08 | 1.68481e+08 | +19.76% | +11.69% | yes | +0.00% / +0.00% |
| DEN+SFO | nox_kg | 2.01307e+06 | 2.42219e+06 | +20.32% | +9.36% | yes | +0.00% / +0.00% |
| DTW+MSP | fuel_kg | 1.40678e+08 | 1.75074e+08 | +24.45% | +16.37% | yes | +0.00% / +0.00% |
| DTW+MSP | nox_kg | 2.01307e+06 | 2.32742e+06 | +15.62% | +4.66% | yes | +0.00% / +0.00% |
| DTW+ORD | fuel_kg | 1.40678e+08 | 1.86719e+08 | +32.73% | +24.65% | yes | +0.00% / +0.00% |
| DTW+ORD | nox_kg | 2.01307e+06 | 2.90985e+06 | +44.55% | +33.59% | yes | +0.00% / +0.00% |
| DTW+SFO | fuel_kg | 1.40678e+08 | 2.25625e+08 | +60.38% | +52.31% | yes | +0.00% / +0.00% |
| DTW+SFO | nox_kg | 2.01307e+06 | 3.01525e+06 | +49.78% | +38.82% | yes | +0.00% / +0.00% |
| MSP+ORD | fuel_kg | 1.40678e+08 | 1.60322e+08 | +13.96% | +5.89% | yes | +0.00% / +0.00% |
| MSP+ORD | nox_kg | 2.01307e+06 | 2.09526e+06 | +4.08% | -6.88% | yes | +0.00% / +0.00% |
| MSP+SFO | fuel_kg | 1.40678e+08 | 1.61389e+08 | +14.72% | +6.64% | yes | +0.00% / +0.00% |
| MSP+SFO | nox_kg | 2.01307e+06 | 2.12588e+06 | +5.60% | -5.36% | yes | +0.00% / +0.00% |
| ORD+SFO | fuel_kg | 1.40678e+08 | 1.7619e+08 | +25.24% | +17.17% | yes | +0.00% / +0.00% |
| ORD+SFO | nox_kg | 2.01307e+06 | 2.76663e+06 | +37.43% | +26.47% | yes | +0.00% / +0.00% |

## p2p_rule

Proxy: P2P nonstop rule among the implemented rules

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| all | fuel_kg | 1.40678e+08 | 1.52041e+08 | +8.08% | +0.00% | yes | +0.00% / +0.00% |
| all | nox_kg | 2.01307e+06 | 2.23371e+06 | +10.96% | +0.00% | yes | +0.00% / +0.00% |

## demand_scale

Proxy: DB1B 10% sample x10 / demand coverage

| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |
|---|---|---|---|---|---|---|---|
| demand x0.9 | fuel_kg | 1.2661e+08 | 1.36837e+08 | +8.08% | +0.00% | yes | +0.00% / +0.00% |
| demand x0.9 | nox_kg | 1.81176e+06 | 2.01034e+06 | +10.96% | -0.00% | yes | +0.00% / +0.00% |
| demand x1.1 | fuel_kg | 1.54746e+08 | 1.67245e+08 | +8.08% | -0.00% | yes | +0.00% / +0.00% |
| demand x1.1 | nox_kg | 2.21438e+06 | 2.45708e+06 | +10.96% | -0.00% | yes | +0.00% / +0.00% |

## Pending (not computed)

- axis **p2p_feasibility**: P2P range-feasibility rule (ADR 0007) - pending NW-32 / NW-33
- metric **exposure** - pending NW-43
- metric **mortality** - pending NW-44
