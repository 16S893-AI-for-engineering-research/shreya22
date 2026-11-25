"""
NW-61 tests: conditions map, interpretable rules, hybrid-rule JSON (ADR 0014, ADR 0013 proxy wording).

Scientific contract (written before the implementation)
-------------------------------------------------------
Population.  The *decision set* is the markets routed nonstop by point-to-point and via a hub by
hub-and-spoke (routing_case 'p2p_nonstop_hs_connecting'): there a hybrid can really choose.  Markets
with identical routing differ only through leg loads and are not decisions.
Label.  On a metric (fuel, or the exposure PROXY) the market's label is +1 when point-to-point is
lower, -1 when hub-and-spoke is lower, 0 for a tie (relative difference <= 1e-6).  Ties and
non-finite values are excluded from fitting and reported, never relabelled.
Rules.  A passenger-weighted CART tree of depth <= 3 (weighted Gini, splits at midpoints between
neighbouring distinct values, left = value <= threshold) and a weighted logistic model on <= 4
features.  Accuracy is passenger-weighted; the majority-class baseline is reported next to it.

Mistakes each test is meant to catch are named in the docstrings.  Expected values are derived by
hand (small examples) or by an independent plain-python interpreter, never by the function under test.
"""
from __future__ import annotations

import itertools
import json
import math
import pathlib
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
import conditions as C  # noqa: E402

REPO = pathlib.Path(__file__).resolve().parents[2]


def frame(rows):
    """rows: (pax, dist, ppd, detour, endpoint, case, hs_fuel, p2p_fuel, hs_proxy, p2p_proxy)."""
    cols = ["passengers", "distance_nm", "passengers_per_day", "hs_detour", "endpoint_class",
            "routing_case", "hs_fuel_kg", "p2p_fuel_kg", "hs_proxy_NOx_R25", "p2p_proxy_NOx_R25"]
    d = pd.DataFrame(rows, columns=cols)
    d.insert(0, "dest", [f"D{i}" for i in range(len(d))])
    d.insert(0, "origin", [f"O{i}" for i in range(len(d))])
    return d


NS = "p2p_nonstop_hs_connecting"


# ── labels and weighted accuracy ────────────────────────────────────────────────────────────
def test_labels_hand_example_and_tie_rule():
    """+1 when P2P lower, -1 when HS lower, 0 on tie (rel 1e-6), both-zero is a tie.
    Catches a flipped sign, a strict-equality tie test and a divide-by-zero on zero proxy."""
    hs = np.array([1.0, 2.0, 5.0, 0.0, 1.0000000001, 3.0])
    p2 = np.array([2.0, 2.0, 3.0, 0.0, 1.0, 0.0])
    assert C.labels(hs, p2).tolist() == [-1, 0, 1, 0, 0, 1]


def test_labels_reject_nonfinite_and_negative():
    with pytest.raises(ValueError):
        C.labels(np.array([1.0, np.nan]), np.array([1.0, 1.0]))
    with pytest.raises(ValueError):
        C.labels(np.array([1.0, -1.0]), np.array([1.0, 1.0]))


def test_weighted_accuracy_hand_example():
    """correct = 10 + 3 of total 15 -> 13/15.  Catches unweighted accuracy (would be 0.5)."""
    y = np.array([1, 0, 1, 1], bool)
    p = np.array([1, 1, 0, 1], bool)
    w = np.array([10.0, 1.0, 1.0, 3.0])
    assert C.weighted_accuracy(y, p, w) == pytest.approx(13 / 15, abs=1e-15)
    assert C.weighted_accuracy(y, p, np.ones(4)) == 0.5


def test_weighted_accuracy_rejects_bad_weights():
    y = np.array([1, 0], bool)
    for w in ([0.0, 0.0], [1.0, -1.0], [1.0, np.nan]):
        with pytest.raises(ValueError):
            C.weighted_accuracy(y, y, np.array(w))


# ── tree ────────────────────────────────────────────────────────────────────────────────────
def predict_py(node, x):
    """independent interpreter of the nested-dict tree (left = value <= threshold)."""
    while "leaf" not in node:
        node = node["left"] if x[node["feature"]] <= node["threshold"] else node["right"]
    return node["leaf"]["value"]


def test_tree_finds_threshold_midpoint_and_stops():
    """y = x <= 4 on 1..10: one split at 4.5, pure leaves, no further splitting."""
    x = np.arange(1.0, 11.0).reshape(-1, 1)
    y = x[:, 0] <= 4
    t = C.fit_tree(x, y, np.ones(10), ["x"], max_depth=3)
    assert t["feature"] == 0 and t["threshold"] == 4.5
    assert t["left"]["leaf"]["value"] is True and t["right"]["leaf"]["value"] is False
    assert C.tree_depth(t) == 1


