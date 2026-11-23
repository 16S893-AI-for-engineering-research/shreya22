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
    ap.add_argument("--proxy", action="store_true",
                    help="NW-58: add the exposure PROXY metrics (ADR 0013) and the R / origin-share axes; "
                         "runs the pipeline with species")
    args = ap.parse_args(argv)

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


if __name__ == "__main__":
    sys.exit(main())
