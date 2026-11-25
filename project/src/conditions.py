"""
conditions.py - where does each network structure win at market level (NW-61, ADR 0014).

Input: a market table (market.py, NW-59), one row per directed OD pair with the fuel and the interim
exposure PROXY (ADR 0013) attributed to the market under hub-and-spoke (hs_) and constructed
point-to-point (p2p_).  Output: a conditions table, deterministic figures, interpretable rules and a
machine-readable hybrid-rule JSON for NW-62.

Words that matter
-----------------
* DECISION SET: markets routed nonstop by point-to-point and through a hub by hub-and-spoke
  (routing_case 'p2p_nonstop_hs_connecting').  Only there can a hybrid choose between the two.  In
  the other routing cases both structures fly the same airports and the values differ only through
  leg loads (shared legs), which a market-level rule cannot change.
* LABEL on a metric: y = True when point-to-point is lower ("nonstop wins"), False when hub-and-spoke is
  lower.  A relative difference <= TIE_RTOL is a tie and is excluded from fitting (and counted).
* Metrics: fuel (flight fuel_kg, CO2-proportional) and the PROXY (NOx kg near the ground, LTO + taxi/idle/APU,
  times persons within R km of the airports, ADR 0013).  The proxy is not exposure and not health burden.
* Attribution is AVERAGE cost per passenger on each leg (non-unique on shared legs, ADR 0014).  NW-59's
  average-vs-marginal check found, under the responsive gauge, a median error of 3-13 % and a maximum of
  about 50 % per market relative to a whole-pipeline rerun without the market.  Boundaries fitted here
  inherit that error, so every rule is a CANDIDATE for the full-pipeline hybrid run (NW-62), not a result.

Rules are interpretable by construction: a passenger-weighted CART tree of depth <= 3 and a logistic model on
<= 4 features.  Accuracy is passenger-weighted and always printed next to the majority-class baseline.
No scikit-learn: the fitters are short, deterministic and independently tested.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import math
import os
import pathlib
import sys
import zlib
from dataclasses import dataclass
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

import matplotlib

matplotlib.use("Agg")  # before pyplot
import matplotlib.pyplot as plt  # noqa: E402

NS = "p2p_nonstop_hs_connecting"
TIE_RTOL = 1e-6
MAX_DEPTH = 3
MAX_LOGISTIC_FEATURES = 4
DEFAULT_DIST_EDGES = (0.0, 250.0, 500.0, 750.0, 1000.0, 1500.0, 2000.0, 3000.0, 1e9)
DEFAULT_DEM_EDGES = (0.0, 2.0, 4.0, 8.0, 16.0, 32.0, 64.0, 1e9)
DEFAULT_DETOUR_EDGES = (0.0, 1.1, 1.25, 1.5, 2.0, 1e9)
FEATURE_NAMES = ("distance_nm", "passengers_per_day", "hs_detour", "n_small_endpoints")
LOGISTIC_TRANSFORM = {"distance_nm": "log", "passengers_per_day": "log", "hs_detour": "log",
                      "n_small_endpoints": "identity"}


# ═══════════════════════════════════════════════════════════════════════════
# metrics, labels, accuracy
# ═══════════════════════════════════════════════════════════════════════════
@dataclass(frozen=True)
class Metric:
    key: str          # table suffix: hs_<key> / p2p_<key>
    label: str
    is_proxy: bool = False


FUEL = Metric("fuel_kg", "fuel")


def proxy_metric(radius_km: int = 25, species: str = "NOx") -> Metric:
    return Metric(f"proxy_{species}_R{radius_km}", f"{species} population-proximity proxy, R={radius_km} km", True)


def labels(hs: np.ndarray, p2p: np.ndarray, rtol: float = TIE_RTOL) -> np.ndarray:
    """+1 where point-to-point is lower, -1 where hub-and-spoke is lower, 0 on a tie (|hs-p2p| <= rtol max)."""
    hs = np.asarray(hs, float)
    p2p = np.asarray(p2p, float)
    if hs.shape != p2p.shape:
        raise ValueError("hs and p2p must have the same shape")
    if not (np.isfinite(hs).all() and np.isfinite(p2p).all()):
        raise ValueError("labels: non-finite values")
    if (hs < 0).any() or (p2p < 0).any():
        raise ValueError("labels: negative fuel/proxy values")
    tie = np.abs(hs - p2p) <= rtol * np.maximum(hs, p2p)
    out = np.where(p2p < hs, 1, -1)
    out[tie] = 0
    return out.astype(int)


def _check_weights(w: np.ndarray) -> np.ndarray:
    w = np.asarray(w, float)
    if not np.isfinite(w).all() or (w < 0).any() or w.sum() <= 0:
        raise ValueError("weights must be finite, non-negative and not all zero")
    return w


def weighted_accuracy(y: np.ndarray, pred: np.ndarray, w: np.ndarray) -> float:
    w = _check_weights(w)
    y = np.asarray(y, bool)
    pred = np.asarray(pred, bool)
    return float(w[y == pred].sum() / w.sum())


# ═══════════════════════════════════════════════════════════════════════════
# features
# ═══════════════════════════════════════════════════════════════════════════
def decision_set(d: pd.DataFrame) -> pd.DataFrame:
    return d[d["routing_case"] == NS]


def features(d: pd.DataFrame) -> Dict[str, np.ndarray]:
    """The four market characteristics of ADR 0014 as numbers (endpoint class -> number of small endpoints)."""
    ep = d["endpoint_class"].astype(str)
    return {
        "distance_nm": d["distance_nm"].to_numpy(float),
        "passengers_per_day": d["passengers_per_day"].to_numpy(float),
        "hs_detour": d["hs_detour"].to_numpy(float),
        "n_small_endpoints": ep.str.count("small").to_numpy(float),
    }


def _matrix(d: pd.DataFrame, names: Sequence[str] = FEATURE_NAMES) -> np.ndarray:
    f = features(d)
    return np.column_stack([f[n] for n in names])


# ═══════════════════════════════════════════════════════════════════════════
# CART (weighted Gini)
# ═══════════════════════════════════════════════════════════════════════════
def _leaf(y: np.ndarray, w: np.ndarray) -> Dict:
    wt = float(w[y].sum())
    wa = float(w.sum())
    return {"leaf": {"value": bool(wt > 0.5 * wa), "weight": wa, "weight_true": wt, "n": int(len(y))}}


def _gini_w(wt: np.ndarray, wa: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        p = np.where(wa > 0, wt / wa, 0.0)
    return 2.0 * p * (1.0 - p)


def _best_split(x: np.ndarray, y: np.ndarray, w: np.ndarray, min_leaf_weight: float):
    """(weighted impurity decrease per unit weight, feature, threshold) or None."""
    total = w.sum()
    parent = _gini_w(np.array([w[y].sum()]), np.array([total]))[0]
    best = None
    for j in range(x.shape[1]):
        order = np.argsort(x[:, j], kind="mergesort")
        xs, ys, ws = x[order, j], y[order], w[order]
        cw = np.cumsum(ws)
        ct = np.cumsum(ws * ys)
        valid = xs[:-1] < xs[1:]
        if not valid.any():
            continue
        wl, tl = cw[:-1], ct[:-1]
        wr, tr = total - wl, ct[-1] - tl
        ok = valid & (wl >= min_leaf_weight) & (wr >= min_leaf_weight)
        if not ok.any():
            continue
        imp = (wl * _gini_w(tl, wl) + wr * _gini_w(tr, wr)) / total
        imp = np.where(ok, imp, np.inf)
        i = int(np.argmin(imp))                      # first minimum: deterministic tie-break
        gain = parent - imp[i]
        if best is None or gain > best[0] + 1e-15:
            best = (float(gain), j, 0.5 * (float(xs[i]) + float(xs[i + 1])))
    return best


def fit_tree(x: np.ndarray, y: np.ndarray, w: np.ndarray, names: Sequence[str], *, max_depth: int = MAX_DEPTH,
             min_leaf_weight: float = 0.0, min_gain: float = 1e-6) -> Dict:
    """Weighted CART, left = value <= threshold, thresholds at midpoints of neighbouring distinct values.

    Stops at max_depth, at pure nodes, when no split leaves min_leaf_weight on both sides or when the best
    impurity decrease is below min_gain (an absolute decrease of the weighted Gini; 0 allows a zero-gain
    split, needed for XOR-like structure).  Sibling leaves with the same value are collapsed.
    """
    if not (isinstance(max_depth, int) and 1 <= max_depth <= MAX_DEPTH):
        raise ValueError(f"max_depth must be an integer in 1..{MAX_DEPTH} (interpretable rules only)")
    x = np.asarray(x, float)
    y = np.asarray(y, bool)
    w = _check_weights(w)
    if x.ndim != 2 or x.shape[0] != len(y) or len(w) != len(y) or x.shape[1] != len(names):
        raise ValueError("shape mismatch between x, y, w and names")
    if not np.isfinite(x).all():
        raise ValueError("non-finite features")
    names = list(names)

    def grow(idx: np.ndarray, depth: int) -> Dict:
        yy, ww = y[idx], w[idx]
        node = _leaf(yy, ww)
        if depth >= max_depth or yy.all() or (~yy).all():
            return node
        sp = _best_split(x[idx], yy, ww, min_leaf_weight)
        if sp is None or sp[0] < min_gain:
            return node
        _, j, thr = sp
        left = idx[x[idx, j] <= thr]
        right = idx[x[idx, j] > thr]
        L, R = grow(left, depth + 1), grow(right, depth + 1)
        if "leaf" in L and "leaf" in R and L["leaf"]["value"] == R["leaf"]["value"]:
            return node
        return {"feature": j, "feature_name": names[j], "threshold": thr, "left": L, "right": R,
                "weight": float(ww.sum()), "n": int(len(idx))}

    return grow(np.arange(len(y)), 0)


def tree_depth(t: Dict) -> int:
    return 0 if "leaf" in t else 1 + max(tree_depth(t["left"]), tree_depth(t["right"]))


def leaves(t: Dict) -> List[Dict]:
    return [t] if "leaf" in t else leaves(t["left"]) + leaves(t["right"])


def predict_tree(t: Dict, x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, float)
    out = np.zeros(len(x), bool)

    def go(node, idx):
        if "leaf" in node:
            out[idx] = node["leaf"]["value"]
            return
        m = x[idx, node["feature"]] <= node["threshold"]
        go(node["left"], idx[m])
        go(node["right"], idx[~m])

    go(t, np.arange(len(x)))
    return out


def _simplify(conds: Sequence[Dict]) -> List[Dict]:
    """Merge repeated conditions on one feature: keep the tightest '<=' (smallest) and the tightest '>' (largest).
    The set of rows satisfying the conjunction is unchanged."""
    best: Dict[Tuple[int, str], Dict] = {}
    order: List[Tuple[int, str]] = []
    for c in conds:
        k = (c["feature_index"], c["op"])
        if k not in best:
            best[k] = c
            order.append(k)
        elif (c["op"] == "<=" and c["threshold"] < best[k]["threshold"]) or \
             (c["op"] == ">" and c["threshold"] > best[k]["threshold"]):
            best[k] = c
    return [best[k] for k in order]


def tree_to_rules(t: Dict, names: Sequence[str]) -> List[Dict]:
    """One entry per leaf: the (simplified) conjunction of conditions (feature, op, threshold) and the leaf value."""
    out: List[Dict] = []

    def go(node, conds):
        if "leaf" in node:
            lf = node["leaf"]
            out.append({"if": _simplify(conds), "then": lf["value"], "weight": lf["weight"], "n": lf["n"],
                        "weight_true": lf["weight_true"]})
            return
        j, thr = node["feature"], node["threshold"]
        go(node["left"], conds + [{"feature": names[j], "feature_index": j, "op": "<=", "threshold": thr}])
        go(node["right"], conds + [{"feature": names[j], "feature_index": j, "op": ">", "threshold": thr}])

    go(t, [])
    return out


def tree_text(t: Dict, names: Sequence[str], *, true_word: str = "nonstop", false_word: str = "connect via hub") -> str:
    lines: List[str] = []

    def go(node, ind):
        pad = "  " * ind
        if "leaf" in node:
            lf = node["leaf"]
            share = lf["weight_true"] / lf["weight"] if lf["weight"] else float("nan")
            lines.append(f"{pad}-> {true_word if lf['value'] else false_word}"
                         f"   (n={lf['n']}, {100 * share:.1f}% of passengers here have nonstop lower)")
            return
        lines.append(f"{pad}if {names[node['feature']]} <= {node['threshold']:.4g}:")
        go(node["left"], ind + 1)
        lines.append(f"{pad}else:")
        go(node["right"], ind + 1)

    go(t, 0)
    return "\n".join(lines)


# ═══════════════════════════════════════════════════════════════════════════
# logistic (IRLS, standardised, tiny ridge)
# ═══════════════════════════════════════════════════════════════════════════
def fit_logistic(x: np.ndarray, y: np.ndarray, w: np.ndarray, names: Sequence[str], *, ridge: float = 1e-4,
                 max_iter: int = 100) -> Dict:
    """Weighted logistic regression of y (True = nonstop lower) on at most 4 features.

    Features are standardised for the fit, so the result is invariant to feature units; coefficients are
    reported for the RAW features ('coef', 'intercept') and the standardised ones ('coef_std').
    """
    x = np.asarray(x, float)
    y = np.asarray(y, bool).astype(float)
    w = _check_weights(w)
    names = list(names)
    if len(names) > MAX_LOGISTIC_FEATURES:
        raise ValueError(f"at most {MAX_LOGISTIC_FEATURES} features (interpretable rules only), got {len(names)}")
    if x.ndim != 2 or x.shape[1] != len(names) or x.shape[0] != len(y) or len(w) != len(y):
        raise ValueError("shape mismatch between x, y, w and names")
    w = w * len(w) / w.sum()
    mu = (w[:, None] * x).sum(0) / w.sum()
    sd = np.sqrt((w[:, None] * (x - mu) ** 2).sum(0) / w.sum())
    sd = np.where(sd > 0, sd, 1.0)
    z = np.column_stack([np.ones(len(y)), (x - mu) / sd])
    beta = np.zeros(z.shape[1])
    pen = np.eye(z.shape[1]) * ridge
    pen[0, 0] = 0.0
    for _ in range(max_iter):
        eta = np.clip(z @ beta, -30, 30)
        p = 1.0 / (1.0 + np.exp(-eta))
        g = z.T @ (w * (y - p)) - pen @ beta
        H = (z * (w * p * (1 - p))[:, None]).T @ z + pen
        step = np.linalg.solve(H + 1e-12 * np.eye(len(beta)), g)
        beta = beta + step
        if np.max(np.abs(step)) < 1e-10:
            break
    coef = beta[1:] / sd
    intercept = beta[0] - float((beta[1:] * mu / sd).sum())
    return {"features": names, "intercept": float(intercept), "coef": {n: float(c) for n, c in zip(names, coef)},
            "coef_std": {n: float(c) for n, c in zip(names, beta[1:])}}


def predict_logistic_proba(m: Dict, x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, float)
    eta = m["intercept"] + sum(m["coef"][n] * x[:, i] for i, n in enumerate(m["features"]))
    return 1.0 / (1.0 + np.exp(-np.clip(eta, -30, 30)))


def predict_logistic(m: Dict, x: np.ndarray) -> np.ndarray:
    return predict_logistic_proba(m, x) >= 0.5


# ═══════════════════════════════════════════════════════════════════════════
# folds
# ═══════════════════════════════════════════════════════════════════════════
def pair_folds(origin: Sequence[str], dest: Sequence[str], k: int = 5, seed: int = 0) -> np.ndarray:
    """Fold per row; a market and its reverse (A->B, B->A) always share a fold (they are near-duplicates)."""
    keys = np.array([a + "|" + b if a <= b else b + "|" + a for a, b in zip(origin, dest)])
    uniq = np.array(sorted(set(keys)))
    perm = np.random.default_rng(seed).permutation(len(uniq))
    fold_of = {u: int(perm[i] % k) for i, u in enumerate(uniq)}
    return np.array([fold_of[s] for s in keys], int)


# ═══════════════════════════════════════════════════════════════════════════
# conditions table, quadrant shares
# ═══════════════════════════════════════════════════════════════════════════
def _fmt_edge(x: float) -> str:
    return f"{x:g}"


def band_labels(edges: Sequence[float]) -> List[str]:
    out = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        if lo <= 0:
            out.append(f"<{_fmt_edge(hi)}")
        elif hi >= 1e8:
            out.append(f">={_fmt_edge(lo)}")
        else:
            out.append(f"{_fmt_edge(lo)}-{_fmt_edge(hi)}")
    return out


def _band(values: np.ndarray, edges: Sequence[float]) -> pd.Categorical:
    labs = band_labels(edges)
    return pd.Categorical.from_codes(
        np.where((values >= edges[0]) & (values < edges[-1]), np.digitize(values, edges[1:-1], right=False), -1),
        categories=labs)


def _pair(d: pd.DataFrame, m: Metric) -> Tuple[np.ndarray, np.ndarray]:
    return d[f"hs_{m.key}"].to_numpy(float), d[f"p2p_{m.key}"].to_numpy(float)


def conditions_table(d: pd.DataFrame, *, dist_edges: Sequence[float] = DEFAULT_DIST_EDGES,
                     dem_edges: Sequence[float] = DEFAULT_DEM_EDGES, detour_edges: Sequence[float] = DEFAULT_DETOUR_EDGES,
                     proxy: Metric = proxy_metric(25)) -> pd.DataFrame:
    """Decision-set markets grouped by stage length x demand per day x hub detour x endpoint class."""
    s = decision_set(d).copy()
    s["distance_band"] = _band(s["distance_nm"].to_numpy(float), dist_edges)
    s["demand_band"] = _band(s["passengers_per_day"].to_numpy(float), dem_edges)
    s["detour_band"] = _band(s["hs_detour"].to_numpy(float), detour_edges)
    for tag, m in (("fuel", FUEL), ("proxy", proxy)):
        hs, p2 = _pair(s, m)
        s[f"{tag}_hs"], s[f"{tag}_p2p"] = hs, p2
        lab = labels(hs, p2)
        s[f"{tag}_p2p_pax"] = np.where(lab == 1, s["passengers"], 0.0)
        s[f"{tag}_nontie_pax"] = np.where(lab != 0, s["passengers"], 0.0)
    keys = ["distance_band", "demand_band", "detour_band", "endpoint_class"]
    g = s.groupby(keys, observed=True)
    t = g.agg(n_markets=("passengers", "size"), passengers=("passengers", "sum"),
              fuel_hs=("fuel_hs", "sum"), fuel_p2p=("fuel_p2p", "sum"),
              fuel_p2p_pax=("fuel_p2p_pax", "sum"), fuel_nontie_pax=("fuel_nontie_pax", "sum"),
              proxy_hs=("proxy_hs", "sum"), proxy_p2p=("proxy_p2p", "sum"),
              proxy_p2p_pax=("proxy_p2p_pax", "sum"), proxy_nontie_pax=("proxy_nontie_pax", "sum")).reset_index()
    with np.errstate(divide="ignore", invalid="ignore"):
        t["fuel_ratio"] = t.fuel_hs / t.fuel_p2p
        t["proxy_ratio"] = t.proxy_hs / t.proxy_p2p
        t["fuel_p2p_win_pax_share"] = t.fuel_p2p_pax / t.fuel_nontie_pax
        t["proxy_p2p_win_pax_share"] = t.proxy_p2p_pax / t.proxy_nontie_pax
    t = t.drop(columns=["fuel_p2p_pax", "fuel_nontie_pax", "proxy_p2p_pax", "proxy_nontie_pax"])
    t["distance_band"] = t["distance_band"].astype(str)
    t["demand_band"] = t["demand_band"].astype(str)
    t["detour_band"] = t["detour_band"].astype(str)
    order = {k: {b: i for i, b in enumerate(band_labels(e))}
             for k, e in (("distance_band", dist_edges), ("demand_band", dem_edges), ("detour_band", detour_edges))}
    t = t.assign(_a=t.distance_band.map(order["distance_band"]), _b=t.demand_band.map(order["demand_band"]),
                 _c=t.detour_band.map(order["detour_band"])).sort_values(
        ["_a", "_b", "_c", "endpoint_class"]).drop(columns=["_a", "_b", "_c"]).reset_index(drop=True)
    return t


def quadrant_shares(d: pd.DataFrame, proxy: Metric = proxy_metric(25)) -> Dict[str, float]:
    """Passenger shares of decision-set markets by which structure is lower on fuel and on the proxy.
    Markets tied on either metric are excluded (and counted in 'n_tied')."""
    s = decision_set(d)
    lf = labels(*_pair(s, FUEL))
    lp = labels(*_pair(s, proxy))
    ok = (lf != 0) & (lp != 0)
    w = s["passengers"].to_numpy(float)[ok]
    lf, lp = lf[ok], lp[ok]
    tot = w.sum()

    def share(a, b):
        return float(w[(lf == a) & (lp == b)].sum() / tot) if tot > 0 else float("nan")

    return {"both_p2p": share(1, 1), "fuel_hs_proxy_p2p": share(-1, 1), "fuel_p2p_proxy_hs": share(1, -1),
            "both_hs": share(-1, -1), "n_markets": int(ok.sum()), "n_tied": int((~ok).sum()), "passengers": float(tot)}


# ═══════════════════════════════════════════════════════════════════════════
# rules: report, analysis, hybrid JSON
# ═══════════════════════════════════════════════════════════════════════════
def rule_report(d: pd.DataFrame, metric: Metric, pred: np.ndarray) -> Dict:
    """Passenger-weighted accuracy of 'nonstop iff pred' against the market's lower-metric structure, with
    the majority-class baseline, minority-class precision/recall and the attributed totals (attribution is
    average cost per passenger, ADR 0014; NOT a network rerun)."""
    hs, p2 = _pair(d, metric)
    lab = labels(hs, p2)
    pred = np.asarray(pred, bool)
    w = d["passengers"].to_numpy(float)
    ok = lab != 0
    y = lab[ok] == 1
    wo, po = w[ok], pred[ok]
    acc = weighted_accuracy(y, po, wo)
    wt = wo[y].sum() / wo.sum()
    base_true = wt >= 0.5
    base = float(max(wt, 1 - wt))
    # minority class = the structure that wins less often (hub-and-spoke in practice)
    min_is_true = not base_true
    pm = po == min_is_true
    ym = y == min_is_true
    tp = wo[pm & ym].sum()
    prec = float(tp / wo[pm].sum()) if wo[pm].sum() > 0 else float("nan")
    rec = float(tp / wo[ym].sum()) if wo[ym].sum() > 0 else float("nan")
    rule_tot = float(np.where(pred, p2, hs).sum())
    oracle_tot = float(np.minimum(hs, p2).sum())
    best_pure = float(min(p2.sum(), hs.sum()))
    gain = (best_pure - rule_tot) / (best_pure - oracle_tot) if best_pure - oracle_tot > 0 else float("nan")
    return {"oracle_gain_captured": float(gain),"n_markets": int(len(d)), "n_tied": int((~ok).sum()), "passengers": float(w.sum()),
            "accuracy_pax_weighted": acc, "baseline_pax_weighted": base,
            "baseline_rule": "nonstop everywhere" if base_true else "connect everywhere",
            "accuracy_market_count": float((y == po).mean()),
            "minority_class": "nonstop wins" if min_is_true else "hub-and-spoke wins",
            "minority_pax_share": float(wo[ym].sum() / wo.sum()),
            "minority_precision": prec, "minority_recall": rec,
            "attributed_total": {"rule": rule_tot, "oracle": oracle_tot,
                                 "all_p2p": float(p2.sum()), "all_hs": float(hs.sum())}}


def _drop_nonfinite(d: pd.DataFrame, metric: Metric) -> pd.DataFrame:
    hs, p2 = _pair(d, metric)
    return d[np.isfinite(hs) & np.isfinite(p2)]


WEIGHTINGS = ("passengers", "stake", "markets")


def _weights(d: pd.DataFrame, metric: Metric, how: str) -> np.ndarray:
    if how == "passengers":
        return d["passengers"].to_numpy(float)
    if how == "markets":                      # every market counts once (count-weighted)
        return np.ones(len(d))
    if how == "stake":                        # |difference in the metric| = what a wrong call costs
        hs, p2 = _pair(d, metric)
        return np.abs(hs - p2)
    raise ValueError(how)


def _rules_json(t: Dict, names: Sequence[str], *, metric: Metric, gauge_label: str, weighting: str) -> Dict:
    rules = tree_to_rules(t, names)
    return {
        "kind": "market-level hybrid rule candidate (NW-61, ADR 0014)",
        "decision": "nonstop: route the market point-to-point nonstop when a leaf says nonstop=true; "
                    "otherwise connect it through its hub-and-spoke routing",
        "applies_to": f"markets with routing_case == '{NS}' (nonstop in point-to-point, via hub in hub-and-spoke); "
                      "every other market keeps its routing",
        "metric": metric.key, "metric_label": metric.label,
        "is_proxy": metric.is_proxy, "label_note": ("PROXY (ADR 0013): near-ground NOx x population within R km; "
                                                  "not exposure, not health burden") if metric.is_proxy else
        "fuel burn (flight phase), CO2-proportional",
        "gauge": gauge_label, "fit_weighting": weighting,
        "features": list(names),
        "feature_definitions": {"distance_nm": "great-circle stage length, nm",
                                "passengers_per_day": "market Q1 2019 passengers / 90",
                                "hs_detour": "hub-and-spoke path length / great-circle distance (>= 1)",
                                "n_small_endpoints": "number of the two endpoints that are 'small' airports "
                                                     "(not a 2019 hub, under 0.25 % of originating passengers)"},
        "inequalities": "'<=' sends a market left; '>' sends it right; all conditions in 'if' must hold",
        "leaves": [{"if": [{"feature": c["feature"], "op": c["op"], "threshold": c["threshold"]} for c in r["if"]],
                    "nonstop": bool(r["then"]), "n_markets": r["n"], "weight": r["weight"],
                    "weight_nonstop_lower": r["weight_true"]} for r in rules],
        "caveat": "fitted to average-cost attribution (ADR 0014); median 3-13 % (max about 50 %) per-market error "
                  "vs marginal under the responsive gauge (NW-59). Evaluate with the full pipeline (NW-62)."}


def analyse(d: pd.DataFrame, metric: Metric, *, label: str = "", folds: int = 5, min_leaf_frac: float = 0.005,
            seed: int = 0) -> Dict:
    """Fit and score interpretable rules for one metric on the decision set of a market table.

    Returns a dict with the label counts, for each weighting in WEIGHTINGS a depth<=3 tree (in-sample and
    cross-validated accuracy, rules, attributed totals, JSON), and a logistic model on 4 (log) features.
    """
    s = _drop_nonfinite(decision_set(d), metric).reset_index(drop=True)
    hs, p2 = _pair(s, metric)
    lab = labels(hs, p2)
    keep = lab != 0
    s_fit = s[keep].reset_index(drop=True)
    y = lab[keep] == 1
    X = _matrix(s_fit)
    pax = s_fit["passengers"].to_numpy(float)
    fold = pair_folds(s_fit["origin"], s_fit["dest"], folds, seed)
    out: Dict = {"label": label, "metric": metric.key, "is_proxy": metric.is_proxy,
                 "n_markets_decision_set": int(len(s)), "n_tied": int((~keep).sum()),
                 "passengers_decision_set": float(s["passengers"].sum()),
                 "passengers_all": float(d["passengers"].sum()),
                 "decision_set_pax_share_of_all": float(s["passengers"].sum() / d["passengers"].sum()),
                 "nonstop_lower_pax_share": float(pax[y].sum() / pax.sum()) if len(y) else float("nan"),
                 "attributed_total_decision_set": {"all_p2p": float(p2.sum()), "all_hs": float(hs.sum())},
                 "features": list(FEATURE_NAMES), "tree": {}, "logistic": {}}
    if len(y) < 50 or y.all() or (~y).all():
        out["note"] = "too few markets or one class only; no rules fitted"
        return out
    for how in WEIGHTINGS:
        w = _weights(s_fit, metric, how)
        if w.sum() <= 0:
            continue
        mlw = min_leaf_frac * w.sum()
        t = fit_tree(X, y, w, FEATURE_NAMES, max_depth=MAX_DEPTH, min_leaf_weight=mlw)
        pred = predict_tree(t, X)
        # out-of-sample: fit on other folds, predict this fold (market and reverse together)
        oos = np.zeros(len(y), bool)
        for f in range(folds):
            tr, te = fold != f, fold == f
            if te.any() and tr.any() and not (y[tr].all() or (~y[tr]).all()):
                tf = fit_tree(X[tr], y[tr], w[tr], FEATURE_NAMES, max_depth=MAX_DEPTH, min_leaf_weight=min_leaf_frac * w[tr].sum())
                oos[te] = predict_tree(tf, X[te])
            else:
                oos[te] = y[tr].mean() > 0.5 if tr.any() else True
        rep = rule_report(s_fit, metric, pred)
        rep_oos = rule_report(s_fit, metric, oos)
        out["tree"][how] = {
            "depth": tree_depth(t), "n_leaves": len(leaves(t)), "tree_raw": t, "pred": pred,
            "text": tree_text(t, FEATURE_NAMES),
            "accuracy_pax_weighted": rep["accuracy_pax_weighted"], "baseline_pax_weighted": rep["baseline_pax_weighted"],
            "baseline_rule": rep["baseline_rule"],
            "accuracy_pax_weighted_cv": rep_oos["accuracy_pax_weighted"], "accuracy_market_count": rep["accuracy_market_count"],
            "minority_class": rep["minority_class"], "minority_pax_share": rep["minority_pax_share"],
            "minority_precision": rep["minority_precision"], "minority_recall": rep["minority_recall"],
            "minority_recall_cv": rep_oos["minority_recall"], "minority_precision_cv": rep_oos["minority_precision"],
            "oracle_gain_captured": rep["oracle_gain_captured"], "oracle_gain_captured_cv": rep_oos["oracle_gain_captured"],
            "attributed_total": rep["attributed_total"], "attributed_total_cv_rule": rep_oos["attributed_total"]["rule"],
            "rules_json": _rules_json(t, FEATURE_NAMES, metric=metric, gauge_label=label, weighting=how)}
    # logistic on four log-transformed features, passenger weighted
    L = np.column_stack([np.log(X[:, i]) if LOGISTIC_TRANSFORM[FEATURE_NAMES[i]] == "log" else X[:, i]
                         for i in range(X.shape[1])])
    lnames = [f"{LOGISTIC_TRANSFORM[n]}({n})" if LOGISTIC_TRANSFORM[n] == "log" else n for n in FEATURE_NAMES]
    m = fit_logistic(L, y, pax, lnames)
    pred = predict_logistic(m, L)
    oos = np.zeros(len(y), bool)
    for f in range(folds):
        tr, te = fold != f, fold == f
        if te.any() and tr.any() and not (y[tr].all() or (~y[tr]).all()):
            mf = fit_logistic(L[tr], y[tr], pax[tr], lnames)
            oos[te] = predict_logistic(mf, L[te])
        else:
            oos[te] = True
    rep, rep_oos = rule_report(s_fit, metric, pred), rule_report(s_fit, metric, oos)
    out["logistic"] = {"model": m, "transform": {n: LOGISTIC_TRANSFORM[n] for n in FEATURE_NAMES},
                       "accuracy_pax_weighted": rep["accuracy_pax_weighted"], "baseline_pax_weighted": rep["baseline_pax_weighted"],
                       "accuracy_pax_weighted_cv": rep_oos["accuracy_pax_weighted"],
                       "minority_recall": rep["minority_recall"], "minority_precision": rep["minority_precision"],
                       "oracle_gain_captured": rep["oracle_gain_captured"],
                       "rule": "nonstop iff intercept + sum(coef x transformed feature) >= 0"}
    return out


_DROP_KEYS = ("pred", "tree_raw", "model_obj")


def strip_arrays(res: Mapping) -> Dict:
    """JSON-serialisable copy of an analyse() result (drops numpy predictions and the raw tree dicts)."""
    def clean(o):
        if isinstance(o, dict):
            return {k: clean(v) for k, v in o.items() if k not in _DROP_KEYS}
        if isinstance(o, (list, tuple)):
            return [clean(v) for v in o]
        if isinstance(o, np.generic):
            o = o.item()
        if isinstance(o, float) and not math.isfinite(o):
            return None                       # strict JSON has no NaN / Infinity
        return o

    return clean(res)


def _candidate(name: str, description: str, d: pd.DataFrame, y_connect_ok: np.ndarray, w: np.ndarray, *,
               gauge_label: str, metric_for_json: Metric, folds: int, seed: int, min_leaf_frac: float) -> Dict:
    """Tree on label y = nonstop (True) / connect (False), fitted with weights w; scored on BOTH axes."""
    X = _matrix(d)
    fold = pair_folds(d["origin"], d["dest"], folds, seed)
    t = fit_tree(X, y_connect_ok, w, FEATURE_NAMES, max_depth=MAX_DEPTH, min_leaf_weight=min_leaf_frac * w.sum())
    pred = predict_tree(t, X)
    oos = np.zeros(len(d), bool)
    for f in range(folds):
        tr, te = fold != f, fold == f
        if te.any() and tr.any() and not (y_connect_ok[tr].all() or (~y_connect_ok[tr]).all()):
            tf = fit_tree(X[tr], y_connect_ok[tr], w[tr], FEATURE_NAMES, max_depth=MAX_DEPTH,
                          min_leaf_weight=min_leaf_frac * w[tr].sum())
            oos[te] = predict_tree(tf, X[te])
        else:
            oos[te] = bool(y_connect_ok[tr].mean() > 0.5) if tr.any() else True
    px = proxy_metric(25)
    out = {"name": name, "description": description, "tree_text": tree_text(t, FEATURE_NAMES),
           "depth": tree_depth(t), "n_leaves": len(leaves(t)),
           "connect_pax_share": float(d["passengers"].to_numpy(float)[~pred].sum() / d["passengers"].sum()),
           "connect_market_share": float((~pred).mean()),
           "connect_pax_share_cv": float(d["passengers"].to_numpy(float)[~oos].sum() / d["passengers"].sum())}
    for tag, m in (("fuel", FUEL), ("proxy", px)):
        rep, rep_cv = rule_report(d, m, pred), rule_report(d, m, oos)
        a = rep["attributed_total"]
        out[tag] = {"accuracy_pax_weighted": rep["accuracy_pax_weighted"], "baseline_pax_weighted": rep["baseline_pax_weighted"],
                    "attributed": a, "attributed_cv_rule": rep_cv["attributed_total"]["rule"],
                    "rule_vs_all_p2p": a["rule"] / a["all_p2p"] - 1.0 if a["all_p2p"] else float("nan"),
                    "rule_vs_all_p2p_cv": rep_cv["attributed_total"]["rule"] / a["all_p2p"] - 1.0 if a["all_p2p"] else float("nan"),
                    "oracle_vs_all_p2p": a["oracle"] / a["all_p2p"] - 1.0 if a["all_p2p"] else float("nan"),
                    "oracle_gain_captured": rep["oracle_gain_captured"], "oracle_gain_captured_cv": rep_cv["oracle_gain_captured"]}
    out["rules_json"] = _rules_json(t, FEATURE_NAMES, metric=metric_for_json, gauge_label=gauge_label, weighting=name)
    out["rules_json"]["candidate"] = name
    out["rules_json"]["description"] = description
    out["pred"] = pred
    return out


def candidate_hybrids(d: pd.DataFrame, *, gauge_label: str = "", folds: int = 5, seed: int = 0,
                      min_leaf_frac: float = 0.005) -> Dict[str, Dict]:
    """Candidate hybrid rules for NW-62, all on the decision set, each scored on the fuel axis AND the proxy axis
    (no exchange rate, ADR 0013):

      fuel_led      tree for 'nonstop lower on fuel', weights = |hs - p2p| fuel (a wrong call costs its fuel difference)
      proxy_led     same on the NOx proxy at R = 25 km
      both_axes   connect only where hub-and-spoke is lower on BOTH axes (so no per-market attributed loss on either):
                    label = not (hs lower on fuel and on proxy); weights = the two axes' |difference| each normalised
                    by its own total (no exchange rate between them beyond equalising the totals)
      all_nonstop   reference: no hybrid (pure point-to-point in the decision set)
    """
    px = proxy_metric(25)
    s = decision_set(d)
    s = s[np.isfinite(s[f"hs_{FUEL.key}"]) & np.isfinite(s[f"p2p_{FUEL.key}"]) &
          np.isfinite(s[f"hs_{px.key}"]) & np.isfinite(s[f"p2p_{px.key}"])].reset_index(drop=True)
    hf, pf = _pair(s, FUEL)
    hp, pp = _pair(s, px)
    lf, lp = labels(hf, pf), labels(hp, pp)
    out: Dict[str, Dict] = {}
    y = lf != -1                                    # nonstop unless HS strictly lower on fuel
    w = np.abs(hf - pf)
    out["fuel_led"] = _candidate("fuel_led", "connect via hub where the fuel-stake-weighted tree says hub-and-spoke "
                                             "burns less fuel", s, y, np.where(w > 0, w, 1e-12), gauge_label=gauge_label,
                                 metric_for_json=FUEL, folds=folds, seed=seed, min_leaf_frac=min_leaf_frac)
    y = lp != -1
    w = np.abs(hp - pp)
    out["proxy_led"] = _candidate("proxy_led", "connect via hub where the proxy-stake-weighted tree says hub-and-spoke "
                                               "has lower NOx proxy", s, y, np.where(w > 0, w, 1e-12), gauge_label=gauge_label,
                                  metric_for_json=px, folds=folds, seed=seed, min_leaf_frac=min_leaf_frac)
    y = ~((lf == -1) & (lp == -1))
    wf, wp = np.abs(hf - pf), np.abs(hp - pp)
    w = wf / max(wf.sum(), 1e-300) + wp / max(wp.sum(), 1e-300)
    out["both_axes"] = _candidate("both_axes", "connect via hub only where hub-and-spoke is lower on fuel AND on the "
                                                   "proxy (market level, average attribution)", s, y,
                                    np.where(w > 0, w, 1e-12), gauge_label=gauge_label, metric_for_json=FUEL, folds=folds,
                                    seed=seed, min_leaf_frac=min_leaf_frac)
    out["both_axes"]["rules_json"]["metric"] = "fuel_kg AND " + px.key
    out["both_axes"]["rules_json"]["is_proxy"] = True
    out["both_axes"]["rules_json"]["label_note"] = ("hub-and-spoke lower on BOTH fuel and the NOx population-proximity "
                                                      "PROXY (not exposure, not health burden)")
    return out


def transfer_report(d: pd.DataFrame, spec: Mapping, *, proxy: Metric = proxy_metric(25)) -> Dict:
    """Score a hybrid-rule JSON on a (possibly different) market table, on BOTH axes: attributed totals of the
    decision set under the rule vs all-nonstop and vs the per-market oracle, and the connected passenger share."""
    s = decision_set(d)
    s = s[np.isfinite(s[f"hs_{FUEL.key}"]) & np.isfinite(s[f"p2p_{FUEL.key}"]) &
          np.isfinite(s[f"hs_{proxy.key}"]) & np.isfinite(s[f"p2p_{proxy.key}"])].reset_index(drop=True)
    pred = apply_rules_json(spec, s)
    out = {"n_markets": int(len(s)), "connect_pax_share": float(s["passengers"].to_numpy(float)[~pred].sum() / s["passengers"].sum()),
           "connect_market_share": float((~pred).mean())}
    for tag, m in (("fuel", FUEL), ("proxy", proxy)):
        hs, p2 = _pair(s, m)
        rule = float(np.where(pred, p2, hs).sum())
        out[tag] = {"rule_vs_all_p2p": rule / p2.sum() - 1.0, "oracle_vs_all_p2p": float(np.minimum(hs, p2).sum()) / p2.sum() - 1.0,
                    "all_hs_vs_all_p2p": hs.sum() / p2.sum() - 1.0}
    return out


def variant_summary(d: pd.DataFrame, metric: Metric, spec: Optional[Mapping] = None, *, label: str = "",
                    weighting: str = "stake") -> Dict:
    """One robustness row: decision-set label shares, the boundary refitted on this table, and (if spec is
    given) how a rule fitted elsewhere (the base case) scores here with this table's own labels."""
    s = _drop_nonfinite(decision_set(d), metric).reset_index(drop=True)
    hs, p2 = _pair(s, metric)
    lab = labels(hs, p2)
    ok = lab != 0
    w = s["passengers"].to_numpy(float)
    row: Dict = {"label": label, "metric": metric.key, "n_markets": int(len(s)), "passengers": float(w.sum()),
                 "total_hs": float(hs.sum()), "total_p2p": float(p2.sum()),
                 "hs_over_p2p_attributed": float(hs.sum() / p2.sum()) if p2.sum() > 0 else float("nan"),
                 "p2p_lower_pax_share": float(w[lab == 1].sum() / w[ok].sum()) if ok.any() else float("nan"),
                 "p2p_lower_market_share": float((lab[ok] == 1).mean()) if ok.any() else float("nan")}
    sf = s[ok].reset_index(drop=True)
    y = lab[ok] == 1
    X = _matrix(sf)
    ww = _weights(sf, metric, weighting)
    if len(y) >= 50 and not (y.all() or (~y).all()) and ww.sum() > 0:
        t = fit_tree(X, y, ww, FEATURE_NAMES, max_depth=MAX_DEPTH, min_leaf_weight=0.005 * ww.sum())
        rep = rule_report(sf, metric, predict_tree(t, X))
        root = (None if "leaf" in t else {"feature": t["feature_name"], "threshold": t["threshold"]})
        row.update({"fit_weighting": weighting, "tree_root": root, "tree_depth": tree_depth(t),
                    "tree_rules": [{"if": [(c["feature"], c["op"], round(c["threshold"], 4)) for c in r["if"]],
                                    "nonstop": r["then"]} for r in tree_to_rules(t, FEATURE_NAMES)],
                    "tree_accuracy_pax_weighted": rep["accuracy_pax_weighted"],
                    "baseline_pax_weighted": rep["baseline_pax_weighted"],
                    "tree_oracle_gain_captured": rep["oracle_gain_captured"],
                    "tree_connect_pax_share": float(sf["passengers"].to_numpy(float)[~predict_tree(t, X)].sum()
                                                    / sf["passengers"].sum())})
    if spec is not None:
        try:
            pred = apply_rules_json(spec, sf)
            rep = rule_report(sf, metric, pred)
            row.update({"base_rule_accuracy_pax_weighted": rep["accuracy_pax_weighted"],
                        "base_rule_oracle_gain_captured": rep["oracle_gain_captured"],
                        "base_rule_connect_pax_share": float(sf["passengers"].to_numpy(float)[~pred].sum()
                                                             / sf["passengers"].sum())})
        except ValueError as exc:
            row["base_rule_error"] = str(exc)
    return row