def test_tree_split_depends_on_weights():
    """x = 1..5, y = [1,1,0,1,0].  Weighted impurity sum(w*gini) per candidate split, by hand:
    equal weights: 1.5 -> 2.0, 2.5 -> 1.333 (best), 3.5 -> 2.333, 4.5 -> 1.5.
    weight 100 on x=4: 1.5 -> 3.92, 2.5 -> 3.92, 3.5 -> 3.31, 4.5 -> 1.98 (best).
    Catches an unweighted Gini (it would keep 2.5)."""
    x = np.arange(1.0, 6.0).reshape(-1, 1)
    y = np.array([1, 1, 0, 1, 0], bool)
    t1 = C.fit_tree(x, y, np.ones(5), ["x"], max_depth=1)
    t2 = C.fit_tree(x, y, np.array([1.0, 1.0, 1.0, 100.0, 1.0]), ["x"], max_depth=1)
    assert t1["threshold"] == 2.5
    assert t2["threshold"] == 4.5


def test_tree_collapses_siblings_with_the_same_prediction():
    """A split whose two leaves predict the same class adds nothing to an interpretable rule."""
    x = np.arange(1.0, 5.0).reshape(-1, 1)
    y = np.array([1, 1, 0, 1], bool)
    t = C.fit_tree(x, y, np.array([1.0, 1.0, 1.0, 100.0]), ["x"], max_depth=1)
    assert "leaf" in t and t["leaf"]["value"] is True


def test_tree_depth_limit_and_validation():
    rng = np.random.default_rng(1)
    x = rng.normal(size=(300, 3))
    y = rng.random(300) < 0.5
    for d in (1, 2, 3):
        assert C.tree_depth(C.fit_tree(x, y, np.ones(300), list("abc"), max_depth=d)) <= d
    with pytest.raises(ValueError):
        C.fit_tree(x, y, np.ones(300), list("abc"), max_depth=4)


def test_tree_xor_needs_depth_two():
    """XOR of two binary features: depth 1 cannot beat 0.5, depth 2 is exact."""
    x = np.array(list(itertools.product([0.0, 1.0], repeat=2)) * 5)
    y = (x[:, 0] != x[:, 1])
    t1 = C.fit_tree(x, y, np.ones(len(y)), ["a", "b"], max_depth=1, min_gain=0.0)
    t2 = C.fit_tree(x, y, np.ones(len(y)), ["a", "b"], max_depth=2, min_gain=0.0)
    assert C.weighted_accuracy(y, C.predict_tree(t1, x), np.ones(len(y))) <= 0.5 + 1e-12
    assert C.weighted_accuracy(y, C.predict_tree(t2, x), np.ones(len(y))) == 1.0


def test_tree_unit_invariance():
    """Rescaling a feature (nm -> m) moves the threshold by the same factor, predictions unchanged."""
    rng = np.random.default_rng(2)
    x = rng.uniform(100, 3000, size=(400, 2))
    y = (x[:, 0] < 900) & (x[:, 1] > 1500) | (rng.random(400) < 0.05)
    w = rng.uniform(1, 50, 400)
    t = C.fit_tree(x, y, w, ["a", "b"], max_depth=3)
    x2 = x * np.array([1852.0, 1.0])
    t2 = C.fit_tree(x2, y, w, ["a", "b"], max_depth=3)
    assert (C.predict_tree(t, x) == C.predict_tree(t2, x2)).all()


def test_tree_min_leaf_weight_respected():
    rng = np.random.default_rng(3)
    x = rng.normal(size=(500, 2))
    y = rng.random(500) < 0.3
    w = rng.uniform(1, 10, 500)
    t = C.fit_tree(x, y, w, ["a", "b"], max_depth=3, min_leaf_weight=0.1 * w.sum(), min_gain=0.0)
    for leaf in C.leaves(t):
        assert leaf["leaf"]["weight"] >= 0.1 * w.sum() - 1e-9


def test_tree_no_redundant_splits_and_leaf_counts_conserved():
    """Property: no sibling leaves share a value (collapsed) and leaf weights sum to the total."""
    rng = np.random.default_rng(4)
    for _ in range(10):
        x = rng.normal(size=(200, 3))
        y = rng.random(200) < 0.2
        w = rng.uniform(1, 5, 200)
        t = C.fit_tree(x, y, w, list("abc"), max_depth=3, min_gain=0.0)
        assert sum(l["leaf"]["weight"] for l in C.leaves(t)) == pytest.approx(w.sum())
        assert sum(l["leaf"]["n"] for l in C.leaves(t)) == 200

        def check(n):
            if "leaf" in n:
                return
            if "leaf" in n["left"] and "leaf" in n["right"]:
                assert n["left"]["leaf"]["value"] != n["right"]["leaf"]["value"]
            check(n["left"]); check(n["right"])
        check(t)


