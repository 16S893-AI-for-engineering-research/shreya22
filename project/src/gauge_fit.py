"""
gauge_fit.py - calibrate how seats per departure and load factor respond to segment traffic (NW-60, ADR 0015).

Question.  When a leg carries more or fewer passengers, how much of the change shows up as
bigger/smaller aircraft (gauge), as a fuller/emptier aircraft (load factor), and how much as
more/fewer departures (frequency)?  Because  pax = deps x (seats per departure) x LF  the
three elasticities with respect to passengers add up to one:

    beta (seats) + gamma (load factor) + phi (frequency) = 1.

Model (one stage-length band at a time; ``fit_band``).  Over directional T-100 segments,

    ln(seats per departure) = a_(origin, band) + beta  * ln(pax per day) + e
    ln(load factor)         = c_(origin, band) + gamma * ln(pax per day) + e

estimated by weighted least squares on within-(origin, band) deviations, weights =
departures.  The origin-by-band effect removes what a given origin's fleet and carriers
do regardless of traffic (a big origin flies bigger aircraft AND carries more traffic, so
a pooled regression would overstate beta; the unit test builds exactly that bias).
Standard errors are a bootstrap over origins (the dependence between an origin's
segments is the dominant correlation).  Phi = 1 - beta - gamma.

Bands with too few usable segments are merged into the band below (``fit_all_bands``;
the lowest band merges upward), so no thin band gets its own noisy slope.  Parameters
handed to the pipeline are clamped to beta, gamma >= 0 and beta + gamma <= 1 (the
frequency elasticity cannot be negative); clamping is reported, never silent.  The
observed load-factor range per band (departure-weighted 5th-95th percentile) bounds the
modelled load factor.

Fit quality (``anchored_skill``, ``cross_validated_skill``).  The pipeline anchors every
leg to its own reference state and applies only the RELATIVE response, so the relevant
skill is: predict a segment's ln(seats) from the departure-weighted mean of the OTHER
segments of the same (origin, band), with and without the traffic response, and report
    skill = 1 - SSE(with response) / SSE(without)
(0 = no better than no response, 1 = perfect, negative = worse).  The cross-validated
version fits the elasticities on 4/5 of the origins and scores the remaining 1/5.

This is a CROSS-SECTIONAL elasticity transferred to a counterfactual change of a leg's
traffic (a time-series within-segment check is in the calibration README).  See
docs/adr/0015 'Method chosen'.

Public API: fit_band, fit_all_bands, admissible, weighted_range, anchored_skill,
cross_validated_skill.
"""
from __future__ import annotations

import math
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

REQUIRED = ("origin", "band", "deps", "seats", "pax")


def _check(df: pd.DataFrame, days: float) -> None:
    if not (isinstance(days, (int, float)) and math.isfinite(days) and days > 0.0):
        raise ValueError(f"days must be finite and > 0, got {days!r}")
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise ValueError(f"missing columns {missing}")
    if len(df) == 0:
        raise ValueError("no segments")
    for c in ("deps", "seats", "pax"):
        v = df[c].to_numpy(dtype=float)
        if not (np.all(np.isfinite(v)) and np.all(v > 0.0)):
            raise ValueError(f"column {c!r} must be finite and > 0 on every segment")


def _logs(df: pd.DataFrame, days: float):
    x = np.log(df["pax"].to_numpy(float) / days)
    ys = np.log(df["seats"].to_numpy(float) / df["deps"].to_numpy(float))
    yl = np.log(np.minimum(1.0, df["pax"].to_numpy(float) / df["seats"].to_numpy(float)))
    return x, ys, yl, df["deps"].to_numpy(float)