# ═══════════════════════════════════════════════════════════════════════════
# figures
# ═══════════════════════════════════════════════════════════════════════════
_FIXED_RC = {"font.family": "DejaVu Sans", "font.size": 9, "axes.titlesize": 9.5, "axes.labelsize": 9,
             "xtick.labelsize": 8, "ytick.labelsize": 8, "figure.dpi": 100, "savefig.dpi": 100,
             "svg.hashsalt": "nw61-conditions", "svg.fonttype": "none", "axes.autolimit_mode": "data"}
_SVG_META = {"Date": None, "Creator": None}
_PNG_META = {"Software": None}
HEATMAP_METRICS = ("fuel_kg", "proxy_NOx_R25")
_PANEL_TITLE = {"fuel_kg": "fuel",
                "proxy_NOx_R25": "NOx population-proximity PROXY, R = 25 km (interim, ADR 0013)"}


def _cell_ratios(s: pd.DataFrame, key: str, dist_edges, dem_edges, min_n: int):
    nd, nm = len(dist_edges) - 1, len(dem_edges) - 1
    dist = s["distance_nm"].to_numpy(float)
    dem = s["passengers_per_day"].to_numpy(float)
    hs, p2 = s[f"hs_{key}"].to_numpy(float), s[f"p2p_{key}"].to_numpy(float)
    ratio = np.full((nm, nd), np.nan)
    count = np.zeros((nm, nd), int)
    for i in range(nm):
        mi = (dem >= dem_edges[i]) & (dem < dem_edges[i + 1])
        for j in range(nd):
            m = mi & (dist >= dist_edges[j]) & (dist < dist_edges[j + 1])
            count[i, j] = int(m.sum())
            if m.sum() >= min_n and p2[m].sum() > 0 and hs[m].sum() > 0:
                ratio[i, j] = hs[m].sum() / p2[m].sum()
    return ratio, count