def test_rules_from_tree_match_independent_interpreter():
    """tree_to_rules -> list of leaf conjunctions; interpreting them row by row equals predict_tree and
    equals the nested-dict walk.  Catches a wrong inequality direction in the exported rule."""
    rng = np.random.default_rng(5)
    x = rng.uniform(0, 10, size=(300, 3))
    y = (x[:, 0] < 4) | ((x[:, 1] > 6) & (x[:, 2] < 3))
    t = C.fit_tree(x, y, rng.uniform(1, 3, 300), ["f0", "f1", "f2"], max_depth=3)
    rules = C.tree_to_rules(t, ["f0", "f1", "f2"])
    for row in x:
        hit = [r for r in rules if all((row[c["feature_index"]] <= c["threshold"]) if c["op"] == "<="
                                       else (row[c["feature_index"]] > c["threshold"]) for c in r["if"])]
        assert len(hit) == 1
        assert hit[0]["then"] == predict_py(t, row)
    assert (np.array([predict_py(t, r) for r in x]) == C.predict_tree(t, x)).all()


# ── logistic ────────────────────────────────────────────────────────────────────────────────
def test_logistic_recovers_known_model_and_limit_on_features():
    rng = np.random.default_rng(6)
    x = rng.normal(size=(20000, 2))
    z = 0.5 + 2.0 * x[:, 0] - 1.0 * x[:, 1]
    y = rng.random(20000) < 1 / (1 + np.exp(-z))
    m = C.fit_logistic(x, y, np.ones(len(y)), ["a", "b"])
    assert m["intercept"] == pytest.approx(0.5, abs=0.1)
    assert m["coef"]["a"] == pytest.approx(2.0, abs=0.12)
    assert m["coef"]["b"] == pytest.approx(-1.0, abs=0.08)
    with pytest.raises(ValueError):
        C.fit_logistic(rng.normal(size=(50, 5)), y[:50], np.ones(50), list("abcde"))


def test_logistic_unit_invariance_and_weights():
    """Scaling a feature by 10 divides its raw coefficient by 10 and leaves predictions unchanged;
    weighting observations by 3 (replicating them) equals duplicating rows."""
    rng = np.random.default_rng(7)
    x = rng.normal(size=(3000, 2))
    y = rng.random(3000) < 1 / (1 + np.exp(-(1.0 * x[:, 0] + 0.5 * x[:, 1])))
    w = np.ones(3000)
    a = C.fit_logistic(x, y, w, ["a", "b"])
    b = C.fit_logistic(x * np.array([10.0, 1.0]), y, w, ["a", "b"])
    assert b["coef"]["a"] == pytest.approx(a["coef"]["a"] / 10, rel=1e-4)
    assert (C.predict_logistic(a, x) == C.predict_logistic(b, x * np.array([10.0, 1.0]))).all()
    xd = np.vstack([x, x[:500]]); yd = np.concatenate([y, y[:500]])
    wd = w.copy(); wd[:500] = 2.0
    c = C.fit_logistic(xd, yd, np.ones(len(yd)), ["a", "b"])
    d = C.fit_logistic(x, y, wd, ["a", "b"])
    assert d["coef"]["a"] == pytest.approx(c["coef"]["a"], rel=1e-3)


# ── folds ───────────────────────────────────────────────────────────────────────────────────
def test_folds_keep_reverse_markets_together_and_are_deterministic():
    """A->B and B->A are near-duplicates; if they straddled folds the out-of-sample accuracy would leak."""
    o = np.array(["AAA", "BBB", "CCC", "DDD"] * 50)
    d = np.array(["ZZZ", "AAA", "AAA", "CCC"] * 50)
    f = C.pair_folds(np.concatenate([o, d]), np.concatenate([d, o]), 5)
    n = len(o)
    assert (f[:n] == f[n:]).all()
    assert (f == C.pair_folds(np.concatenate([o, d]), np.concatenate([d, o]), 5)).all()
    assert set(f) <= set(range(5))


# ── conditions table / heatmap ──────────────────────────────────────────────────────────────
HAND = frame([
    #  pax  dist  ppd  detour endpoint     case  hsF  p2pF  hsP  p2pP
    (100.0, 300.0, 1.5, 1.2, "small-small", NS, 30.0, 10.0, 6.0, 2.0),
    (300.0, 400.0, 1.9, 1.1, "small-small", NS, 10.0, 20.0, 9.0, 3.0),
    (50.0, 3000.0, 20.0, 1.0, "large-large", NS, 8.0, 8.0, 4.0, 1.0),
    (999.0, 100.0, 1.0, 1.0, "hub-small", "identical_nonstop", 1.0, 1.0, 1.0, 1.0),
])


