"""
NW-62 tests: attributed prediction vs whole-network hybrid, trade-off points and figure, threshold scan.

Scientific contract (written before the implementation)
-------------------------------------------------------
Prediction.  For a market table (average-cost attribution, ADR 0014) a hybrid that takes market m from network
s(m) in {p2p, hs} has the predicted total  sum_m value_{s(m)}(m).  s(m) = the rule's answer on decision-set
markets (nonstop -> p2p, connect -> hs) and ``outside`` ('p2p' | 'hs') on every other market.  The gap is
(actual - predicted) / predicted, signed; relative to P2P it is reported too, so the size of the gap is read
against the size of the effect it qualifies.
Figure.  Plotted offsets are the numbers of the points table (fuel in Mt, proxy in 1e13 kg-persons, and the
percentage change vs the run's own point-to-point network); labels say PROXY; nothing is drawn that is not a row.
Scan.  threshold_scan(T): connect decision-set markets with distance > T (other conditions as given) and report the
attributed total change vs all-nonstop.  Expected values are hand-derived below.
"""
from __future__ import annotations

import math
import pathlib
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
import hybrid_report as hr  # noqa: E402

NS = "p2p_nonstop_hs_connecting"


def table():
    """Five markets.  m0 NS pax 100 (<= 10/day: ppd 10 on 10 days), m1 NS 400, m2 identical_nonstop,
    m3 hs_nonstop_p2p_connecting, m4 identical_connecting.  fuel: (hs, p2p) per market."""
    d = pd.DataFrame({
        "origin": list("ABCDE"), "dest": list("VWXYZ"),
        "routing_case": [NS, NS, "identical_nonstop", "hs_nonstop_p2p_connecting", "identical_connecting"],
        "passengers": [100.0, 400.0, 50.0, 30.0, 20.0],
        "passengers_per_day": [10.0, 40.0, 5.0, 3.0, 2.0], "distance_nm": [1000.0, 2000.0, 300.0, 700.0, 900.0],
        "hs_detour": [1.3, 1.1, 1.0, 1.0, 1.5], "endpoint_class": ["hub-large"] * 5,
        "hs_fuel_kg": [30.0, 90.0, 11.0, 5.0, 7.0], "p2p_fuel_kg": [20.0, 120.0, 10.0, 8.0, 6.0],
        "hs_proxy_NOx_R25": [300.0, 900.0, 110.0, 50.0, 70.0], "p2p_proxy_NOx_R25": [200.0, 1200.0, 100.0, 80.0, 60.0]})
    return d


RULE = {"features": ["distance_nm", "passengers_per_day", "hs_detour", "n_small_endpoints"],
        "leaves": [{"if": [{"feature": "distance_nm", "op": "<=", "threshold": 1500.0}], "nonstop": True},
                   {"if": [{"feature": "distance_nm", "op": ">", "threshold": 1500.0}], "nonstop": False}]}


def test_predicted_total_hand_numbers_outside_p2p_and_hs():
    """m0 (1000 nm) stays nonstop -> p2p 20; m1 (2000 nm) connects -> hs 90.
    outside p2p: m2 10, m3 8, m4 6 -> 20 + 90 + 10 + 8 + 6 = 134;  outside hs: 11 + 5 + 7 -> 20 + 90 + 23 = 133."""
    d = table()
    assert hr.predicted_total(d, RULE, "fuel_kg", outside="p2p") == pytest.approx(134.0)
    assert hr.predicted_total(d, RULE, "fuel_kg", outside="hs") == pytest.approx(133.0)
    assert hr.predicted_total(d, RULE, "proxy_NOx_R25", outside="p2p") == pytest.approx(200 + 900 + 100 + 80 + 60)


def test_predicted_total_limits():
    """Rule 'always nonstop' + outside p2p = the P2P column sum; 'always connect' + outside hs = the HS column sum."""
    d = table()
    never = {"features": RULE["features"], "leaves": [{"if": [], "nonstop": True}]}
    always = {"features": RULE["features"], "leaves": [{"if": [], "nonstop": False}]}
    assert hr.predicted_total(d, never, "fuel_kg", outside="p2p") == pytest.approx(d.p2p_fuel_kg.sum())
    assert hr.predicted_total(d, always, "fuel_kg", outside="hs") == pytest.approx(d.hs_fuel_kg.sum())


def test_predicted_total_rejects_bad_input():
    d = table()
    with pytest.raises(ValueError):
        hr.predicted_total(d, RULE, "fuel_kg", outside="both")
    with pytest.raises(KeyError):
        hr.predicted_total(d, RULE, "no_such_column", outside="p2p")
    d.loc[0, "hs_fuel_kg"] = float("nan")
    with pytest.raises(ValueError):
        hr.predicted_total(d, RULE, "fuel_kg", outside="p2p")