def heatmap_data(tables: Mapping[str, pd.DataFrame], *, dist_edges: Sequence[float] = DEFAULT_DIST_EDGES,
                 dem_edges: Sequence[float] = DEFAULT_DEM_EDGES, min_n: int = 10) -> pd.DataFrame:
    """The numbers behind heatmap_figure, one row per gauge x metric x cell (also written as CSV)."""
    xl, yl = band_labels(dist_edges), band_labels(dem_edges)
    rows = []
    for gauge, tab in tables.items():
        s = decision_set(tab)
        dist = s["distance_nm"].to_numpy(float)
        dem = s["passengers_per_day"].to_numpy(float)
        for key in HEATMAP_METRICS:
            hs, p2 = s[f"hs_{key}"].to_numpy(float), s[f"p2p_{key}"].to_numpy(float)
            ratio, cnt = _cell_ratios(s, key, dist_edges, dem_edges, min_n)
            for i in range(len(dem_edges) - 1):
                for j in range(len(dist_edges) - 1):
                    m = (dem >= dem_edges[i]) & (dem < dem_edges[i + 1]) & (dist >= dist_edges[j]) & (dist < dist_edges[j + 1])
                    rows.append({"gauge": gauge, "metric": key, "distance_band": xl[j], "demand_band": yl[i],
                                 "n_markets": int(cnt[i, j]), "passengers": float(s["passengers"].to_numpy(float)[m].sum()),
                                 "hs_total": float(hs[m].sum()), "p2p_total": float(p2[m].sum()),
                                 "ratio_hs_over_p2p": float(ratio[i, j]) if np.isfinite(ratio[i, j]) else float("nan"),
                                 "shown": bool(np.isfinite(ratio[i, j]))})
    return pd.DataFrame(rows)