def _group_moments(df: pd.DataFrame, days: float):
    """Per-origin sums of within-(origin, band) weighted moments [Sxx, Sxs, Sxl, Sss, Sll];
    only (origin, band) groups with >= 2 segments contribute.  Returns (origins, matrix, n_groups, n_segments)."""
    x, ys, yl, w = _logs(df, days)
    keys = list(zip(df["origin"].astype(str), df["band"].astype(int)))
    idx: Dict[Tuple[str, int], List[int]] = {}
    for i, k in enumerate(keys):
        idx.setdefault(k, []).append(i)
    per_origin: Dict[str, np.ndarray] = {}
    n_groups = n_seg = 0
    for (o, _b), ii in idx.items():
        if len(ii) < 2:
            continue
        ii = np.array(ii)
        ww = w[ii]
        W = ww.sum()
        xm, sm, lm = (ww * x[ii]).sum() / W, (ww * ys[ii]).sum() / W, (ww * yl[ii]).sum() / W
        dx, ds, dl = x[ii] - xm, ys[ii] - sm, yl[ii] - lm
        v = np.array([(ww * dx * dx).sum(), (ww * dx * ds).sum(), (ww * dx * dl).sum(),
                      (ww * ds * ds).sum(), (ww * dl * dl).sum()])
        per_origin[o] = per_origin.get(o, np.zeros(5)) + v
        n_groups += 1
        n_seg += len(ii)
    origins = sorted(per_origin)
    return origins, (np.array([per_origin[o] for o in origins]) if origins else np.zeros((0, 5))), n_groups, n_seg


def _slopes(v: np.ndarray):
    sxx, sxs, sxl, sss, sll = v
    if sxx <= 0.0:
        raise ValueError("no variation in traffic within (origin, band) groups")
    beta, gamma = sxs / sxx, sxl / sxx
    r2s = (1.0 - (sss - sxs * sxs / sxx) / sss) if sss > 0 else None
    r2l = (1.0 - (sll - sxl * sxl / sxx) / sll) if sll > 0 else None
    return beta, gamma, r2s, r2l


def fit_band(df: pd.DataFrame, *, days: float, n_boot: int = 200, seed: int = 0) -> Dict:
    """Within-(origin, band) weighted elasticities of seats per departure and load factor
    with respect to traffic for the segments in ``df`` (columns origin, band, deps, seats,
    pax; one row per directional segment over a period of ``days`` days).

    Returns a dict with seats_elasticity, lf_elasticity, freq_elasticity (=1-beta-gamma),
    seats_within_r2, lf_within_r2, seats_se, lf_se (origin-cluster bootstrap; None when
    n_boot = 0), n_segments, n_origins, n_groups, n_boot.
    """
    _check(df, days)
    origins, M, n_groups, n_seg = _group_moments(df, days)
    if len(origins) == 0:
        raise ValueError("no origin has two or more segments in the same band")
    beta, gamma, r2s, r2l = _slopes(M.sum(axis=0))
    se_s = se_l = None
    if n_boot and n_boot > 0:
        rng = np.random.default_rng(seed)
        bs, bl = [], []
        for _ in range(int(n_boot)):
            pick = rng.integers(0, len(origins), len(origins))
            v = M[pick].sum(axis=0)
            if v[0] <= 0.0:
                continue
            bs.append(v[1] / v[0])
            bl.append(v[2] / v[0])
        se_s = float(np.std(bs, ddof=1)) if len(bs) > 1 else None
        se_l = float(np.std(bl, ddof=1)) if len(bl) > 1 else None
    return {
        "seats_elasticity": float(beta), "lf_elasticity": float(gamma),
        "freq_elasticity": float(1.0 - beta - gamma),
        "seats_within_r2": None if r2s is None else float(r2s),
        "lf_within_r2": None if r2l is None else float(r2l),
        "seats_se": se_s, "lf_se": se_l,
        "n_segments": int(n_seg), "n_origins": len(origins), "n_groups": int(n_groups),
        "n_boot": int(n_boot or 0),
    }


def admissible(beta: float, gamma: float) -> Tuple[Tuple[float, float], List[str]]:
    """Project (seats, load-factor) elasticities onto beta, gamma >= 0 and beta + gamma <= 1.

    Negative values are set to 0; if the sum then exceeds 1 both are scaled by 1/sum
    (the frequency elasticity is then exactly 0).  Returns ((beta, gamma), notes)."""
    notes: List[str] = []
    b, g = float(beta), float(gamma)
    if b < 0.0:
        notes.append(f"seats elasticity {b:.4g} < 0 set to 0")
        b = 0.0
    if g < 0.0:
        notes.append(f"load-factor elasticity {g:.4g} < 0 set to 0")
        g = 0.0
    if b + g > 1.0:
        notes.append(f"seats + load-factor elasticity {b + g:.4g} > 1 scaled to 1")
        s = b + g
        b, g = b / s, g / s
    return (b, g), notes


