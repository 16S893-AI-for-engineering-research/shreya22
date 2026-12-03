"""Tests for scripts/proxy_gap_split.py (ADR 0019 proxy-gap split).

Expected values are recomputed independently from the committed pipeline outputs
(exposure_proxy_hs_over_p2p.csv, pipeline_totals.csv), never taken from the script.
Mistakes caught: factors that do not multiply to the proxy ratio, a ratio inverted
(P2P over HS), the wrong radius, a stale committed JSON, a counterfactual whose w = 0 end
does not reproduce the proxy or whose w -> large end does not approach the cruise ratio.
"""
from __future__ import annotations

import csv
import json
import math
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
OBS = ROOT / "data" / "national-2019q1" / "gauge-observed"
OUT = ROOT / "data" / "results" / "proxy_gap_split.json"


def committed():
    return json.loads(OUT.read_text())["observed"]


def test_proxy_ratio_matches_pipeline_file():
    with open(OBS / "exposure-proxy" / "exposure_proxy_hs_over_p2p.csv") as f:
        row = next(r for r in csv.DictReader(f) if r["species"] == "NOx" and float(r["radius_km"]) == 25)
    r = committed()["ratios_hs_over_p2p"]
    assert math.isclose(r["proxy"], float(row["proxy_hs_over_p2p"]), rel_tol=1e-9)
    assert math.isclose(r["near_ground_nox"], float(row["proxy_raw_near_ground_hs_over_p2p"]), rel_tol=1e-9)
    assert math.isclose(r["population_weighting"], float(row["proxy_population_weighting_factor"]), rel_tol=1e-9)


def test_factors_multiply_to_proxy_and_shares_sum_to_one():
    d = committed()
    r = d["ratios_hs_over_p2p"]
    assert math.isclose(math.prod(r[k] for k in d["identity_factors"]), r["proxy"], rel_tol=1e-12)
    assert math.isclose(sum(d["log_shares"].values()), 1.0, rel_tol=1e-12)


def test_passenger_legs_and_fuel_from_totals():
    with open(OBS / "pipeline_totals.csv") as f:
        t = {(r["structure"], r["metric"]): float(r["value"]) for r in csv.DictReader(f)}
    r = committed()["ratios_hs_over_p2p"]
    assert math.isclose(r["passenger_legs"], t[("hub_spoke", "passenger_legs")] / t[("p2p", "passenger_legs")], rel_tol=1e-12)
    assert math.isclose(r["fuel"], t[("hub_spoke", "fuel_kg")] / t[("p2p", "fuel_kg")], rel_tol=1e-12)
    assert r["proxy"] > r["fuel"] > 1  # direction: hub-and-spoke higher on both


def test_counterfactual_limits():
    d = committed()
    r = d["ratios_hs_over_p2p"]
    for case in d["cruise_counterfactual"].values():
        ws = case["ratio_by_w"]
        assert ws[0][0] == 0 and math.isclose(ws[0][1], r["proxy"], rel_tol=1e-12)
        vals = [v for _, v in ws]
        assert all(a >= b for a, b in zip(vals, vals[1:]))  # monotone toward the cruise ratio
        assert vals[-1] > r["cruise_nox"]


def test_committed_json_is_up_to_date():
    res = subprocess.run([sys.executable, str(ROOT / "project" / "scripts" / "proxy_gap_split.py"), "--check"],
                         capture_output=True, text=True)
    assert res.returncode == 0, res.stdout + res.stderr