def apply_rules_json(spec: Mapping, d: pd.DataFrame) -> np.ndarray:
    """Evaluate a hybrid-rule JSON (as written by this module) on a market table: True = route the market
    nonstop.  Markets outside the decision set keep their point-to-point routing (True when their routing
    is nonstop in point-to-point, i.e. the caller should only use the result for routing_case == NS rows).
    Raises when a row matches no leaf or more than one (a corrupt spec)."""
    f = features(d)
    for n in spec["features"]:
        if n not in f:
            raise ValueError(f"unknown feature {n!r}")
    out = np.zeros(len(d), bool)
    hit = np.zeros(len(d), int)
    for leaf in spec["leaves"]:
        m = np.ones(len(d), bool)
        for c in leaf["if"]:
            v = f[c["feature"]]
            m &= (v <= c["threshold"]) if c["op"] == "<=" else (v > c["threshold"])
        out[m] = bool(leaf["nonstop"])
        hit += m
    if (hit != 1).any():
        raise ValueError("hybrid rule spec does not partition the markets (a row matched 0 or 2+ leaves)")
    return out


def heatmap_figure(tables: Mapping[str, pd.DataFrame], *, dist_edges: Sequence[float] = DEFAULT_DIST_EDGES,
                   dem_edges: Sequence[float] = DEFAULT_DEM_EDGES, min_n: int = 10, vlim: float = 1.5):
    """Hub-and-spoke / point-to-point ratio of attributed fuel and of the proxy, decision-set markets binned
    by stage length (x) and demand per day (y).  Colour = log2 ratio of the cell's SUMS (hs total / p2p total);
    cells with fewer than min_n markets are blank.  One row per gauge mode."""
    with plt.rc_context(_FIXED_RC):
        nd, nm = len(dist_edges) - 1, len(dem_edges) - 1
        fig, axes = plt.subplots(len(tables), 2, figsize=(11.0, 3.9 * len(tables)), squeeze=False, layout="constrained")
        xl, yl = band_labels(dist_edges), band_labels(dem_edges)
        mesh = None
        for r, (gauge, tab) in enumerate(tables.items()):
            s = decision_set(tab)
            for c, key in enumerate(HEATMAP_METRICS):
                ax = axes[r, c]
                ratio, cnt = _cell_ratios(s, key, dist_edges, dem_edges, min_n)
                z = np.ma.masked_invalid(np.log2(ratio))
                mesh = ax.pcolormesh(np.arange(nd + 1), np.arange(nm + 1), z, cmap="PuOr_r", vmin=-vlim, vmax=vlim,
                                     edgecolors="white", linewidth=0.5)
                mesh.set_gid(f"heatmap:{gauge}:{key}")
                for i in range(nm):
                    for j in range(nd):
                        if not np.ma.is_masked(z[i, j]):
                            ax.text(j + 0.5, i + 0.5, f"{ratio[i, j]:.2f}", ha="center", va="center", fontsize=6.5,
                                    color="black" if abs(z[i, j]) < 0.8 * vlim else "white")
                ax.set_xlim(0, nd)
                ax.set_ylim(0, nm)
                ax.set_xticks(np.arange(nd) + 0.5, xl, rotation=45, ha="right")
                ax.set_yticks(np.arange(nm) + 0.5, yl)
                ax.set_xlabel("stage length, nm")
                ax.set_ylabel("market demand, passengers/day")
                ax.set_title(f"{gauge} gauge: {_PANEL_TITLE[key]}, hub-and-spoke / point-to-point", fontsize=8.5)
        cb = fig.colorbar(mesh, ax=axes, shrink=0.8, pad=0.02)
        cb.set_label("log2(hub-and-spoke / point-to-point), cell totals; > 0: point-to-point lower")
    return fig