def weighted_range(values: np.ndarray, weights: np.ndarray, lo_q: float, hi_q: float) -> Tuple[float, float]:
    """Weighted quantiles (lo_q, hi_q): the smallest value whose weighted CDF reaches the
    quantile (q = 0 gives the minimum)."""
    v = np.asarray(values, float)
    w = np.asarray(weights, float)
    if v.size == 0 or not (0.0 <= lo_q <= hi_q <= 1.0) or np.any(w < 0) or w.sum() <= 0:
        raise ValueError("weighted_range needs values, non-negative weights with positive sum and 0 <= lo_q <= hi_q <= 1")
    o = np.argsort(v, kind="mergesort")
    v, w = v[o], w[o]
    cdf = np.cumsum(w) / w.sum()

    def q(p: float) -> float:
        k = int(np.searchsorted(cdf, p - 1e-12, side="left"))
        return float(v[min(k, len(v) - 1)])

    return q(lo_q), q(hi_q)


def _merge_groups(counts: Sequence[int], min_segments: int) -> List[List[int]]:
    """Bands in order -> groups: a band below ``min_segments`` joins the band below it; a thin
    lowest group joins the one above."""
    groups: List[List[int]] = []
    tot: List[int] = []
    for b, n in enumerate(counts):
        if not groups or n >= min_segments:
            groups.append([b])
            tot.append(n)
        else:
            groups[-1].append(b)
            tot[-1] += n
    if len(groups) > 1 and tot[0] < min_segments:
        groups[1] = groups[0] + groups[1]
        groups.pop(0)
    return groups


def fit_all_bands(df: pd.DataFrame, edges: Sequence[float], *, days: float, min_segments: int = 100,
                  n_boot: int = 200, seed: int = 0, lf_quantiles: Tuple[float, float] = (0.05, 0.95)) -> Dict:
    """Fit every stage-length band (``df['band']`` in 0..len(edges)) with thin bands merged.

    Returns {"bands": [per-band dict], "params": {...}} where ``params`` is the admissible
    parameter set the pipeline consumes (gauge.GaugeParams.from_dict): band_edges_nm,
    seats_elasticity, lf_elasticity, lf_range per band.
    """
    _check(df, days)
    nb = len(edges) + 1
    band = df["band"].astype(int).to_numpy()
    if band.min() < 0 or band.max() >= nb:
        raise ValueError(f"band index outside 0..{nb - 1}")
    usable = []
    for b in range(nb):
        _, _, _, n = _group_moments(df[band == b], days) if (band == b).any() else (None, None, 0, 0)
        usable.append(int(n))
    groups = _merge_groups(usable, min_segments)
    bands: List[Dict] = [dict() for _ in range(nb)]
    seats_e = [0.0] * nb
    lf_e = [0.0] * nb
    lf_rng: List[Tuple[float, float]] = [(0.0, 1.0)] * nb
    for gi, members in enumerate(groups):
        sub = df[np.isin(band, members)]
        if len(sub) == 0:
            raise ValueError(f"bands {members} have no segments at all")
        fit = fit_band(sub, days=days, n_boot=n_boot, seed=seed + gi)
        (pb, pg), notes = admissible(fit["seats_elasticity"], fit["lf_elasticity"])
        lf = np.minimum(1.0, sub["pax"].to_numpy(float) / sub["seats"].to_numpy(float))
        lo, hi = weighted_range(lf, sub["deps"].to_numpy(float), *lf_quantiles)
        for b in members:
            bands[b] = {
                "band": b,
                "lower_nm": 0.0 if b == 0 else float(edges[b - 1]),
                "upper_nm": None if b == len(edges) else float(edges[b]),
                "n_segments_own": usable[b],
                "merged_with": list(members),
                **fit,
                "param_seats_elasticity": pb, "param_lf_elasticity": pg, "clamp_notes": notes,
                "lf_range": [lo, hi],
            }
            seats_e[b], lf_e[b], lf_rng[b] = pb, pg, (lo, hi)
    return {
        "bands": bands,
        "params": {
            "band_edges_nm": [float(e) for e in edges],
            "seats_elasticity": seats_e,
            "lf_elasticity": lf_e,
            "lf_range": [list(r) for r in lf_rng],
        },
        "min_segments": int(min_segments),
        "groups": groups,
    }


