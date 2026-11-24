# Market tables (NW-59, ADR 0014)

One row per **market** (directed OD pair with demand; 65,642 rows) for the national Q1 2019 run, with the fuel, flights,
NOx and interim-proxy attributed to it under hub-and-spoke (`hs_`) and constructed point-to-point (`p2p_`), and the
characterisation columns (stage length, demand per day, detour ratio, endpoint classes, both routings,
`routing_case`, `routing_identical`). Attribution is **average cost per passenger on each leg** (non-unique on shared legs; see
`MODEL.txt` in each directory). Proxy columns (`*_proxy_<species>_R<km>`) are the ADR 0013 interim proxy, kg x persons,
**not exposure and not health burden**.

| directory | run |
|---|---|
| `national-2019Q1-observed/` | `--gauge observed` |
| `national-2019Q1-responsive/` | `--gauge responsive` (ADR 0015 method) |

Both: national Q1 2019 demand, `--hubs national2019 --p2p-rule adr0009 --species all --ground on`, default floors.
Each directory: `market_table.csv.gz` (88 columns when regenerated in full; the committed copy keeps NOx and nvPM columns and
9 significant digits to stay near 11 MB each), `market_summary.json` (conservation checks, group summaries by
routing case / endpoint class / distance band / demand band / detour band) and `MODEL.txt`.
The average-vs-marginal check is in `marginal-check/{observed,responsive}/`.

## Regenerate (repo root, BTS cache in `data/bts-cache/`; population file in `data/bts-cache/population/`)

    source .tools/env.sh
    D=data/bts-cache; T="$D/t100_2019_01.csv $D/t100_2019_02.csv $D/t100_2019_03.csv"
    for g in observed responsive; do
      uv run --directory project -p 3.11 python src/cli.py pipeline --demand ../$D/demand_national_2019Q1.csv \
        --hubs national2019 --t100 $(for f in $T; do echo ../$f; done) --out /tmp/run-$g \
        --p2p-rule adr0009 --species all --ground on --gauge $g --perf-cache /tmp/perf-$g.json    # ~2 min
      uv run --directory project -p 3.11 python src/cli.py market-table --run /tmp/run-$g \
        --demand ../$D/demand_national_2019Q1.csv --t100 $(for f in $T; do echo ../$f; done) \
        --out ../data/market/national-2019Q1-$g --species-columns NOx,nvPM --digits 9              # ~20 s
    done

(`/tmp/run-$g` must exist first: `mkdir -p`.) Drop `--species-columns` and `--digits` for the full 88-column, 12-digit
table (27 MB gzipped each). `market-table` refuses (exit 2, nothing written) unless the demand and T-100 files match the
run's recorded sha256 and the routing replayed from its manifest reproduces the leg loads in `segments.csv`.
Add `--no-proxy` for fuel/NOx/species columns only; `--radii`, `--origin-share` and `--proxy-species` change the proxy.
`cli market-marginal` runs the leave-one-market-out check (about 70 s per market per structure pair).

## Average vs marginal (`marginal-check/`)

Sample: 33 markets, deterministic stratified (routing case x demand tercile, 3 per stratum; markets whose endpoint
appears in no other market are skipped, because dropping them would change the airport set). Marginal = the whole pipeline
rerun without the market (same options, same perf function), difference of network totals, per structure. Files:
`marginal_vs_average.csv` (every market x structure x metric), `marginal_summary.json` (per-metric agreement, winner
agreement with a 1e-6 relative tie rule). Reproduce with `cli market-marginal --run ... --proxy-species NOx --radii 25`
(about 12 minutes with `--workers 3`; each rerun is a full national pipeline run, about 70 s).

* `--gauge observed`: marginal equals average to rounding for hub-and-spoke (max relative difference 5e-9 over 33 markets).
  For point-to-point two markets differ at the 1e-4 level (DTW-INL, LAX-JFK). Probable cause (LAX-JFK checked by replaying the
  construction; DTW-INL consistent with its fuel per flight changing from 3366.0 to 3365.0 kg): the aircraft mix of a point-to-point leg depends on whether its own market is a nonstop. A nonstop market
  gets the ADR 0009 range-filtered mix (LAX-JFK drops type 819, departure share 0.0003, and renormalises; DTW-INL
  takes the range-filtered origin-band mix), while a leg that only carries other markets' connecting traffic keeps the
  unfiltered T-100 or origin-band fill mix. Removing the market changes the leg's mix, which average cost does not see.
  One market (DTW-INL) therefore flips winner at the tie threshold.
* `--gauge responsive`: median relative difference 3 to 13 %, maximum 40 to 57 %, depending on metric and structure;
  summed over the sample marginal / average is 0.87 to 1.01. The hub-routed side differs most for flights (marginal
  smaller by 13 % in total). The structure with fewer fuel / NOx / proxy is the same under both attributions for
  85 to 100 % of the sample, depending on metric (see `sign_agreement` in the summary). Average attribution should
  therefore be read with this error in a responsive-gauge run.
