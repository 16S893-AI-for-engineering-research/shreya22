#!/usr/bin/env python3
"""
project/scripts/check_national_run.py  (NW-36)

Independent post-run verification of a pipeline output directory against its
demand CSV.  It re-derives the routes with the library routing code, runs the
whole invariant suite (invariants.py) on them, and reconciles the written
outputs with the demand file and the db1b ledger:

  1. every OD pair kept by the run satisfies check_endpoints / check_nonnegative
     / check_simple_path / check_hub_intermediates (hub-spoke, and P2P-observed
     whose forced connections go through hubs);
  2. per-OD passenger conservation, abs 1e-9, for both structures;
  3. pipeline_totals passengers == demand passengers - coverage.excluded;
  4. coverage.json identity: input == kept + excluded;
  5. optional --db1b-summary: demand total == SAMPLE_SCALE * raw_passengers_kept.

Usage (from project/src):
  ../.venv/bin/python ../scripts/check_national_run.py --demand D.csv --hubs ATL,ORD \
      --out RUNDIR [--db1b-summary S.json]
Exit code 0 only if every check passes; prints one line per check.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
from collections import defaultdict

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

import distance  # noqa: E402
from hubs import assign_hubs  # noqa: E402
from invariants import (  # noqa: E402
    check_endpoints, check_hub_intermediates, check_nonnegative, check_simple_path,
)
from networks import build_routes_hub_spoke, load_demand  # noqa: E402
from scaling import split_by_coordinates  # noqa: E402
from db1b import SAMPLE_SCALE  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--demand", required=True)
    ap.add_argument("--hubs", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--db1b-summary")
    args = ap.parse_args(argv)
    hubs = [h.strip().upper() for h in args.hubs.split(",") if h.strip()]
    out = pathlib.Path(args.out)
    results = []

    def report(name, ok, detail=""):
        results.append(ok)
        print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")

    demand_all = load_demand(args.demand)
    demand, ex = split_by_coordinates(demand_all, distance.AIRPORT_COORDS)
    nodes = {r.origin for r in demand} | {r.destination for r in demand} | set(hubs)
    assign = assign_hubs(sorted(nodes), hubs, distance.distance_nm)
    hs = build_routes_hub_spoke(demand, hubs=hubs, assign=assign)

    # P2P 'observed' routes are rebuilt from the run's own segments.csv: a
    # nonstop OD exists iff its direct segment carries passengers in p2p rows.
    import csv
    # NW-56: runs with filled leg mixes also write legs that no carrier flies (hub<->spoke
    # legs of connecting itineraries); only mix_source == 't100' rows are observed nonstops.
    with open(out / "segments.csv", newline="") as f:
        p2p_segs = {(r["origin"], r["dest"]) for r in csv.DictReader(f)
                    if r["structure"] == "p2p" and r.get("mix_source", "t100") == "t100"}
    from networks import RouteFlow
    p2p = []
    hs_by_od = {(r.origin, r.destination): r for r in hs}
    # nonstop if the direct segment is present in the p2p output, else hub route
    for r in demand:
        if (r.origin, r.destination) in p2p_segs:
            p2p.append(RouteFlow(r.origin, r.destination, (r.origin, r.destination), r.passengers))
        else:
            p2p.append(hs_by_od[(r.origin, r.destination)])

    man = json.loads((out / "manifest.json").read_text())
    # hub-compressed routes that equal [O, D] are indistinguishable from nonstops;
    # forced_connections counts every OD without an observed nonstop.
    n_forced_exact = sum(1 for r in demand if (r.origin, r.destination) not in p2p_segs)
    report("forced_connections in manifest == ODs without an observed nonstop segment",
           n_forced_exact == man["forced_connections"],
           f"{n_forced_exact} vs {man['forced_connections']}")
    for label, routes in (("hub_spoke", hs), ("p2p", p2p)):
        try:
            check_endpoints(routes)
            check_nonnegative(routes)
            check_simple_path(routes)
            check_hub_intermediates(routes, hubs)
            report(f"invariants[{label}]", True, f"{len(routes)} routes")
        except ValueError as exc:
            report(f"invariants[{label}]", False, str(exc)[:200])
        got = defaultdict(float)
        for r in routes:
            got[(r.origin, r.destination)] += r.passengers
        want = defaultdict(float)
        for d in demand:
            want[(d.origin, d.destination)] += d.passengers
        worst = max((abs(got.get(k, 0.0) - v) for k, v in want.items()), default=0.0)
        report(f"conservation[{label}] max per-OD diff", worst <= 1e-9, f"{worst:.3e}")

    totals = json.loads((out / "pipeline_totals.json").read_text())
    cov = json.loads((out / "coverage.json").read_text())
    kept = sum(r.passengers for r in demand)
    for label, key in (("p2p", "p2p"), ("hub_spoke", "hub_spoke")):
        report(f"totals.passengers[{label}] == kept demand",
               abs(totals[key]["passengers"] - kept) <= 1e-6 * max(kept, 1) and
               abs(totals[key]["passengers"] - kept) < 1.0,
               f"{totals[key]['passengers']:.1f} vs {kept:.1f}")
    c = cov["coordinates"]
    report("coverage identity input == kept + excluded",
           abs(c["input_passengers"] - (c["kept_passengers"] + c["excluded_passengers"])) < 1e-6
           and c["input_od_pairs"] == c["kept_od_pairs"] + c["excluded_od_pairs"],
           f"{c['input_passengers']:.0f} = {c['kept_passengers']:.0f} + {c['excluded_passengers']:.0f}")
    report("coverage.kept == kept demand recomputed", abs(c["kept_passengers"] - kept) < 1e-6)
    report("coverage.input == demand file total",
           abs(c["input_passengers"] - sum(r.passengers for r in demand_all)) < 1e-6)
    if args.db1b_summary:
        s = json.loads(pathlib.Path(args.db1b_summary).read_text())
        report("demand file total == SAMPLE_SCALE x db1b raw_passengers_kept",
               abs(c["input_passengers"] - SAMPLE_SCALE * s["raw_passengers_kept"]) < 1e-6,
               f"{c['input_passengers']:.0f} vs {SAMPLE_SCALE}*{s['raw_passengers_kept']:.0f}")
    ok = all(results)
    print("ALL CHECKS PASSED" if ok else "SOME CHECKS FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
