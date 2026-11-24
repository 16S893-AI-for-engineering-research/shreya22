#!/usr/bin/env python3
"""
project/scripts/calibrate_gauge.py  (NW-60, ADR 0015)

Calibrate the frequency-vs-gauge relationship from 2019 T-100 (all 12 months, passenger
configuration, US domestic airport pairs with coordinates) and write
data/gauge-response/gauge_params_2019.json (the file gauge.GaugeParams.from_file reads).

  PYTHONPATH=project/src uv run --directory project -p 3.11 python scripts/calibrate_gauge.py \
      --cache "$PWD/data/bts-cache" --out "$PWD/data/gauge-response/gauge_params_2019.json"

Method: gauge_fit.py (module docstring).  Unit of observation: directional segment x
12-month 2019 totals (traffic = passengers per day).  Segments with fewer than
--min-departures departures, or no seats/passengers, are excluded (counted).
"""
from __future__ import annotations

import argparse
import glob
import json
import pathlib
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

import distance  # noqa: E402
import fleet  # noqa: E402
import gauge_fit as gf  # noqa: E402
import p2p_rule  # noqa: E402

# 250, not 300.  With 5-fold CV the training folds hold ~80 % of the segments; at 300 the
# 351-segment band 5 fell below the threshold in 4 of 5 folds and merged into band 4, so the
# folds fitted a different group structure from the full fit and the long-haul CV skill was
# meaningless.  Chosen after seeing that diagnostic (reported in the ADR).
MIN_SEGMENTS_PER_GROUP = 250


def segment_table(cache: pathlib.Path, min_departures: float):
    paths = sorted(glob.glob(str(cache / "t100_2019_[01][0-9].csv")))
    if len(paths) != 12:
        raise SystemExit(f"expected 12 monthly T-100 files in {cache}, found {len(paths)}")
    t = fleet.load_t100(paths)
    g = t.groupby(["ORIGIN", "DEST"])[["DEPARTURES_PERFORMED", "SEATS", "PASSENGERS"]].sum().reset_index()
    n_all = len(g)
    coords = distance.AIRPORT_COORDS
    ok = g.ORIGIN.isin(coords) & g.DEST.isin(coords) & (g.ORIGIN != g.DEST)
    g = g[ok].copy()
    g["d"] = [distance.distance_nm(a, b) for a, b in zip(g.ORIGIN, g.DEST)]
    n_coord = len(g)
    g = g[(g.SEATS > 0) & (g.PASSENGERS > 0) & (g.DEPARTURES_PERFORMED >= min_departures) & (g.d > 0)].copy()
    g = g.rename(columns={"ORIGIN": "origin", "DEST": "dest", "DEPARTURES_PERFORMED": "deps",
                          "SEATS": "seats", "PASSENGERS": "pax"})
    edges = p2p_rule.DEFAULT_BAND_EDGES_NM
    g["band"] = [p2p_rule.band_index(x, edges) for x in g.d]
    counts = {"t100_segments": n_all, "with_coordinates": n_coord, "used": len(g),
              "departures_used_share": float(g.deps.sum() / t.DEPARTURES_PERFORMED.sum())}
    return g, edges, counts, [pathlib.Path(p).name for p in paths]