def test_conditions_table_hand_example():
    """Cell (distance 250-500, demand <2, small-small): two markets, hs fuel 30+10 = 40 vs p2p 10+20 = 30
    (ratio 4/3).  Market 1 has P2P lower (100 pax), market 2 HS lower (300 pax) -> P2P-win passenger share
    0.25.  Proxy: P2P lower in both -> 1.0.  The identical-routing market is not in the table."""
    t = C.conditions_table(HAND, dist_edges=[0, 250, 500, 1000, 1e9], dem_edges=[0, 2, 1e9],
                           detour_edges=[1, 1.5, 1e9])
    r = t[(t.distance_band == "250-500") & (t.demand_band == "<2") & (t.endpoint_class == "small-small")]
    assert len(r) == 1
    r = r.iloc[0]
    assert (r.n_markets, r.passengers) == (2, 400.0)
    assert r.fuel_hs == 40.0 and r.fuel_p2p == 30.0
    assert r.fuel_ratio == pytest.approx(4 / 3)
    assert r.fuel_p2p_win_pax_share == pytest.approx(0.25)
    assert r.proxy_p2p_win_pax_share == pytest.approx(1.0)
    assert t.passengers.sum() == 450.0          # the identical-routing market is not in the table
    assert t.n_markets.sum() == 3


def test_conditions_table_conserves_totals_property():
    rng = np.random.default_rng(8)
    n = 400
    d = frame([(float(rng.integers(10, 1000)), float(rng.uniform(50, 4000)), float(rng.uniform(1, 200)),
                float(rng.uniform(1, 2)), str(rng.choice(["small-small", "large-small", "large-large"])), NS,
                float(rng.uniform(1, 9)), float(rng.uniform(1, 9)), float(rng.uniform(1, 9)),
                float(rng.uniform(1, 9))) for _ in range(n)])
    t = C.conditions_table(d)
    assert t.n_markets.sum() == n
    assert t.passengers.sum() == pytest.approx(d.passengers.sum())
    assert t.fuel_hs.sum() == pytest.approx(d.hs_fuel_kg.sum())
    assert t.proxy_p2p.sum() == pytest.approx(d.p2p_proxy_NOx_R25.sum())


def _mesh_value(d, metric, di, dj, edges_d, edges_p):
    m = d[(d.distance_nm >= edges_d[di]) & (d.distance_nm < edges_d[di + 1]) &
          (d.passengers_per_day >= edges_p[dj]) & (d.passengers_per_day < edges_p[dj + 1])]
    return m[f"hs_{metric}"].sum() / m[f"p2p_{metric}"].sum(), len(m)


def test_heatmap_plots_the_data_not_a_rendering_of_it(tmp_path):
    """Truth test: every unmasked QuadMesh cell equals the independent ratio-of-sums of the markets in
    that distance x demand cell (as log2), masked cells have fewer than min_n markets, the axes carry the
    bin edges and the title says PROXY for the proxy panel."""
    rng = np.random.default_rng(9)
    rows = []
    for _ in range(600):
        rows.append((float(rng.integers(10, 500)), float(rng.uniform(1, 3999)), float(rng.uniform(1.0, 199.0)),
                     float(rng.uniform(1, 2)), "small-small", NS, float(rng.uniform(1, 9)), float(rng.uniform(1, 9)),
                     float(rng.uniform(1, 9)), float(rng.uniform(1, 9))))
    d = frame(rows)
    ed, ep = [0, 500, 1000, 2000, 4000], [0, 5, 20, 80, 200]
    fig = C.heatmap_figure({"observed": d, "responsive": d}, dist_edges=ed, dem_edges=ep, min_n=10)
    meshes = {c.get_gid(): c for ax in fig.axes for c in ax.collections if (c.get_gid() or "").startswith("heatmap:")}
    assert sorted(meshes) == ["heatmap:observed:fuel_kg", "heatmap:observed:proxy_NOx_R25",
                              "heatmap:responsive:fuel_kg", "heatmap:responsive:proxy_NOx_R25"]
    for gid, m in meshes.items():
        metric = gid.split(":")[2]
        arr = np.ma.masked_invalid(m.get_array()).reshape(4, 4)     # rows = demand, cols = distance
        for di in range(4):
            for dj in range(4):
                ratio, n = _mesh_value(d, metric, di, dj, ed, ep)
                if n < 10:
                    assert arr.mask[dj, di]
                else:
                    assert not arr.mask[dj, di]
                    assert arr[dj, di] == pytest.approx(math.log2(ratio), rel=1e-9)
    titles = " ".join(ax.get_title() for ax in fig.axes)
    assert "proxy" in titles.lower()
    assert "exposure" not in titles.lower() and "health" not in titles.lower()   # ADR 0013 wording
    for ax in fig.axes:
        if any((c.get_gid() or "").startswith("heatmap:") for c in ax.collections):
            assert ax.get_xlim() == (0.0, 4.0) and ax.get_ylim() == (0.0, 4.0)


