#!/usr/bin/env python3
"""NW-37: national T-100 Q1-2019 share of departures / fuel / NOx by mapping class.

Not a network run: every T-100 passenger departure is assigned the OpenAP fuel
and NOx of its aircraft type at the segment distance (rounded to 100 nm, capped
at 4000 nm), then summed by fleet.mapping_class.  Used to size the effect of the
unmapped-aircraft treatment at national scale.

    uv run --directory project -p 3.11 python scripts/national_fleet_share.py
"""
from __future__ import annotations

import collections
import json
import pathlib
import sys

import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import fleet  # noqa: E402
import openap_perf  # noqa: E402

CACHE = ROOT.parent / "data" / "bts-cache"
Q1 = [CACHE / f"t100_2019_0{m}.csv" for m in (1, 2, 3)]   # Q1 only: the cache may hold more months


def main() -> int:
    frames = []
    for p in Q1:
        for ch in pd.read_csv(p, usecols=["DEPARTURES_PERFORMED", "DISTANCE", "AIRCRAFT_TYPE", "AIRCRAFT_CONFIG"],
                              chunksize=100_000, dtype=str):
            for c in ("DEPARTURES_PERFORMED", "DISTANCE", "AIRCRAFT_CONFIG"):
                ch[c] = pd.to_numeric(ch[c], errors="coerce")
            ch = ch[(ch.AIRCRAFT_CONFIG == 1) & (ch.DEPARTURES_PERFORMED > 0)].copy()
            ch["AIRCRAFT_TYPE"] = ch.AIRCRAFT_TYPE.apply(lambda x: str(int(float(x))).zfill(3))
            ch["D"] = (ch.DISTANCE / 100).round().clip(lower=1) * 100
            frames.append(ch.groupby(["AIRCRAFT_TYPE", "D"]).DEPARTURES_PERFORMED.sum().reset_index())
    df = pd.concat(frames).groupby(["AIRCRAFT_TYPE", "D"]).DEPARTURES_PERFORMED.sum().reset_index()
    cache: dict = {}

    def perf(model, d):
        if (model, d) not in cache:
            r = openap_perf.flight_fuel_nox(model, min(d, 4000.0))
            cache[(model, d)] = (r["fuel_kg"], r["nox_kg"])
        return cache[(model, d)]

    out = {}
    for treatment in fleet.UNMAPPED_TREATMENTS:
        acc = collections.defaultdict(lambda: [0.0, 0.0, 0.0])
        fb = collections.defaultdict(lambda: [0.0, 0.0])   # fallback model -> [departures, fuel]
        for code, d, n in df.itertuples(index=False):
            cls = fleet.mapping_class(code, treatment)
            model = fleet.openap_code(code, treatment)
            fu, nx = perf(model, d) if model else (0.0, 0.0)
            a = acc[cls]
            a[0] += n; a[1] += n * fu; a[2] += n * nx
            if cls == "fallback":
                fb[model][0] += n; fb[model][1] += n * fu
        tot = [sum(v[i] for v in acc.values()) for i in range(3)]
        out[treatment] = {
            "total": {"departures": tot[0], "fuel_kg": tot[1], "nox_kg": tot[2]},
            "by_class": {c: {"departure_share": acc[c][0] / tot[0], "fuel_share": acc[c][1] / tot[1],
                             "nox_share": acc[c][2] / tot[2]} for c in fleet.MAPPING_CLASSES},
            "fallback_by_model": {m: {"departure_share": v[0] / tot[0], "fuel_share": v[1] / tot[1]}
                                  for m, v in sorted(fb.items())},
        }
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
