"""
NW-62: the committed results in data/hybrid/ are internally consistent and say what they say.

Each test recomputes a number from an independent source in the repository (the committed NW-59 market tables, the NW-61 rule
files, the rerun manifests) and compares it with the committed file.  The committed files must exist: a missing file fails.
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import json
import pathlib
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
import conditions as C  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
H = ROOT / "data" / "hybrid"


def jl(p):
    return json.loads((H / p).read_text())


@pytest.fixture(scope="module")
def results():
    return jl("results.json")["runs"]


@pytest.fixture(scope="module")
def tables():
    return {g: pd.read_csv(ROOT / "data" / "market" / f"national-2019Q1-{g}" / "market_table.csv.gz") for g in ("observed", "responsive")}


def test_strict_json_and_proxy_labels():
    for f in H.rglob("*.json"):
        json.loads(f.read_text(), parse_constant=lambda c: (_ for _ in ()).throw(ValueError(f"{f}: {c}")))
    lab = jl("results.json")["label"]
    assert "not exposure" in lab and "not health burden" in lab and "sensitivity" in lab
    assert "not exposure" in (H / "results_tables.md").read_text().lower()


def test_every_run_records_the_rule_it_used_and_the_hash_matches_the_committed_rule_file(results):
    for name, r in results.items():
        path = ROOT / r["rule_file"]
        assert r["rule_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest(), name
        m = jl(f"runs/{name}.json")
        assert m["hybrid"]["rule_sha256"] == r["rule_sha256"] and m["hybrid"]["outside"] == r["outside"]


def test_passengers_are_conserved_in_every_run(results):
    for name, r in results.items():
        v = r["values"]
        assert v["hybrid"]["passengers"] == v["p2p"]["passengers"] == v["hub_spoke"]["passengers"], name


def test_decision_set_counts_match_the_committed_market_table_and_the_rule(results, tables):
    """17,814 decision-set markets / 37.75 M passengers; the connected counts equal an independent evaluation of the rule file
    with conditions.apply_rules_json on the committed table (headline and responsive runs)."""
    for name in ("observed_fuel_led", "observed_both_axes", "responsive_fuel_led"):
        r = results[name]
        d = tables[r["gauge"]]
        ds = C.decision_set(d)
        keep = C.apply_rules_json(json.loads((ROOT / r["rule_file"]).read_text()), ds)
        got = r["decision_set"]
        assert got["markets"] == len(ds) == 17814
        assert got["connected_markets"] == int((~keep).sum())
        assert got["connected_passengers"] == pytest.approx(float(ds.passengers.to_numpy()[~keep].sum()), rel=1e-12)


def test_headline_hybrids_equal_the_attributed_prediction_within_1e4_and_the_gap_is_what_the_table_says(results, tables):
    """Predicted totals recomputed here from the committed table by a plain column sum; actual totals from the run; the
    gap in results.json is their difference."""
    for name in ("observed_fuel_led", "observed_both_axes"):
        r = results[name]
        d = tables["observed"]
        ds_mask = (d.routing_case == C.NS).to_numpy()
        keep = np.zeros(len(d), bool)
        keep[ds_mask] = C.apply_rules_json(json.loads((ROOT / r["rule_file"]).read_text()), d[ds_mask])
        take_p2p = np.where(ds_mask, keep, True)             # outside = p2p
        for metric in ("fuel_kg", "nox_kg", "proxy_NOx_R25"):
            pred = float(np.where(take_p2p, d[f"p2p_{metric}"], d[f"hs_{metric}"]).sum())
            g = r["gap"][metric]
            assert g["predicted"] == pytest.approx(pred, rel=1e-9)
            assert g["gap_rel"] == pytest.approx((r["values"]["hybrid"][metric] - pred) / pred, rel=1e-9)
            assert abs(g["gap_rel"]) < 1e-4


def test_outside_hs_runs_reproduce_the_prediction_to_rounding(results):
    """With outside = hub-and-spoke every leg of the hybrid is one of the pure networks' legs at its own aircraft, so the
    whole-network total equals the attributed prediction to floating-point rounding (observed gauge)."""
    for name in ("observed_fuel_led_hsout", "always_nonstop_hsout"):
        for m, g in results[name]["gap"].items():
            assert abs(g["gap_rel"]) < 1e-9, (name, m)


def test_points_csv_is_the_run_totals_in_stated_units(results):
    pts = pd.read_csv(H / "points.csv")
    for name, r in results.items():
        for st in ("p2p", "hub_spoke", "hybrid"):
            row = pts[(pts.run == name) & (pts.structure == st)]
            assert len(row) == 1, (name, st)
            assert row.fuel_Mt.iloc[0] == pytest.approx(r["values"][st]["fuel_kg"] / 1e9, rel=1e-8)
            assert row.proxy_1e13.iloc[0] == pytest.approx(r["values"][st]["proxy_NOx_R25"] / 1e13, rel=1e-8)
        h = pts[(pts.run == name) & (pts.structure == "hybrid")].iloc[0]
        assert h.fuel_vs_p2p_pct == pytest.approx(100 * r["hybrid_vs_p2p"]["fuel_kg"], rel=1e-6, abs=1e-9)
        assert h.proxy_vs_p2p_pct == pytest.approx(100 * r["hybrid_vs_p2p"]["proxy_NOx_R25"], rel=1e-6, abs=1e-9)


def test_hybrid_routes_file_gives_every_market_a_pure_network_route():
    """hybrid_routes (headline runs): 65,642 markets, route = p2p_route or hs_route, route_from says which, rule answer present
    exactly on the decision set."""
    for name in ("observed_fuel_led", "observed_both_axes"):
        with gzip.open(H / "routes" / f"{name}.csv.gz", "rt", newline="") as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 65642
        for r in rows[:: 37]:
            assert r["route"] == (r["p2p_route"] if r["route_from"] == "p2p" else r["hs_route"])
            assert (r["rule_keeps_nonstop"] != "") == (r["routing_case"] == C.NS)
        ds = [r for r in rows if r["routing_case"] == C.NS]
        assert len(ds) == 17814
        assert all((r["route_from"] == "p2p") == (r["rule_keeps_nonstop"] == "1") for r in ds)
        assert all(r["route_from"] == "p2p" for r in rows if r["routing_case"] != C.NS)       # outside = p2p


def test_band_edge_scan_csv_is_the_curve_in_the_json_and_in_the_figure():
    sc = pd.read_csv(H / "band_edge_scan.csv")
    be = jl("band_edges.json")["variants"]
    for v, r in be.items():
        s = sc[sc.variant == v].sort_values("T_nm")
        assert s.fuel_change_vs_all_nonstop.min() == pytest.approx(r["scan_best_change"], abs=1e-8)
        assert float(s.loc[s.fuel_change_vs_all_nonstop.idxmin(), "T_nm"]) == r["scan_best_T_nm"]
        assert float(s.loc[s["T_nm"] == 1500.0, "fuel_change_vs_all_nonstop"].iloc[0]) == pytest.approx(r["scan_change_at_1500"], abs=1e-8)
    svg = (H / "band_edge_scan.svg").read_text()
    assert "curve:" in svg or "base" in svg


def test_band_edge_base_variant_reproduces_the_committed_market_table_scan(tables):
    """The base scan equals an independent recomputation on the committed NW-59 table (no rerun needed)."""
    d = tables["observed"]
    s = d[d.routing_case == C.NS]
    ok = (s.passengers_per_day <= 86.2222) & (s.hs_detour <= 1.0463)
    sc = pd.read_csv(H / "band_edge_scan.csv")
    b = sc[sc.variant == "base"]
    for t, y in zip(b.T_nm, b.fuel_change_vs_all_nonstop):
        conn = (s.distance_nm > t) & ok
        exp = float(np.where(conn, s.hs_fuel_kg, s.p2p_fuel_kg).sum() / s.p2p_fuel_kg.sum() - 1.0)
        assert y == pytest.approx(exp, abs=1e-8)


def test_figure_files_exist_and_say_proxy():
    for stem in ("tradeoff", "band_edge_scan"):
        assert (H / f"{stem}.png").stat().st_size > 5000
        svg = (H / f"{stem}.svg").read_text()
        assert "<dc:date>" not in svg
    t = (H / "tradeoff.svg").read_text()
    assert "PROXY" in t and "exposure" not in t.lower().replace("not exposure", "") and "health" not in t.lower()


def test_step_at_the_band_edge_all_markets_value_recomputes_from_the_committed_table(tables):
    """The base 'all P2P-nonstop markets' step at 1,500 nm (ratio of fuel per passenger-nm above/below the edge) equals an
    independent recomputation on the committed NW-59 table.  The mix-source split needs the uncommitted segments.csv."""
    d = tables["observed"]
    d = d[d.p2p_legs == 1]
    lo, hi = d[(d.distance_nm >= 1400) & (d.distance_nm < 1500)], d[(d.distance_nm >= 1500) & (d.distance_nm < 1600)]
    f = lambda z: z.p2p_fuel_kg.sum() / (z.passengers * z.distance_nm).sum()
    got = jl("band_edges.json")["step_at_band_edge"]["variants"]["base"]["at_x_nm"]["1500"]["all_p2p_nonstop_markets"]
    assert got["ratio"] == pytest.approx(f(hi) / f(lo), rel=1e-7)
    assert (got["n_below"], got["n_above"]) == (len(lo), len(hi))


def test_step_follows_the_edge_in_origin_band_legs_and_not_in_t100_legs():
    """The finding stated in README: the step at x sits in origin-band-priced legs and moves with the edge; T-100 legs show a
    mild step at 1,500 whatever the edge.  Thresholds are loose (the point is the sign of the contrast), data in band_edges.json."""
    v = jl("band_edges.json")["step_at_band_edge"]["variants"]
    ob = lambda var, x: v[var]["at_x_nm"][str(x)]["mix_source_origin_band"]["ratio"]
    t1 = lambda var, x: v[var]["at_x_nm"][str(x)]["mix_source_t100"]["ratio"]
    assert ob("base", 1500) > 1.4 and ob("e1500_1250", 1500) < 1.15 and ob("e1500_1750", 1500) < 1.15   # the 1,500 step goes away when the edge moves
    assert ob("e1500_1250", 1250) > 1.1 and ob("e1500_1750", 1750) > 1.1                               # and appears at the new edge
    assert all(1.0 < t1(var, 1500) < 1.12 for var in v)                                                 # observed legs: mild, edge-independent