def test_gap_report_signs_and_scale():
    """actual 133.0 against predicted 134.0: gap = -1/134; effect vs P2P (actual 133, P2P total 20+120+10+8+6=164)."""
    g = hr.gap_report(table(), RULE, {"fuel_kg": (133.0, 164.0)}, outside="p2p")["fuel_kg"]
    assert g["predicted"] == pytest.approx(134.0) and g["actual"] == 133.0
    assert g["gap_rel"] == pytest.approx(-1.0 / 134.0)
    assert g["predicted_vs_p2p"] == pytest.approx(134.0 / 164.0 - 1) and g["actual_vs_p2p"] == pytest.approx(133.0 / 164.0 - 1)
    assert g["gap_share_of_effect"] == pytest.approx((133.0 - 134.0) / (134.0 - 164.0))
    assert g["p2p_table_total"] == pytest.approx(164.0)


def test_gap_report_refuses_a_table_whose_p2p_total_differs_from_the_run():
    """The table must be the one of the run: a P2P total that differs from the run's by > 1e-6 raises."""
    with pytest.raises(ValueError, match="does not match"):
        hr.gap_report(table(), RULE, {"fuel_kg": (133.0, 170.0)}, outside="p2p")


# ── trade-off points and figure ───────────────────────────────────────────────────────────────────────────────
def runs():
    """Two groups: headline (observed) with p2p / hs / two hybrids, sensitivity (responsive) with its own three."""
    def r(name, group, st, fuel, proxy, label=None):
        return {"run": name, "group": group, "structure": st, "label": label or st, "fuel_kg": fuel * 1e9,
                "proxy_NOx_R25": proxy * 1e13, "gauge": "observed" if group == "headline" else "responsive"}
    return [r("observed", "headline", "p2p", 7.4, 2.2), r("observed", "headline", "hub_spoke", 8.4, 3.0),
            r("observed", "headline", "hybrid", 7.35, 2.22, "fuel-led hybrid"),
            r("observed", "headline", "hybrid", 7.36, 2.21, "both-axes hybrid"),
            r("resp", "sensitivity", "p2p", 7.6, 2.3), r("resp", "sensitivity", "hub_spoke", 8.2, 2.9),
            r("resp", "sensitivity", "hybrid", 7.55, 2.33, "fuel-led hybrid (responsive)")]


def test_points_units_and_changes_vs_own_p2p():
    p = hr.tradeoff_points(runs())
    row = p[(p.run == "observed") & (p.label == "fuel-led hybrid")].iloc[0]
    assert row.fuel_Mt == pytest.approx(7.35) and row.proxy_1e13 == pytest.approx(2.22)
    assert row.fuel_vs_p2p_pct == pytest.approx(100 * (7.35 / 7.4 - 1)) and row.proxy_vs_p2p_pct == pytest.approx(100 * (2.22 / 2.2 - 1))
    hs = p[(p.run == "resp") & (p.structure == "hub_spoke")].iloc[0]
    assert hs.fuel_vs_p2p_pct == pytest.approx(100 * (8.2 / 7.6 - 1))             # against ITS OWN run's P2P, not the headline's
    p2 = p[p.structure == "p2p"]
    assert (p2.fuel_vs_p2p_pct == 0).all() and (p2.proxy_vs_p2p_pct == 0).all()


def test_points_refuse_a_run_without_exactly_one_p2p_or_with_bad_values():
    bad = [x for x in runs() if not (x["run"] == "resp" and x["structure"] == "p2p")]
    with pytest.raises(ValueError, match="point-to-point"):
        hr.tradeoff_points(bad)
    nan = runs()
    nan[2]["fuel_kg"] = float("nan")
    with pytest.raises(ValueError):
        hr.tradeoff_points(nan)
    neg = runs()
    neg[0]["proxy_NOx_R25"] = -1.0
    with pytest.raises(ValueError):
        hr.tradeoff_points(neg)


def test_figure_plots_exactly_the_points_table_and_labels_the_proxy():
    """Truth test: the offsets of every PathCollection are the table's (fuel_Mt, proxy_1e13) rows of that group and
    structure (left panel) and, for hybrids, (fuel_vs_p2p_pct, proxy_vs_p2p_pct) (zoom panel, point-to-point at the
    origin, hub-and-spoke off scale and stated in the title); titles/labels say PROXY and carry no
    'exposure' or 'health' claim (ADR 0013); the panels' axis labels carry the units."""
    p = hr.tradeoff_points(runs())
    fig = hr.tradeoff_figure(p)
    a, b = fig.axes[0], fig.axes[1]
    got_a, got_b = {}, {}
    for ax, got in ((a, got_a), (b, got_b)):
        for c in ax.collections:
            gid = c.get_gid() or ""
            if gid.startswith("pts:"):
                got[gid] = np.asarray(c.get_offsets())
    for (grp, st), g in p.groupby(["group", "structure"]):
        key = f"pts:{grp}:{st}"
        assert key in got_a, key
        assert np.allclose(got_a[key], g[["fuel_Mt", "proxy_1e13"]].to_numpy(float), rtol=1e-12)
        if st == "hybrid":
            assert np.allclose(got_b[key], g[["fuel_vs_p2p_pct", "proxy_vs_p2p_pct"]].to_numpy(float), rtol=1e-12)
        elif st == "p2p":
            assert np.allclose(got_b[key], 0.0)                 # the origin of the zoom panel
        else:                                                    # hub-and-spoke is off the zoom scale: not drawn there
            assert key not in got_b
    assert sum(len(v) for v in got_a.values()) == len(p)
    text = " ".join([ax.get_title() + ax.get_xlabel() + ax.get_ylabel() for ax in fig.axes])
    assert "PROXY" in text and "exposure" not in text.lower() and "health" not in text.lower()
    assert "Mt" in a.get_xlabel() and "%" in b.get_xlabel() and "%" in b.get_ylabel()


