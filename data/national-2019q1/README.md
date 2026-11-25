# National 2019 Q1 run of both network structures (NW-38)

**Prototype outputs, not findings.** This is the first full-scale run of hub-and-spoke (HS) against constructed
point-to-point (P2P) on fixed national demand (ADR 0001, `CONTEXT.md`). The air-quality axis here is the **interim
exposure proxy** (ADR 0013: near-ground emissions x WorldPop population within R km of the airport). It is a proxy:
it is **not exposure and not health burden**, and population-weighted exposure from the adjoint (ADR 0003) has not been
computed. Nothing here has been checked against an independent result. Fuel is flight fuel unless stated.

| directory | run |
|---|---|
| `gauge-observed/` | `--gauge observed` (each leg keeps its T-100 / origin-band aircraft mix, seats and load factor) |
| `gauge-responsive/` | `--gauge responsive` (ADR 0015 method, NW-60; the ADR's stated intent) |
| `fuel-gap/` | `fuel_gap.py` decomposition for the national demand (section below) |

Both runs: DB1B 2019 Q1 national demand (65,642 directed OD pairs, 133,494,020 passengers = 10 x the 10 % sample), T-100
2019 months 1-3, `--hubs national2019` (26 hubs, ADR 0010), `--p2p-rule adr0009` (ADRs 0007/0009; defaults: floor 1
passenger/day each way, Q1 = 90 days), `--leg-mix fill` (NW-56), LF guard defaults (`--lf-floor 0.5`,
`--min-seats-per-departure 10`, NW-57), `--species all` (NOx, HC, CO, nvPM, SO2, SO4), `--ground on` (taxi/idle + APU,
ADR 0012), `--unmapped-treatment size_class`. The two runs differ only in `--gauge`. The pipeline's default for `--gauge`
is still `observed` pending review; both are committed so neither is presented as the answer.

## Files (each `gauge-*` directory)

* `segments.csv.gz`: per directed leg and structure: passengers, flights, fuel, NOx and per-species LTO / CCD / ground mass
  (gzip; decompresses to the file whose sha256 is in `manifest.json`).
* `pipeline_totals.{json,csv}`, `coverage.json` (coverage of fill, LF guard, gauge diagnostics), `airport_ground.csv`,
  `fleet_mapping.csv`, `manifest.json` (input and output sha256), `MODEL.txt` (the pipeline's own description).
* `exposure-proxy/`: `cli exposure-proxy` output (R = 10, 25, 50 km; 25 km is the headline), with its own `MODEL.txt`.
* `SHA256SUMS.json`: sha256 of every committed file, the uncompressed `segments.csv` hash, and the input hashes.
* **Not committed:** `segment_species.csv` (39 MB, long format). It is the per-species columns of `segments.csv` in long
  form; `scripts/assemble_national_q1.py` checked all 1,010,961 rows for equality with `segments.csv` in both runs and
  `SHA256SUMS.json` keeps its hash. Re-running the pipeline regenerates it.
* Not committed: `data/bts-cache/` inputs (git-ignored; hashes in `manifest.json`), the per-run OpenAP cache.

## Headline numbers (HS / P2P; model outputs, Q1 2019)

| | gauge observed | gauge responsive |
|---|---|---|
| P2P nonstop OD pairs / passengers | 27,191 pairs, 129.4 M of 133.5 M passengers | same |
| flights, P2P / HS (M) | 1.404 / 2.021 | 1.604 / 1.742 |
| **HS / P2P flights** | 1.440 | 1.087 |
| flight fuel, P2P / HS (Mt) | 7.417 / 8.375 | 7.593 / 8.185 |
| **HS / P2P flight fuel** | **1.129** | **1.078** |
| HS / P2P fuel including ground (taxi, idle, APU) | 1.145 | 1.087 |
| HS / P2P flight NOx | 1.121 | 1.124 |
| HS / P2P LTO NOx (below 3,000 ft) | 1.265 | 1.286 |
| HS / P2P flight nvPM | 1.128 | 1.017 |
| **HS / P2P NOx proxy, R = 25 km** (proxy, not exposure) | **1.370** | **1.348** |
| HS / P2P NOx proxy, R = 10 / 50 km | 1.366 / 1.394 | 1.341 / 1.371 |
| HS / P2P nvPM proxy, R = 25 km | 1.466 | 1.194 |
| HS / P2P near-ground NOx mass alone (no population) | 1.293 | 1.273 |
| P2P / HS NOx proxy, R = 25 km, kg x persons | 2.19e13 / 3.00e13 | 2.21e13 / 2.98e13 |

HS carries 173.4 M passenger-legs against 137.6 M for P2P (ratio 1.260): 38,451 OD pairs stay connecting in P2P (ADR 0009:
32,193 below the floor, 6,208 with no origin mix, 50 with no range-feasible type), carrying 4.09 M passengers.
Population weighting adds 3 to 9 % to the near-ground ratio (`proxy_population_weighting_factor` in the proxy output).
All six species are in `exposure-proxy/exposure_proxy_hs_over_p2p.csv`; the NOx and nvPM rows above are examples, not a
choice of "the" pollutant. With the responsive gauge, passenger-weighted seats per departure rise 135.3 to 153.2 on HS legs
and fall 146.3 to 136.2 on P2P legs (`coverage.json`, `gauge`); 9,816 P2P and 2,627 HS legs were limited by the observed
types in their band (the rule cannot reach the seat count it wants).

Reading the table: the fuel ratio, flight ratio and nvPM ratio move materially with the gauge option; the NOx ratio and
the NOx proxy ratio hardly move. The cause of that difference was not decomposed here.

## Fill, guard and caveats stated with the results

* Leg pricing (NW-56): 86.8 % of HS passenger-legs use the leg's own T-100 mix, 11.6 % the origin's mix in the same
  stage-length band, 1.6 % the network band mix; none unpriced. P2P: 87.7 / 11.6 / 0.6 %. The fill is a modelling choice
  (not an ADR).
* LF guard (NW-57): 373 HS and 722 P2P legs (1.1 % and 0.9 % of passenger-legs) have a floored load factor or seat
  count in the observed run (516 and 1,076 in the responsive run). Maximum flights per passenger is exactly the 0.2 bound.
  The 0.5 / 10 floors are proposals, flagged, and not yet part of an ADR.
* 769 T-100 segments (1,534 departures, 0.08 %) have no usable load factor and are dropped from the aircraft mix.
* Airport `SSB` has no fleet data (10 passengers).
* Taxi, idle and APU are an own-engine and own-table calculation (ADR 0012), not measured. They are reported separately
  from LTO and CCD and are inside the proxy's near-ground mass, not inside "flight fuel".
* Proxy: `origin_share` = 0.5 (half of each leg's LTO mass at each end; taxi-out and APU make the departure side
  larger, so this understates the origin). A person within R of several airports counts once per airport. Cruise
  has zero weight. WorldPop is US only, so a Canadian, Mexican or Pacific airport has zero population.
* `check_national_run.py` passes every routing, conservation and coverage check on the observed run and reports one
  FAIL: `forced_connections in manifest == ODs without an observed nonstop segment` (58,467 vs 38,451). That check was
  written for `--p2p-rule observed` and does not apply to `adr0009`, where the 38,451 connecting pairs are the
  rule's own output (manifest `p2p_construction`). The check was not changed here. It was not run on the responsive run
  (same routing, so same result).

## Fuel-gap decomposition (`fuel-gap/`, `project/src/fuel_gap.py`)

`fuel_gap.py` compares **modelled flight fuel for P2P nonstop service of the national demand** with a T-100 reference
(T-100 aircraft-nm x departure-weighted T2 kg/nm). It is a check on the fuel model, not a hub-versus-P2P statement
("NOTHING HERE IS ABOUT HUB vs P2P"). It routes every demand pair nonstop (the `all` rule), uses the observed mix only, and has
no leg fill, LF guard, size-class fallback or ground phase, so it is not the same configuration as the two runs above.

| | value |
|---|---|
| modelled fuel / reference | 5,582 kt / 8,260 kt = **0.676** |
| f1 passenger coverage (DB1B x10 demand / T-100 passengers, 133.5 M / 185.4 M) | 0.720 |
| f2 flights per passenger, model / T-100 | 0.910 |
| f3 nm per flight, model haversine / T-100 statute-derived | 1.325 |
| f4 kg per nm, OpenAP / T2 (T2 = 6.511 kg/nm) | 0.778 |
| product f1 x f2 x f3 x f4 | 0.676 (identity holds to floating point) |
| control (T-100 passengers as demand): flights / T-100 departures | 0.9993 |
| control: aircraft-nm / T-100 | 0.9982 |

Summary: no one factor accounts for the gap. Demand covers 72 % of T-100 passengers (f1). Model nm per flight is 32 % above
T-100's (f3): in this configuration every demand pair flies nonstop, and the demand's passenger-weighted mean great-circle
OD distance is 987 nm against 640 nm per T-100 departure (both computed from the committed inputs; T-100 distance is
statute miles converted to nm), so f3 reflects all-nonstop long OD pairs that real networks connect, not a modelling
error. f2 = 0.91 includes the 14.3 % of demand on OD pairs with no priced T-100 segment (no flights here; the pipeline runs
price them with the NW-56 fill). f4 = 0.78: OpenAP kg per nm is 22 % below T2's reported fuel per nm, but here the 8.4 %
of model departures whose aircraft code has no OpenAP model get **zero** fuel (`fuel_gap` does not use the pipeline's
size-class fallback), and the model has no taxi, APU or reserve fuel, so f4 mixes a real model-versus-T2 difference
with a known omission. The control run reproduces T-100 flights (0.9993) and aircraft-nm (0.9982), so the flight model and
distance function do not themselves create the gap. At the 6-airport scale (NW-26) the decomposition read
f1 0.613, f2 0.973, f3 1.132, f4 0.963. The national f4 is further from 1 and f3 is larger. Neither the 987 / 640 nm
comparison nor the zero-fuel unmapped share was run as a counterfactual here, so how much of f3 and f4 each explains is not
quantified.
Changes made to `fuel_gap.py` for this run: drop ORIGIN == DEST T-100 rows (373 rows, distance 0), drop zero-passenger
segments from the model mix as the pipeline does, report the unpriced-demand share, and quote the run's own factors in
the conclusion text instead of the 6-airport constants (tests in `project/tests/test_fuel_gap.py`).

## Reproduce

From the repo root, with `data/bts-cache/` populated (`demand_national_2019Q1.csv`, `t100_2019_01..03.csv`,
`t2_2019_q1.csv`, WorldPop in `population/`). About 6 minutes per run with `--workers 2`.

    source .tools/env.sh
    D=../data/bts-cache; T="$D/t100_2019_01.csv $D/t100_2019_02.csv $D/t100_2019_03.csv"
    for g in observed responsive; do
      mkdir -p /tmp/run-$g
      uv run --directory project -p 3.11 python src/cli.py pipeline --demand $D/demand_national_2019Q1.csv \
        --hubs national2019 --t100 $T --out /tmp/run-$g --p2p-rule adr0009 --species all --ground on \
        --leg-mix fill --gauge $g --workers 2 --perf-cache /tmp/perf-$g.json
      uv run --directory project -p 3.11 python src/cli.py exposure-proxy --run /tmp/run-$g --out /tmp/proxy-$g --species all
      uv run --directory project -p 3.11 python scripts/assemble_national_q1.py --run /tmp/run-$g --proxy /tmp/proxy-$g \
        --out ../data/national-2019q1/gauge-$g
    done
    # fuel gap (about 4 minutes): airports = every code in the demand file
    uv run --directory project -p 3.11 python src/fuel_gap.py --t100 $T --t2 $D/t2_2019_q1.csv \
      --demand $D/demand_national_2019Q1.csv --airports "$(python3 -c "import csv;s=set();[s.update((r['origin'],r['destination'])) for r in csv.DictReader(open('data/bts-cache/demand_national_2019Q1.csv'))];print(','.join(sorted(s)))")" --out /tmp/gap

(Run the `uv` commands from `project/`; paths above are relative to it, so `src/cli.py` is `project/src/cli.py`.)
Check: `shasum -a 256` of the decompressed `segments.csv.gz` equals the `segments.csv` hash in `manifest.json`; the
demand and T-100 hashes in `manifest.json` identify the inputs. The market tables for these same two runs are in
`data/market/` (NW-59).

Code state: branch `agent/nw-38` on main 6c49d3d. The pipeline and CLI were not changed; only `fuel_gap.py`, its tests, and
`project/scripts/assemble_national_q1.py` (with tests) are new in this branch.