def test_tradeoff_scatter_offsets_and_quadrant_labels_match_data():
    """Truth test: scatter offsets are (log2 fuel ratio, log2 proxy ratio) of the decision-set markets;
    the quadrant percentages in the text are the passenger shares of those markets."""
    rng = np.random.default_rng(10)
    rows = [(float(rng.integers(10, 500)), 500.0, 5.0, 1.1, "small-small", NS, float(rng.uniform(1, 9)),
             float(rng.uniform(1, 9)), float(rng.uniform(1, 9)), float(rng.uniform(1, 9))) for _ in range(120)]
    d = frame(rows)
    fig = C.tradeoff_figure({"observed": d})
    ax = fig.axes[0]
    off = ax.collections[0].get_offsets()
    exp = np.column_stack([np.log2(d.hs_fuel_kg / d.p2p_fuel_kg), np.log2(d.hs_proxy_NOx_R25 / d.p2p_proxy_NOx_R25)])
    assert np.allclose(np.asarray(off), exp, rtol=1e-12)
    q = C.quadrant_shares(d)
    txt = " ".join(t.get_text() for t in ax.texts)
    for key in ("both_p2p", "fuel_hs_proxy_p2p", "fuel_p2p_proxy_hs", "both_hs"):
        assert f"{100 * q[key]:.1f}%" in txt


def test_quadrant_shares_hand_example():
    q = C.quadrant_shares(HAND)
    # decision set = rows 0..2 (400+50 pax): row0 P2P lower on both (100), row1 HS lower on fuel, P2P on proxy
    # (300), row2 fuel tie (8 vs 8) -> excluded from the quadrants, proxy P2P
    assert q["n_markets"] == 2
    assert q["both_p2p"] == pytest.approx(100 / 400)
    assert q["fuel_hs_proxy_p2p"] == pytest.approx(300 / 400)
    assert q["fuel_p2p_proxy_hs"] == 0.0 and q["both_hs"] == 0.0


def test_figures_are_byte_deterministic(tmp_path):
    rng = np.random.default_rng(11)
    d = frame([(float(rng.integers(10, 500)), float(rng.uniform(1, 3999)), float(rng.uniform(1.0, 199.0)), 1.1,
                "small-small", NS, float(rng.uniform(1, 9)), float(rng.uniform(1, 9)), float(rng.uniform(1, 9)),
                float(rng.uniform(1, 9))) for _ in range(300)])
    for k in (1, 2):
        fig = C.heatmap_figure({"observed": d, "responsive": d})
        C.save_figure(fig, tmp_path / f"h{k}")
    assert (tmp_path / "h1.svg").read_bytes() == (tmp_path / "h2.svg").read_bytes()
    assert (tmp_path / "h1.png").read_bytes() == (tmp_path / "h2.png").read_bytes()
    assert b"<dc:date>" not in (tmp_path / "h1.svg").read_bytes()


# ── rule evaluation and hybrid JSON ─────────────────────────────────────────────────────────
def test_rule_report_hand_example():
    """Rule 'P2P nonstop iff distance <= 350' on HAND decision set (rows 0-1; row 2 is a fuel tie):
    fuel labels +1 (P2P lower, 100 pax), -1 (HS lower, 300 pax).  Prediction True,False -> both right."""
    d = HAND[HAND.routing_case == NS].iloc[:2]
    pred = (d.distance_nm <= 350).to_numpy()
    rep = C.rule_report(d, C.FUEL, pred)
    assert rep["accuracy_pax_weighted"] == 1.0
    assert rep["baseline_pax_weighted"] == pytest.approx(0.75)      # majority = HS lower, 300/400
    # attributed fuel under the rule: market 0 nonstop (P2P 10), market 1 connect (HS 10) = 20; oracle 20;
    # all-P2P 30, all-HS 40
    a = rep["attributed_total"]
    assert (a["rule"], a["oracle"], a["all_p2p"], a["all_hs"]) == (20.0, 20.0, 30.0, 40.0)
    # best pure structure 30; rule 20 reaches the oracle 20 -> captures all of the possible gain 10
    assert rep["oracle_gain_captured"] == 1.0
    rep2 = C.rule_report(d, C.FUEL, np.array([True, True]))      # all nonstop = the best pure structure
    assert rep2["oracle_gain_captured"] == 0.0
    rep3 = C.rule_report(d, C.FUEL, np.array([False, False]))    # all hub: 40, worse than best pure by 10 -> -1
    assert rep3["oracle_gain_captured"] == -1.0