def monthly_within_segment(cache: pathlib.Path, edges, min_months: int = 8, min_deps_month: float = 4.0):
    """Time-series cross-check: the same elasticities estimated from MONTH-TO-MONTH variation
    inside each segment (segment fixed effect), by band.  Each segment is its own cluster.
    Seasonal swings in traffic are mostly demand-driven, so this is the closest observational
    analogue of 'the same leg carries more passengers'.  Months are rescaled to 30 days."""
    paths = sorted(glob.glob(str(cache / "t100_2019_[01][0-9].csv")))
    frames = []
    for p in paths:
        d = pd.read_csv(p, usecols=["DEPARTURES_PERFORMED", "SEATS", "PASSENGERS", "ORIGIN", "DEST",
                                    "AIRCRAFT_CONFIG", "MONTH"])
        frames.append(d[(d.AIRCRAFT_CONFIG == 1) & (d.DEPARTURES_PERFORMED > 0)])
    t = pd.concat(frames)
    m = t.groupby(["ORIGIN", "DEST", "MONTH"])[["DEPARTURES_PERFORMED", "SEATS", "PASSENGERS"]].sum().reset_index()
    m = m[(m.SEATS > 0) & (m.PASSENGERS > 0) & (m.DEPARTURES_PERFORMED >= min_deps_month)]
    ndays = {1: 31, 2: 28, 3: 31, 4: 30, 5: 31, 6: 30, 7: 31, 8: 31, 9: 30, 10: 31, 11: 30, 12: 31}
    f = 30.0 / m.MONTH.map(ndays)
    coords = distance.AIRPORT_COORDS
    m = m[m.ORIGIN.isin(coords) & m.DEST.isin(coords) & (m.ORIGIN != m.DEST)]
    f = f.loc[m.index]
    k = m.ORIGIN + ">" + m.DEST
    m = m[k.map(k.value_counts()) >= min_months]
    f = f.loc[m.index]
    seg = m.assign(origin=(m.ORIGIN + ">" + m.DEST), dest=m.MONTH.astype(str),
                   deps=m.DEPARTURES_PERFORMED * f, seats=m.SEATS * f, pax=m.PASSENGERS * f)
    cache_d = {}
    seg["d"] = [cache_d.setdefault((a, b), distance.distance_nm(a, b)) for a, b in zip(m.ORIGIN, m.DEST)]
    seg["band"] = [p2p_rule.band_index(x, edges) for x in seg.d]
    out = {}
    for b, h in seg.groupby("band"):
        try:
            r = gf.fit_band(h[["origin", "dest", "band", "deps", "seats", "pax"]], days=30.0, n_boot=0)
        except ValueError:
            continue
        out[int(b)] = {k: r[k] for k in ("seats_elasticity", "lf_elasticity", "freq_elasticity",
                                         "seats_within_r2", "lf_within_r2", "n_segments", "n_origins")}
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--min-departures", type=float, default=12.0,
                    help="drop segments with fewer 2019 departures (default 12 = monthly service)")
    ap.add_argument("--n-boot", type=int, default=300)
    args = ap.parse_args(argv)

    df, edges, counts, files = segment_table(pathlib.Path(args.cache), args.min_departures)
    days = 365.0
    fit = gf.fit_all_bands(df, edges, days=days, min_segments=MIN_SEGMENTS_PER_GROUP, n_boot=args.n_boot)
    p = fit["params"]
    skill_in = gf.anchored_skill(df, days=days,
                                 seats_elasticity=dict(enumerate(p["seats_elasticity"])),
                                 lf_elasticity=dict(enumerate(p["lf_elasticity"])))
    skill_in.pop("_sums")
    skill_cv = gf.cross_validated_skill(df, edges, days=days, min_segments=MIN_SEGMENTS_PER_GROUP)
    # overall (all bands in one fit) for reference
    allfit = gf.fit_band(df.assign(band=1), days=days, n_boot=args.n_boot)

    out = {
        "what": "NW-60 calibration of seats per departure and load factor vs segment traffic (ADR 0015)",
        "data": {"files": files, "period_days": days, "min_departures": args.min_departures, **counts},
        "model": "within-(origin, band) weighted (weights = departures) regression of ln(seats/dep) and "
                 "ln(load factor) on ln(pax/day); SE: bootstrap over origins; see gauge_fit.py",
        "min_segments_per_fit_group": MIN_SEGMENTS_PER_GROUP,
        "fit_groups": fit["groups"],
        "bands": fit["bands"],
        "all_bands_pooled_fit": allfit,
        "skill_in_sample_leave_one_out": skill_in,
        "skill_cross_validated_by_origin_5fold": skill_cv,
        "monthly_within_segment_cross_check": monthly_within_segment(pathlib.Path(args.cache), edges),
        "params": p,
    }
    pathlib.Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    pathlib.Path(args.out).write_text(json.dumps(out, indent=1, sort_keys=False) + "\n", encoding="utf-8")
    print(f"wrote {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