def _lim_count(x: np.ndarray, y: np.ndarray, lim: float) -> int:
    return int((~((np.abs(x) <= lim) & (np.abs(y) <= lim))).sum())


def tradeoff_figure(tables: Mapping[str, pd.DataFrame], *, proxy: Metric = proxy_metric(25), lim: float = 4.0):
    """Per-market log2(hs/p2p) of fuel (x) against the proxy (y) for the decision set, one panel per gauge."""
    with plt.rc_context(_FIXED_RC):
        fig, axes = plt.subplots(1, len(tables), figsize=(5.6 * len(tables) + 0.8, 5.4), squeeze=False, layout="constrained")
        sc = None
        for k, (gauge, tab) in enumerate(tables.items()):
            ax = axes[0, k]
            s = decision_set(tab)
            fx = np.log2(s["hs_fuel_kg"].to_numpy(float) / s["p2p_fuel_kg"].to_numpy(float))
            with np.errstate(divide="ignore", invalid="ignore"):
                fy = np.log2(s[f"hs_{proxy.key}"].to_numpy(float) / s[f"p2p_{proxy.key}"].to_numpy(float))
            ok = np.isfinite(fx) & np.isfinite(fy)
            x, y = fx[ok], fy[ok]
            w = s["passengers"].to_numpy(float)[ok]
            sc = ax.scatter(x, y, s=4 + 40 * np.sqrt(w / max(w.max(), 1.0)), c=np.log10(s["distance_nm"].to_numpy(float)[ok]),
                            cmap="viridis", vmin=2.0, vmax=3.7, alpha=0.45, linewidths=0, rasterized=True)
            ax.axhline(0, color="black", lw=0.8)
            ax.axvline(0, color="black", lw=0.8)
            ax.set_xlim(-lim, lim)
            ax.set_ylim(-lim, lim)
            ax.set_aspect("equal")
            ax.set_xlabel("fuel: log2(hub-and-spoke / point-to-point)")
            ax.set_ylabel("NOx proxy (R = 25 km): log2(hub-and-spoke / point-to-point)")
            q = quadrant_shares(tab, proxy)
            pos = {"both_p2p": (0.97, 0.97, "right", "top", "point-to-point lower on both"),
                   "fuel_hs_proxy_p2p": (0.03, 0.97, "left", "top", "hub-and-spoke lower fuel,\npoint-to-point lower proxy"),
                   "fuel_p2p_proxy_hs": (0.97, 0.03, "right", "bottom", "point-to-point lower fuel,\nhub-and-spoke lower proxy"),
                   "both_hs": (0.03, 0.03, "left", "bottom", "hub-and-spoke lower on both")}
            for key, (px, py, ha, va, txt) in pos.items():
                ax.text(px, py, f"{txt}\n{100 * q[key]:.1f}%", transform=ax.transAxes, ha=ha, va=va, fontsize=7.5,
                        bbox={"facecolor": "white", "alpha": 0.8, "edgecolor": "none", "pad": 1.5})
            out = _lim_count(x, y, lim)
            ax.set_title(f"{gauge} gauge: {len(x):,} decision-set markets (marker area ~ passengers)\n"
                         f"percentages = passenger shares; {out} markets outside the axes, "
                         f"{int((~ok).sum())} with a zero proxy not drawn", fontsize=8.5)
        cb = fig.colorbar(sc, ax=axes, shrink=0.7, pad=0.02)
        cb.set_label("log10 stage length (nm)")
    return fig


def save_figure(fig, base, *, close: bool = True) -> Tuple[pathlib.Path, pathlib.Path]:
    base = pathlib.Path(base)
    svg, png = base.with_name(base.name + ".svg"), base.with_name(base.name + ".png")
    with plt.rc_context(_FIXED_RC):
        fig.savefig(svg, format="svg", metadata=_SVG_META)
        fig.savefig(png, format="png", metadata=_PNG_META)
    if close:
        plt.close(fig)
    return svg, png
