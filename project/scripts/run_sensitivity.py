#!/usr/bin/env python3
"""
project/scripts/run_sensitivity.py  (NW-46)

Run the sensitivity harness (src/sensitivity.py) on real data with real OpenAP
and write sensitivity_table.{json,csv,md} + MODEL.txt.

  --scope part1     BOS,DEN,DTW,MSP,ORD,SFO; hubs ORD,DEN; quarters 1-4
  --scope national  every US domestic airport; PLACEHOLDER hubs (NW-34 undecided);
                    quarter axis only if --quarters is given (default: Q1 only)

Usage (repo root):
  PYTHONPATH=project/src uv run --directory project -p 3.11 python scripts/run_sensitivity.py \
      --scope part1 --cache "$PWD/data/bts-cache" --out "$PWD/data/sensitivity/part1-region" --workers 4

Nothing here decides a modelling question: the baseline is the pipeline's
current defaults (observed P2P rule, nearest hub, size_class).  Exposure and
mortality (NW-43/44) and the P2P feasibility rule (NW-32/33) are declared as
pending and appear as such in the table.
"""
from __future__ import annotations

import argparse
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

import db1b  # noqa: E402
import sensitivity as S  # noqa: E402
from annual import QUARTER_MONTHS  # noqa: E402

PART1_REGION = ("BOS", "DEN", "DTW", "MSP", "ORD", "SFO")
PART1_HUBS = ("ORD", "DEN")
NATIONAL_PLACEHOLDER_HUBS = ("ATL", "ORD", "DFW", "DEN", "CLT", "LAX", "PHX", "IAH", "SEA", "EWR")


def _t100(cache: pathlib.Path, q: int):
    return tuple(str(cache / f"t100_2019_{m:02d}.csv") for m in QUARTER_MONTHS[q])