def test_hybrid_json_roundtrip_and_independent_evaluation(tmp_path):
    rng = np.random.default_rng(12)
    n = 800
    dist = rng.uniform(100, 3500, n)
    ppd = np.exp(rng.uniform(0, 6, n))
    det = rng.uniform(1.0, 2.0, n)
    fuel_p2p = rng.uniform(1, 2, n)
    # HS wins fuel when the stage is long and demand is thin
    fuel_hs = np.where((dist > 2000) & (ppd < 30), fuel_p2p * 0.7, fuel_p2p * 1.4)
    d = frame([(float(rng.integers(10, 400)), dist[i], ppd[i], det[i], "small-small" if i % 3 else "large-large", NS,
                fuel_hs[i], fuel_p2p[i], 2.0, 1.0) for i in range(n)])
    res = C.analyse(d, C.FUEL, label="synthetic")
    path = tmp_path / "h.json"
    path.write_text(json.dumps(res["tree"]["passengers"]["rules_json"], sort_keys=True))
    spec = json.loads(path.read_text())
    X = C.features(d)
    assert (C.apply_rules_json(spec, d) == res["tree"]["passengers"]["pred"]).all()
    for i in range(0, n, 7):
        row = {k: float(X[k][i]) for k in spec["features"]}
        hit = [r for r in spec["leaves"] if all(
            (row[c["feature"]] <= c["threshold"]) if c["op"] == "<=" else (row[c["feature"]] > c["threshold"])
            for c in r["if"])]
        assert len(hit) == 1
        assert hit[0]["nonstop"] == bool(res["tree"]["passengers"]["pred"][i])
    assert res["tree"]["passengers"]["accuracy_pax_weighted"] > 0.95        # structure was planted
    assert spec["decision"] == "nonstop" or "nonstop" in spec["decision"]


def test_apply_rules_json_rejects_overlapping_or_gappy_specs():
    d = HAND
    bad_gap = {"features": ["distance_nm"], "leaves": [{"if": [{"feature": "distance_nm", "op": "<=", "threshold": 350.0}],
                                                        "nonstop": True}]}
    bad_overlap = {"features": ["distance_nm"], "leaves": [
        {"if": [{"feature": "distance_nm", "op": "<=", "threshold": 350.0}], "nonstop": True},
        {"if": [{"feature": "distance_nm", "op": "<=", "threshold": 5000.0}], "nonstop": False}]}
    for spec in (bad_gap, bad_overlap):
        with pytest.raises(ValueError):
            C.apply_rules_json(spec, d)
    with pytest.raises(ValueError):
        C.apply_rules_json({"features": ["nope"], "leaves": []}, d)


def test_heatmap_data_matches_mesh_and_totals():
    """The CSV behind the figure: cell totals equal an independent groupby, shown flag == (n >= min_n)."""
    rng = np.random.default_rng(13)
    d = frame([(float(rng.integers(10, 500)), float(rng.uniform(1, 3999)), float(rng.uniform(1.0, 199.0)), 1.1,
                "small-small", NS, float(rng.uniform(1, 9)), float(rng.uniform(1, 9)), float(rng.uniform(1, 9)),
                float(rng.uniform(1, 9))) for _ in range(500)])
    ed, ep = [0, 1000, 4000], [0, 20, 200]
    h = C.heatmap_data({"g": d}, dist_edges=ed, dem_edges=ep, min_n=5)
    f = h[h.metric == "fuel_kg"]
    assert f.n_markets.sum() == 500 and f.hs_total.sum() == pytest.approx(d.hs_fuel_kg.sum())
    assert (f.shown == (f.n_markets >= 5)).all()
    assert len(h) == 2 * 2 * 2
    c = f[(f.distance_band == "<1000") & (f.demand_band == "<20")].iloc[0]
    m = d[(d.distance_nm < 1000) & (d.passengers_per_day < 20)]
    assert c.ratio_hs_over_p2p == pytest.approx(m.hs_fuel_kg.sum() / m.p2p_fuel_kg.sum())


def test_variant_summary_hand_example_and_base_rule_transfer():
    """Decision set rows 0-1 of HAND (fuel: P2P lower 100 pax, HS lower 300 pax) and a rule 'nonstop iff
    distance <= 350' fitted elsewhere: it is right on both here (accuracy 1.0); a rule 'always nonstop' is right
    on 100 of 400.  Attributed HS/P2P fuel = (30+10)/(10+20)."""
    d = HAND[HAND.routing_case == NS].iloc[:2]
    spec_a = {"features": ["distance_nm"], "leaves": [
        {"if": [{"feature": "distance_nm", "op": "<=", "threshold": 350.0}], "nonstop": True},
        {"if": [{"feature": "distance_nm", "op": ">", "threshold": 350.0}], "nonstop": False}]}
    spec_b = {"features": ["distance_nm"], "leaves": [{"if": [], "nonstop": True}]}
    ra = C.variant_summary(d, C.FUEL, spec_a, label="x")
    rb = C.variant_summary(d, C.FUEL, spec_b, label="x")
    assert ra["base_rule_accuracy_pax_weighted"] == 1.0
    assert rb["base_rule_accuracy_pax_weighted"] == pytest.approx(0.25)
    assert ra["hs_over_p2p_attributed"] == pytest.approx(40 / 30)
    assert ra["p2p_lower_pax_share"] == pytest.approx(0.25)


