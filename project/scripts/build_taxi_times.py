#!/usr/bin/env python3
"""
build_taxi_times.py (NW-55) - airport-specific mean taxi-out / taxi-in times from the
BTS On-Time Performance database (open data; ICAO Doc 9889 Appendix 1 to Chapter 3,
para 6.24 "option A": measured airport taxi times).

TAXI_OUT = minutes from gate departure (off-block) to wheels-off; TAXI_IN = minutes from
wheels-on to gate arrival (on-block); both include queueing.  Columns used: Origin,
Dest, TaxiOut, TaxiIn of 'On_Time_Reporting_Carrier_On_Time_Performance_(1987_present)'.
Cancelled flights have no TaxiOut; diverted flights have no TaxiIn: empty cells are skipped.

Usage:
  build_taxi_times.py --year 2019 --months 1 2 3 [--zip-dir DIR]   # downloads if DIR lacks the zips
Writes data/taxi_times_<year>Q<q>.csv (airport, n_taxi_out, mean_taxi_out_min, n_taxi_in,
mean_taxi_in_min; sorted by airport; no timestamps) and data/taxi_times_<year>Q<q>.sources.json
(URL, byte size and sha256 of every input zip, so the table is reproducible and checkable).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import pathlib
import urllib.request
import zipfile
from collections import defaultdict

URL = ("https://transtats.bts.gov/PREZIP/On_Time_Reporting_Carrier_On_Time_Performance_"
       "1987_present_{year}_{month}.zip")
DATA = pathlib.Path(__file__).resolve().parent.parent / "data"


def aggregate(zip_paths):
    out = defaultdict(lambda: [0, 0.0, 0, 0.0])      # airport -> n_out, sum_out, n_in, sum_in
    for zp in zip_paths:
        z = zipfile.ZipFile(zp)
        name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        with z.open(name) as f:
            for row in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8", errors="replace")):
                if row["TaxiOut"]:
                    v = float(row["TaxiOut"])
                    if v >= 0:
                        a = out[row["Origin"]]
                        a[0] += 1
                        a[1] += v
                if row["TaxiIn"]:
                    v = float(row["TaxiIn"])
                    if v >= 0:
                        a = out[row["Dest"]]
                        a[2] += 1
                        a[3] += v
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, default=2019)
    ap.add_argument("--months", type=int, nargs="+", default=[1, 2, 3])
    ap.add_argument("--zip-dir", type=pathlib.Path, default=pathlib.Path("/tmp"))
    a = ap.parse_args(argv)
    q = (a.months[0] - 1) // 3 + 1
    paths, srcs = [], []
    for m in a.months:
        p = a.zip_dir / f"otp_{a.year}_{m}.zip"
        url = URL.format(year=a.year, month=m)
        if not p.exists():
            urllib.request.urlretrieve(url, p)
        b = p.read_bytes()
        paths.append(p)
        srcs.append({"url": url, "bytes": len(b), "sha256": hashlib.sha256(b).hexdigest()})
    agg = aggregate(paths)
    stem = f"taxi_times_{a.year}Q{q}"
    with open(DATA / f"{stem}.csv", "w", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["airport", "n_taxi_out", "mean_taxi_out_min", "n_taxi_in", "mean_taxi_in_min"])
        for ap_ in sorted(agg):
            n_o, s_o, n_i, s_i = agg[ap_]
            w.writerow([ap_, n_o, repr(s_o / n_o) if n_o else "", n_i, repr(s_i / n_i) if n_i else ""])
    (DATA / f"{stem}.sources.json").write_text(json.dumps(
        {"source": "BTS On-Time Performance (Reporting Carrier), fields TaxiOut / TaxiIn",
         "inputs": srcs}, indent=2) + "\n")
    print(f"wrote {stem}.csv: {len(agg)} airports")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