def _demand(cache: pathlib.Path, work: pathlib.Path, q: int, region):
    out = work / "demand" / (f"demand_{'region' if region else 'national'}_2019Q{q}.csv")
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        od = db1b.read_market(cache / f"DB1BMarket_2019_{q}.zip", set(region) if region else None)
        db1b.write_demand_csv(od, out)
    return str(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scope", choices=("part1", "national"), required=True)
    ap.add_argument("--cache", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--work", default=None, help="scratch dir (default: <out>/../.work-<scope>)")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--perf-cache", default=None)
    ap.add_argument("--quarters", default=None, help="comma list; default 1,2,3,4 (part1) / 1 (national)")
    ap.add_argument("--hubs", default=None, help="override baseline hubs")
    ap.add_argument("--profile", choices=("v1", "v2"), default="v1",
                    help="v1 = the original prototype (placeholder hubs, observed P2P rule); v2 (NW-46 continued, "
                         "national only) = national2019 hubs, adr0009, leg fill, LF guard, ground on, proxy metrics "
                         "and the gauge / ground / proxy / ADR 0009 / leg-fill axes. Needs --gauge-baseline.")
    ap.add_argument("--gauge-baseline", choices=("observed", "responsive"), default=None,
                    help="v2: the gauge mode of the baseline (run the script once per mode).")
    ap.add_argument("--proxy", action="store_true",
                    help="NW-58: add the exposure PROXY metrics (ADR 0013) and the R / origin-share axes; "
                         "runs the pipeline with species")
    args = ap.parse_args(argv)
    if args.profile == "v2":
        if args.scope != "national" or args.gauge_baseline is None:
            ap.error("--profile v2 needs --scope national and --gauge-baseline observed|responsive")
        return _main_v2(args)

    cache = pathlib.Path(args.cache)
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    work = pathlib.Path(args.work) if args.work else out.parent / f".work-{args.scope}"
    work.mkdir(parents=True, exist_ok=True)
    quarters = [int(x) for x in (args.quarters or ("1,2,3,4" if args.scope == "part1" else "1")).split(",")]

    region = PART1_REGION if args.scope == "part1" else None
    hubs = tuple(h.strip().upper() for h in args.hubs.split(",")) if args.hubs else \
        (PART1_HUBS if args.scope == "part1" else NATIONAL_PLACEHOLDER_HUBS)

    t0 = time.time()
    qin = {q: (_demand(cache, work, q, region), _t100(cache, q)) for q in quarters}
    q1 = 1 if 1 in qin else quarters[0]
    base = S.RunConfig(demand_path=qin[q1][0], t100_paths=qin[q1][1], hubs=hubs)
    print(f"demand ready ({time.time() - t0:.0f}s); baseline = Q{q1}, hubs {','.join(hubs)}", file=sys.stderr)

    # hub sets
    if args.scope == "part1":
        sets = {"+".join(h): h for h in S.enumerate_hub_sets(PART1_REGION, (1, 2))}
    else:
        ranked = S.top_airports_by_demand(base.demand_path, 20)
        sets = {f"top{n}-by-demand": ranked[:n] for n in (3, 5, 10, 15, 20)}
        sets["placeholder-10 (baseline)"] = NATIONAL_PLACEHOLDER_HUBS
    # a set equal to the baseline is deduplicated by the harness (same RunConfig)

    axes = [
        S.fuel_bias_axis(base),
        S.load_factor_axis(base, work / "lf"),
        S.lf_guard_axis(base),
        S.unmapped_axis(base),
        S.hub_assign_axis(base),
        S.hub_set_axis(base, sets),
        S.p2p_rule_axis(base),
        S.demand_scale_axis(base),
        S.pending_axis("p2p_feasibility", "P2P range-feasibility rule (ADR 0007)", "NW-32 / NW-33"),
    ]
    if len(quarters) > 1:
        axes.insert(3, S.quarter_axis(base, qin))
    metrics = [S.FUEL, S.NOX, S.EXPOSURE, S.MORTALITY]
    if args.proxy:
        import exposure_proxy as xp
        species = tuple(xp.PROXY_SPECIES)
        metrics += xp.sensitivity_metrics(
            cache / "population" / "usa_ppp_2019_1km_Aggregated_UNadj.tif",
            cache_path=cache / "population" / "airport_population_proxy.json", species=species)
        axes += [xp.proxy_radius_axis(base, species=species), xp.proxy_origin_share_axis(base, species=species)]

    from perf_cache import CachedPerf
    # the proxy reads the LTO columns of segments.csv, so the perf function must report species (NW-51)
    perf = CachedPerf(workers=args.workers, path=args.perf_cache, treatment="size_class",
                      species=tuple(xp.PROXY_SPECIES) if args.proxy else None)

    scope = ("part1-region (BOS,DEN,DTW,MSP,ORD,SFO; 2019 Q1 baseline)" if args.scope == "part1"
             else "national (all US domestic airports; 2019 Q1; PLACEHOLDER hubs, NW-34 undecided)")
    table = S.run_sensitivity(base, axes, metrics, perf, work / "runs", scope=scope,
                              log=lambda m: print(f"  {time.time() - t0:6.0f}s {m}", file=sys.stderr))
    if args.perf_cache:
        perf.save()
    S.write_outputs(table, out)
    print(f"done in {time.time() - t0:.0f}s; wrote {out}", file=sys.stderr)
    return 0


# ═══════════════════════════════════════════════════════════════════════════
# NW-46 continued: national Q1 v2
# ═══════════════════════════════════════════════════════════════════════════
V2_GAUGE_ROLE = {
    "observed": "HEADLINE table (ADR 0015 update: the main question uses the observed fleet; pipeline default observed).",
    "responsive": "SENSITIVITY ONLY (ADR 0015 update: the demand-responsive gauge is a labelled sensitivity case, not the headline).",
}

V2_MODEL_EXTRA = """\
NATIONAL Q1 v2 (NW-46 continued; this file is appended to the harness description above)
  Baseline: all US domestic airports, 2019 Q1 demand (DB1B 10% sample, x1), 2019 Q1 T-100;
  --hubs national2019 (ADR 0010, nearest hub, one hub per itinerary, min-detour); P2P rule adr0009
  (ADR 0009: demand floor 1 pax/day, alternate 200 nm, Q1 = 90 days); leg fill on (NW-56); load-factor
  guard on (NW-57: floor 0.5, 10 seats); ground phase ON (ADR 0012: BTS taxi times, APU mean vintage);
  species = every registered species.  Gauge mode of this directory's baseline: {gauge}
  {gauge_role}
  The ADR 0007/0009 range-feasibility rule is NOT pending any more: it is the baseline, so the
  'p2p_feasibility' pending axis of v1 is gone; its parameters are the axis p2p_adr0009_params.
  The p2p_rule axis compares adr0009 against 'observed' (today's T-100 nonstops) and 'all'.

METRICS
  fuel_kg, nox_kg: flight phases (LTO + climb/cruise/descent) of the structure.  Ground fuel/NOx are NOT
  inside these (ADR 0012 reports them separately), so the ground axis cannot change them.
  exposure_proxy_NOx, exposure_proxy_nvPM: the INTERIM PROXY of ADR 0013 (near-ground mass x population
  within R of the airport, R = 25 km, origin_share 0.5, LTO + ground phases, no cruise).  Unit proxy
  kg-persons.  It is a proxy: not exposure and not health burden.  Exposure and mortality from the
  GEOS-Chem adjoint (NW-43/44) are deferred and appear as pending; the acceptance criteria of NW-46
  that need them are NOT met by this table.

AXES ADDED IN v2 (levels in the table)
  gauge              ADR 0015 aircraft-size response: observed / responsive, and responsive with both
                     elasticities x0.5 and x1.5 (gauge_scale).
  ground             ground off; ICAO default taxi times instead of BTS airport means; APU off.
  proxy_radius_R     R = 10 and 50 km (baseline 25).
  proxy_origin_share origin_share 0 and 1 (baseline 0.5): where a segment's LTO and ground mass sits.
  p2p_adr0009_params demand floor 0 and 5 pax/day (baseline 1); alternate 100 nm (baseline 200).
                     The same P2PParams also feed the leg fill and the responsive gauge rule.
  leg_fill_fallback  network-band pool vs excluded (legs the origin's band cannot price stay unpriced;
                     both totals become lower bounds, shares in the missing-passenger columns).
  lf_guard           unguarded, floor 0.3 / 0.7, min seats 5 / 20 (baseline 0.5 / 10).
  hub_set            the national 2019 hub list (baseline) vs top-N airports by demand (ADR 0010 says size
                     alone does not make a hub; these are stress cases, not alternative scenarios).
  hub_assign         'first' (all non-hubs to the first listed hub) is a stress case, ADR 0010 uses nearest.
  Other axes as in v1 (OpenAP bias, T-100 load factor, unmapped aircraft, demand scale).
  No quarter axis (Q1 only).

READING THE TABLE
  One axis at a time.  'survives' = the sign of (HS - P2P) equals the baseline sign.  A survived sign is
  robustness of this MODEL to this perturbation on this metric; it is not a finding about air quality.
  Compare levels with their missing-passenger shares in view.
"""


def _main_v2(args) -> int:
    from dataclasses import replace
    import exposure_proxy as xp
    import flight_emissions
    from ground_emissions import GroundParams
    from national_hubs import expand_hubs_arg
    from p2p_rule import P2PParams
    from perf_cache import CachedPerf

    cache = pathlib.Path(args.cache)
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    work = pathlib.Path(args.work) if args.work else out.parent / f".work-national-v2-{args.gauge_baseline}"
    work.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    demand = _demand(cache, work, 1, None)
    hubs = tuple(expand_hubs_arg(args.hubs or "national2019"))
    species = tuple(flight_emissions.SPECIES)
    proxy_species = ("NOx", "nvPM")
    base = S.RunConfig(demand_path=demand, t100_paths=_t100(cache, 1), hubs=hubs, p2p_rule="adr0009",
                       ground_params=GroundParams())
    base = S.with_extra(base, species=species, gauge=args.gauge_baseline, leg_mix="fill",
                        p2p_params=P2PParams())
    print(f"demand ready ({time.time() - t0:.0f}s); gauge baseline {args.gauge_baseline}; "
          f"{len(hubs)} hubs: {','.join(hubs)}", file=sys.stderr)

    ranked = S.top_airports_by_demand(base.demand_path, 20)
    sets = {f"top{n}-by-demand": ranked[:n] for n in (5, 10, 15, 20)}
    pop_src = cache / "population" / "usa_ppp_2019_1km_Aggregated_UNadj.tif"
    pop_cache = work / "airport_population_proxy.json"          # a private copy: never write the shared cache
    shared = cache / "population" / f"airport_population_proxy_{xp._sha256_file(pop_src)[:12]}.json"
    if shared.exists() and not pop_cache.exists():
        pop_cache.write_bytes(shared.read_bytes())
    metrics = [S.FUEL, S.NOX, S.EXPOSURE, S.MORTALITY] + xp.sensitivity_metrics(
        pop_src, cache_path=pop_cache, species=proxy_species)

    axes = [
        S.fuel_bias_axis(base),
        S.load_factor_axis(base, work / "lf"),
        S.lf_guard_axis(base),
        S.unmapped_axis(base),
        S.gauge_axis(base),
        S.ground_axis(base),
        xp.proxy_radius_axis(base, species=proxy_species),
        xp.proxy_origin_share_axis(base, species=proxy_species),
        S.p2p_params_axis(base),
        S.p2p_rule_axis(base, rules=("observed", "all")),
        S.leg_fallback_axis(base),
        S.hub_set_axis(base, sets),
        S.hub_assign_axis(base),
        S.demand_scale_axis(base),
    ]
    perf = CachedPerf(workers=args.workers, path=args.perf_cache, treatment="size_class", species=species)
    scope = (f"national v2 (all US domestic airports; 2019 Q1; national2019 hubs; adr0009; leg fill; LF guard; "
             f"ground on; baseline gauge {args.gauge_baseline})")
    table = S.run_sensitivity(base, axes, metrics, perf, work / "runs", scope=scope,
                              log=lambda m: print(f"  {time.time() - t0:6.0f}s {m}", file=sys.stderr))
    if args.perf_cache:
        perf.save()
    S.write_outputs(table, out, model_extra=V2_MODEL_EXTRA.format(
        gauge=args.gauge_baseline,
        gauge_role=V2_GAUGE_ROLE[args.gauge_baseline]))
    print(f"done in {time.time() - t0:.0f}s; wrote {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