def test_candidate_hybrids_planted_structure_and_two_axis_scoring():
    """Planted: hub-and-spoke is lower on fuel exactly when distance > 2000 and lower on the proxy NEVER.
    fuel_led must connect the long markets and no others; proxy_led and both_axes must connect nothing (the hub
    never helps the proxy).  fuel_led's proxy axis must be WORSE than all-nonstop by the hand-computed amount."""
    rng = np.random.default_rng(14)
    n = 900
    dist = rng.uniform(100, 3500, n)
    pf = rng.uniform(1.0, 2.0, n)
    hf = np.where(dist > 2000, 0.6 * pf, 1.5 * pf)
    pp = rng.uniform(1.0, 2.0, n)
    hp = 2.0 * pp
    pax = rng.integers(10, 400, n).astype(float)
    d = frame([(pax[i], dist[i], float(np.exp(rng.uniform(0, 5))), float(rng.uniform(1, 1.8)), "small-small", NS,
                hf[i], pf[i], hp[i], pp[i]) for i in range(n)])
    c = C.candidate_hybrids(d, gauge_label="synthetic")
    long_ = dist > 2000
    assert (c["fuel_led"]["pred"] == ~long_).all()
    assert c["proxy_led"]["pred"].all() and c["both_axes"]["pred"].all()
    f = c["fuel_led"]
    assert f["fuel"]["attributed"]["rule"] == pytest.approx(np.where(long_, hf, pf).sum())
    assert f["fuel"]["attributed"]["rule"] == pytest.approx(f["fuel"]["attributed"]["oracle"])
    assert f["fuel"]["oracle_gain_captured"] == pytest.approx(1.0)
    assert f["proxy"]["attributed"]["rule"] == pytest.approx(np.where(long_, hp, pp).sum())
    assert f["proxy"]["rule_vs_all_p2p"] == pytest.approx(np.where(long_, hp, pp).sum() / pp.sum() - 1.0)
    assert f["proxy"]["rule_vs_all_p2p"] > 0                   # the trade-off: fuel gained, proxy lost
    assert c["both_axes"]["rules_json"]["metric"].startswith("fuel_kg AND")


def test_strip_arrays_gives_strict_json():
    """NaN/inf -> null, numpy scalars -> python, arrays under 'pred' dropped: json.dumps(allow_nan=False) works."""
    res = {"a": np.float64(1.5), "b": float("nan"), "c": [np.int64(3), float("inf")], "pred": np.array([True]),
           "d": {"tree_raw": {"x": 1}, "e": np.bool_(True)}}
    out = C.strip_arrays(res)
    assert json.loads(json.dumps(out, allow_nan=False)) == {"a": 1.5, "b": None, "c": [3, None], "d": {"e": True}}


def test_transfer_report_hand_example():
    """Decision set rows 0,1 (rows with distance 300/400): rule 'connect iff distance > 350'.
    fuel: market0 nonstop p2p 10, market1 connect hs 10 -> rule 20 vs all-p2p 30 -> -1/3; all-hs 40 -> +1/3.
    proxy: market0 p2p 2, market1 hs 9 -> 11 vs all-p2p 2+3 = 5 -> +1.2."""
    d = HAND[HAND.routing_case == NS].iloc[:2]
    spec = {"features": ["distance_nm"], "leaves": [
        {"if": [{"feature": "distance_nm", "op": "<=", "threshold": 350.0}], "nonstop": True},
        {"if": [{"feature": "distance_nm", "op": ">", "threshold": 350.0}], "nonstop": False}]}
    r = C.transfer_report(d, spec)
    assert r["fuel"]["rule_vs_all_p2p"] == pytest.approx(-1 / 3)
    assert r["fuel"]["all_hs_vs_all_p2p"] == pytest.approx(1 / 3)
    assert r["proxy"]["rule_vs_all_p2p"] == pytest.approx(1.2)
    assert r["connect_pax_share"] == pytest.approx(300 / 400)


def test_rules_are_simplified_without_changing_the_partition():
    """A depth-3 tree may split one feature twice on a path; the exported leaf keeps only the tightest bounds
    (at most one '<=' and one '>' per feature) and still selects exactly the rows the tree sends there."""
    rng = np.random.default_rng(15)
    x = rng.uniform(0, 100, size=(2000, 1))
    y = ((x[:, 0] > 20) & (x[:, 0] <= 40)) | (x[:, 0] > 70)
    t = C.fit_tree(x, y, np.ones(2000), ["f"], max_depth=3, min_gain=0.0)
    rules = C.tree_to_rules(t, ["f"])
    assert any(len(r["if"]) == 2 for r in rules)
    for r in rules:
        ops = [c["op"] for c in r["if"]]
        assert len(ops) == len(set(ops))
    for row in x:
        hit = [r for r in rules if all((row[0] <= c["threshold"]) if c["op"] == "<=" else (row[0] > c["threshold"]) for c in r["if"])]
        assert len(hit) == 1 and hit[0]["then"] == predict_py(t, row)