def test_figure_hybrids_sit_where_the_table_says_relative_to_p2p():
    """In the zoom panel the origin is point-to-point: a hybrid with less fuel and more proxy is left of 0 and above 0."""
    p = hr.tradeoff_points(runs())
    fig = hr.tradeoff_figure(p)
    for c in fig.axes[1].collections:
        if c.get_gid() == "pts:headline:hybrid":
            off = np.asarray(c.get_offsets())
            assert (off[:, 0] < 0).all() and (off[:, 1] > 0).all()


def test_figure_is_byte_deterministic(tmp_path):
    p = hr.tradeoff_points(runs())
    out = []
    for k in (1, 2):
        fig = hr.tradeoff_figure(p)
        svg, png = hr.save_figure(fig, tmp_path / f"f{k}")
        out.append((svg.read_bytes(), png.read_bytes()))
    assert out[0] == out[1]
    assert b"Date" not in out[0][0][:600] and b"<dc:date>" not in out[0][0]


# ── threshold scan (band-edge check) ──────────────────────────────────────────────────────────────────────────
def test_threshold_scan_hand_numbers():
    """connect decision-set markets with distance > T and ppd <= 20: m0 (1000 nm, ppd 10, hs 30 vs p2p 20) and m1
    (2000 nm, ppd 40: excluded by ppd).  T = 500: m0 connects -> +10 over all-nonstop total (20 + 120 = 140): +10/140.
    T = 1000: distance 1000 is not > 1000 -> nothing connects -> 0.  T = 0: same as T = 500."""
    d = table()
    s = hr.threshold_scan(d, [0.0, 500.0, 1000.0], "fuel_kg", ppd_max=20.0, detour_max=None)
    assert s == pytest.approx([10.0 / 140.0, 10.0 / 140.0, 0.0])
    s2 = hr.threshold_scan(d, [500.0], "fuel_kg", ppd_max=None, detour_max=1.2)       # m0 detour 1.3 excluded, m1 1.1 ok
    assert s2 == pytest.approx([(90.0 - 120.0) / 140.0])


def test_threshold_scan_is_the_inclusive_right_rule_and_monotone_in_the_decision_set():
    """T huge connects nothing; T negative connects every market passing the other conditions (property)."""
    rng = np.random.default_rng(5)
    n = 200
    d = pd.DataFrame({"routing_case": [NS] * n, "distance_nm": rng.uniform(100, 3000, n),
                      "passengers_per_day": rng.uniform(1, 100, n), "hs_detour": rng.uniform(1, 2, n),
                      "hs_fuel_kg": rng.uniform(1, 9, n), "p2p_fuel_kg": rng.uniform(1, 9, n), "passengers": np.ones(n)})
    assert hr.threshold_scan(d, [1e9], "fuel_kg", ppd_max=None, detour_max=None) == [0.0]
    all_hs = hr.threshold_scan(d, [-1.0], "fuel_kg", ppd_max=None, detour_max=None)[0]
    assert all_hs == pytest.approx(d.hs_fuel_kg.sum() / d.p2p_fuel_kg.sum() - 1.0)


def test_threshold_figure_plots_the_curves_it_was_given():
    """Truth test: each line's data are the (T, 100 x change) arrays passed in; the edge marks are vertical lines at the
    stated edges; nothing else is drawn as data."""
    t = [900.0, 1000.0, 1100.0]
    curves = {"base": (t, [-0.01, -0.02, -0.03]), "shifted": (t, [0.0, -0.005, -0.01])}
    fig = hr.threshold_figure(curves, {"base": 1500.0, "shifted": 1250.0})
    ax = fig.axes[0]
    lines = {ln.get_gid(): ln for ln in ax.lines if (ln.get_gid() or "").startswith("curve:")}
    assert sorted(lines) == ["curve:base", "curve:shifted"]
    assert np.allclose(lines["curve:base"].get_ydata(), [-1.0, -2.0, -3.0]) and np.allclose(lines["curve:shifted"].get_ydata(), [0.0, -0.5, -1.0])
    assert list(lines["curve:base"].get_xdata()) == t
    vx = sorted(float(ln.get_xdata()[0]) for ln in ax.lines if not (ln.get_gid() or "").startswith("curve:") and len(set(ln.get_xdata())) == 1
                and ln.get_ydata()[0] != ln.get_ydata()[-1])
    assert vx == [1250.0, 1500.0]