def anchored_skill(df: pd.DataFrame, *, days: float, seats_elasticity: Mapping[int, float],
                   lf_elasticity: Mapping[int, float]) -> Dict:
    """Leave-one-out skill of the RELATIVE traffic response inside each (origin, band) group.

    Segment i is predicted from the departure-weighted mean (x, y) of the other segments of
    its group:  y_hat = y_ref + elasticity (x_i - x_ref)  against the no-response baseline
    y_ref.  skill = 1 - sum(w err^2) / sum(w base^2), w = departures.  Bands absent from the
    elasticity mappings are not scored.  Returns overall and per-band values (and the
    squared-error sums so folds can be pooled).
    """
    _check(df, days)
    x, ys, yl, w = _logs(df, days)
    band = df["band"].astype(int).to_numpy()
    keys = list(zip(df["origin"].astype(str), band))
    idx: Dict[Tuple[str, int], List[int]] = {}
    for i, k in enumerate(keys):
        idx.setdefault(k, []).append(i)
    acc: Dict[int, np.ndarray] = {}          # band -> [sse_s, base_s, sse_l, base_l, n]
    for (o, b), ii in idx.items():
        if len(ii) < 2 or b not in seats_elasticity or b not in lf_elasticity:
            continue
        ii = np.array(ii)
        for j in range(len(ii)):
            oth = np.delete(ii, j)
            wo = w[oth]
            xr = (wo * x[oth]).sum() / wo.sum()
            sr = (wo * ys[oth]).sum() / wo.sum()
            lr = (wo * yl[oth]).sum() / wo.sum()
            i = ii[j]
            a = acc.setdefault(b, np.zeros(5))
            a[0] += w[i] * (ys[i] - sr - seats_elasticity[b] * (x[i] - xr)) ** 2
            a[1] += w[i] * (ys[i] - sr) ** 2
            a[2] += w[i] * (yl[i] - lr - lf_elasticity[b] * (x[i] - xr)) ** 2
            a[3] += w[i] * (yl[i] - lr) ** 2
            a[4] += 1
    return _skill_from_sums(acc)


def _skill_from_sums(acc: Mapping[int, np.ndarray]) -> Dict:
    def sk(sse, base):
        return float(1.0 - sse / base) if base > 0 else None
    tot = sum(acc.values()) if acc else np.zeros(5)
    return {
        "seats_skill": sk(tot[0], tot[1]), "lf_skill": sk(tot[2], tot[3]), "n": int(tot[4]),
        "by_band": {int(b): {"seats_skill": sk(a[0], a[1]), "lf_skill": sk(a[2], a[3]), "n": int(a[4])}
                    for b, a in sorted(acc.items())},
        "_sums": {int(b): [float(v) for v in a] for b, a in acc.items()},
    }


def cross_validated_skill(df: pd.DataFrame, edges: Sequence[float], *, days: float,
                          min_segments: int = 100, folds: int = 5, seed: int = 0) -> Dict:
    """Fit elasticities on all origins outside a fold, score ``anchored_skill`` on the origins
    inside it, pool the squared errors over folds.  Origins are assigned to folds at random."""
    _check(df, days)
    origins = np.array(sorted(df["origin"].astype(str).unique()))
    rng = np.random.default_rng(seed)
    fold_of = dict(zip(origins, rng.permutation(len(origins)) % folds))
    f = df["origin"].astype(str).map(fold_of).to_numpy()
    pooled: Dict[int, np.ndarray] = {}
    for k in range(folds):
        train, test = df[f != k], df[f == k]
        if len(test) == 0:
            continue
        p = fit_all_bands(train, edges, days=days, min_segments=min_segments, n_boot=0)["params"]
        se = {b: v for b, v in enumerate(p["seats_elasticity"])}
        le = {b: v for b, v in enumerate(p["lf_elasticity"])}
        for b, a in anchored_skill(test, days=days, seats_elasticity=se, lf_elasticity=le)["_sums"].items():
            pooled[b] = pooled.get(b, np.zeros(5)) + np.array(a)
    out = _skill_from_sums(pooled)
    out.pop("_sums")
    out["folds"] = folds
    return out