def test_predict_tree_threshold_belongs_to_the_left():
    """Convention 'left = value <= threshold': a point exactly on the threshold goes left.  Catches '<'."""
    t = C.fit_tree(np.arange(1.0, 11.0).reshape(-1, 1), np.arange(1.0, 11.0) <= 4, np.ones(10), ["x"], max_depth=1)
    assert t["threshold"] == 4.5
    assert C.predict_tree(t, np.array([[4.5], [4.4999], [4.5001]])).tolist() == [True, True, False]


def test_heatmap_bin_edges_are_lower_inclusive():
    """A market with distance exactly 1000 and demand exactly 20 is in the cell [1000, 4000) x [20, 200), as
    documented and as the table/figure say.  Catches an off-by-one-edge cell assignment."""
    base = (100.0, 1000.0, 20.0, 1.1, "small-small", NS)
    d = frame([base + (4.0, 2.0, 1.0, 1.0)] * 3 + [(100.0, 999.9, 19.9, 1.1, "small-small", NS, 9.0, 1.0, 1.0, 1.0)] * 3)
    ed, ep = [0, 1000, 4000], [0, 20, 200]
    h = C.heatmap_data({"g": d}, dist_edges=ed, dem_edges=ep, min_n=1)
    f = h[h.metric == "fuel_kg"].set_index(["distance_band", "demand_band"])
    assert f.loc[("1000-4000", "20-200"), "n_markets"] == 3 and f.loc[("1000-4000", "20-200"), "ratio_hs_over_p2p"] == 2.0
    assert f.loc[("<1000", "<20"), "n_markets"] == 3 and f.loc[("<1000", "<20"), "ratio_hs_over_p2p"] == 9.0
    t = C.conditions_table(d, dist_edges=ed, dem_edges=ep)
    assert t[(t.distance_band == "1000-4000") & (t.demand_band == "20-200")].n_markets.iloc[0] == 3


# ── committed outputs vs the committed market tables (truth tests on the real data) ─────────────────────────
DATA = REPO / "data"


@pytest.fixture(scope="module")
def real_tables():
    return {g: pd.read_csv(DATA / "market" / f"national-2019Q1-{g}" / "market_table.csv.gz")
            for g in ("observed", "responsive")}


def test_committed_heatmap_csv_matches_the_market_tables(real_tables):
    """Every cell of data/conditions/heatmap_data.csv equals an independent groupby of the committed market table."""
    h = pd.read_csv(DATA / "conditions" / "heatmap_data.csv")
    for g, d in real_tables.items():
        s = d[d.routing_case == NS]
        for metric in ("fuel_kg", "proxy_NOx_R25"):
            sub = h[(h.gauge == g) & (h.metric == metric)]
            assert sub.n_markets.sum() == len(s)
            assert sub.passengers.sum() == pytest.approx(s.passengers.sum())
            assert sub.hs_total.sum() == pytest.approx(s[f"hs_{metric}"].sum(), rel=1e-6)
            assert sub.p2p_total.sum() == pytest.approx(s[f"p2p_{metric}"].sum(), rel=1e-6)
            shown = sub[sub.shown]
            assert shown.ratio_hs_over_p2p.to_numpy() == pytest.approx((shown.hs_total / shown.p2p_total).to_numpy(), rel=1e-6)


def test_committed_hybrid_jsons_partition_and_reproduce_their_stated_scores(real_tables):
    """Each hybrid JSON partitions the decision set, and re-scoring it on the table reproduces the totals it states."""
    for f in sorted((DATA / "conditions" / "hybrid_rules").glob("*_*.json")):
        spec = json.loads(f.read_text())
        d = real_tables[spec["gauge"]]
        r = C.transfer_report(d, spec)
        st = spec["scores_on_fit_data"]
        assert r["connect_pax_share"] == pytest.approx(st["connect_pax_share"], rel=1e-9, abs=1e-12)
        assert r["fuel"]["rule_vs_all_p2p"] == pytest.approx(st["fuel"]["rule_vs_all_p2p"], rel=1e-9, abs=1e-12)
        assert r["proxy"]["rule_vs_all_p2p"] == pytest.approx(st["proxy"]["rule_vs_all_p2p"], rel=1e-9, abs=1e-12)
        assert spec["decision"] and "proxy" in spec["label_note"].lower() or spec["metric"] == "fuel_kg"
        assert "exposure" not in spec["label_note"].lower().replace("not exposure", "")


def test_committed_json_is_strict_and_proxy_labelled():
    for f in (DATA / "conditions").rglob("*.json"):
        json.loads(f.read_text(), parse_constant=lambda c: (_ for _ in ()).throw(ValueError(f"{f}: {c}")))
    s = json.loads((DATA / "conditions" / "rules_summary.json").read_text())
    assert "not exposure" in s["label"] and "not health burden" in s["label"]
