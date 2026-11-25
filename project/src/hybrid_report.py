"""
hybrid_report.py - comparing the full-pipeline hybrid with the market-level prediction, and the trade-off figure (NW-62).

Prediction (ADR 0014)
---------------------
With the NW-59 market table of the SAME run configuration (average cost per passenger on each leg, totals equal the
networks'), a hybrid that takes market m from network s(m) has the predicted total  sum_m value_s(m)(m).  s(m) is the rule's
answer (conditions.apply_rules_json) on the decision set (nonstop -> point-to-point, connect -> hub-and-spoke) and
``outside`` on every other market.  Whole-network reruns differ from it because average attribution is not marginal: a leg's
traffic, and (responsive gauge, ADR 0015) its aircraft, change when markets move between networks, and the aircraft of a
leg depends on whether its own market is a P2P nonstop (hybrid.py).  The gap is reported signed and next to the size of the
effect it qualifies.

Trade-off figure (ADR 0013)
---------------------------
Fuel (flight-phase kg, CO2-proportional) against the interim NOx population-proximity PROXY (near-ground NOx kg x persons
within R km of the airports, R = 25 km): NOT exposure, NOT health burden, no exchange rate between the axes.  Left panel: each
run's point-to-point, hub-and-spoke and hybrid points in absolute units.  Right panel: hybrids as per cent change against their
own run's point-to-point network (hub-and-spoke is off scale there).  Only numbers in the points table are plotted.
"""
from __future__ import annotations

import math
import pathlib
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

import conditions as _C  # noqa: E402

OUTSIDE = ("p2p", "hs")
TOL_TABLE = 1e-6
_FIXED_RC = {"font.family": "DejaVu Sans", "font.size": 9, "axes.titlesize": 9.5, "axes.labelsize": 9,
             "xtick.labelsize": 8, "ytick.labelsize": 8, "legend.fontsize": 8, "figure.dpi": 100, "savefig.dpi": 100,
             "svg.hashsalt": "nw62-hybrid", "svg.fonttype": "none", "axes.autolimit_mode": "data"}
_SVG_META = {"Date": None, "Creator": None}
_PNG_META = {"Software": None}


def _cols(d: pd.DataFrame, metric: str) -> Tuple[np.ndarray, np.ndarray]:
    hs, p2 = d[f"hs_{metric}"].to_numpy(float), d[f"p2p_{metric}"].to_numpy(float)   # KeyError: no such metric
    if not (np.isfinite(hs).all() and np.isfinite(p2).all()):
        raise ValueError(f"non-finite attributed {metric} values in the market table")
    return hs, p2


def predicted_total(d: pd.DataFrame, spec: Mapping, metric: str, *, outside: str = "p2p") -> float:
    """Attributed total of ``metric`` ('fuel_kg', 'nox_kg', 'proxy_NOx_R25', ...) of the hybrid (module docstring)."""
    if outside not in OUTSIDE:
        raise ValueError(f"outside must be one of {OUTSIDE}, got {outside!r}")
    hs, p2 = _cols(d, metric)
    dec = (d["routing_case"] == _C.NS).to_numpy()
    take_p2 = np.full(len(d), outside == "p2p")
    if dec.any():
        take_p2[dec] = _C.apply_rules_json(spec, d[dec])
    return float(np.where(take_p2, p2, hs).sum())


def gap_report(d: pd.DataFrame, spec: Mapping, actual: Mapping[str, Tuple[float, float]], *,
               outside: str = "p2p") -> Dict[str, Dict]:
    """Per metric: predicted vs actual hybrid total.  ``actual`` = {metric: (hybrid total of the run, the run's own
    point-to-point total)}; the table must be the run's (its point-to-point total equals the run's)."""
    out: Dict[str, Dict] = {}
    for metric, (act, run_p2p) in actual.items():
        hs, p2 = _cols(d, metric)
        tp = float(p2.sum())
        if not math.isclose(tp, run_p2p, rel_tol=TOL_TABLE):
            raise ValueError(f"market table does not match the run: {metric} point-to-point total {tp!r} vs the run's {run_p2p!r}")
        pred = predicted_total(d, spec, metric, outside=outside)
        eff = pred - tp
        out[metric] = {"predicted": pred, "actual": float(act), "gap_abs": float(act) - pred,
                       "gap_rel": (float(act) - pred) / pred if pred else float("nan"),
                       "p2p_table_total": tp, "predicted_vs_p2p": pred / tp - 1.0, "actual_vs_p2p": float(act) / tp - 1.0,
                       "gap_share_of_effect": (float(act) - pred) / eff if eff != 0.0 else float("nan")}
    return out


def threshold_scan(d: pd.DataFrame, thresholds: Sequence[float], metric: str, *, ppd_max: Optional[float],
                   detour_max: Optional[float]) -> List[float]:
    """Attributed change of the decision-set total vs all-nonstop when markets with distance_nm > T (and
    passengers_per_day <= ppd_max, hs_detour <= detour_max when given) connect through their hub."""
    s = d[d["routing_case"] == _C.NS]
    hs, p2 = _cols(s, metric)
    ok = np.ones(len(s), bool)
    if ppd_max is not None:
        ok &= s["passengers_per_day"].to_numpy(float) <= ppd_max
    if detour_max is not None:
        ok &= s["hs_detour"].to_numpy(float) <= detour_max
    dist = s["distance_nm"].to_numpy(float)
    base = float(p2.sum())
    if base <= 0.0:
        raise ValueError("decision set has no point-to-point total")
    return [float(np.where((dist > t) & ok, hs, p2).sum() / base - 1.0) for t in thresholds]


# ── trade-off points and figure ───────────────────────────────────────────────────────────────────────────────
def tradeoff_points(runs: Sequence[Mapping]) -> pd.DataFrame:
    """One row per (run, network): fuel in Mt, proxy in 1e13 kg-persons and per cent change vs the run's OWN
    point-to-point network.  Each run needs exactly one 'p2p' row; values must be finite and positive."""
    rows = []
    for r in runs:
        for k in ("fuel_kg", "proxy_NOx_R25"):
            v = r[k]
            if not (isinstance(v, (int, float)) and math.isfinite(v) and v > 0.0):
                raise ValueError(f"run {r.get('run')!r}: {k} must be finite and > 0, got {v!r}")
        rows.append(dict(r))
    df = pd.DataFrame(rows)
    out = []
    for run, g in df.groupby("run", sort=False):
        p = g[g["structure"] == "p2p"]
        if len(p) != 1:
            raise ValueError(f"run {run!r}: need exactly one point-to-point row, found {len(p)}")
        f0, x0 = float(p["fuel_kg"].iloc[0]), float(p["proxy_NOx_R25"].iloc[0])
        for _, r in g.iterrows():
            out.append({"run": run, "group": r["group"], "structure": r["structure"], "label": r["label"],
                        "gauge": r["gauge"], "fuel_Mt": r["fuel_kg"] / 1e9, "proxy_1e13": r["proxy_NOx_R25"] / 1e13,
                        "fuel_vs_p2p_pct": 100.0 * (r["fuel_kg"] / f0 - 1.0),
                        "proxy_vs_p2p_pct": 100.0 * (r["proxy_NOx_R25"] / x0 - 1.0)})
    return pd.DataFrame(out)


_STYLE = {"p2p": ("s", "point-to-point"), "hub_spoke": ("^", "hub-and-spoke"), "hybrid": ("o", "hybrid")}
_COLOR = {"headline": "#1b4f9c", "sensitivity": "#d9822b"}
_GROUP_LABEL = {"headline": "headline: observed gauge", "sensitivity": "sensitivity"}


def tradeoff_figure(points: pd.DataFrame, *, annotate: Sequence[str] = ()):
    """Two-panel trade-off figure from a tradeoff_points table (module docstring)."""
    with plt.rc_context(_FIXED_RC):
        fig, (a, b) = plt.subplots(1, 2, figsize=(11.6, 5.4), layout="constrained", gridspec_kw={"width_ratios": [1.0, 1.15]})
        for (grp, st), g in points.groupby(["group", "structure"], sort=False):
            mk, nm = _STYLE[st]
            col = _COLOR.get(grp, "#555555")
            face = col if st != "p2p" else "white"
            kw = dict(marker=mk, s=46 if st != "hybrid" else 38, facecolors=face, edgecolors=col, linewidths=1.3,
                      alpha=0.9 if grp == "headline" else 0.7, zorder=3 if grp == "headline" else 2)
            ca = a.scatter(g["fuel_Mt"], g["proxy_1e13"], label=f"{nm}, {_GROUP_LABEL.get(grp, grp)}", **kw)
            ca.set_gid(f"pts:{grp}:{st}")
            if st in ("hybrid", "p2p"):
                cb = b.scatter(g["fuel_vs_p2p_pct"], g["proxy_vs_p2p_pct"], **kw)
                cb.set_gid(f"pts:{grp}:{st}")
                if st == "hybrid":
                    for _, r in g.iterrows():
                        if r["label"] in annotate:
                            b.annotate(r["label"], (r["fuel_vs_p2p_pct"], r["proxy_vs_p2p_pct"]), xytext=(5, 4),
                                       textcoords="offset points", fontsize=7)
        a.set_xlabel("total fuel burn, flight phase (Mt, Q1 2019; CO2-proportional)")
        a.set_ylabel("NOx population-proximity PROXY, R = 25 km (1e13 kg x persons)")
        a.set_title("Fuel vs interim NOx population-proximity PROXY (R = 25 km)", fontsize=9)
        a.legend(loc="upper left", frameon=False)
        b.axhline(0, color="black", lw=0.7)
        b.axvline(0, color="black", lw=0.7)
        b.set_xlabel("fuel: change vs the run's own point-to-point network (%)")
        b.set_ylabel("NOx PROXY (R = 25 km): change vs point-to-point (%)")
        hs = points[points["structure"] == "hub_spoke"]
        hs_txt = ""
        if len(hs):
            h = hs[hs["group"] == "headline"]
            h = h if len(h) else hs
            hs_txt = (f"\nhub-and-spoke is off scale: {h['fuel_vs_p2p_pct'].min():+.1f} to {h['fuel_vs_p2p_pct'].max():+.1f} % fuel, "
                      f"{h['proxy_vs_p2p_pct'].min():+.0f} to {h['proxy_vs_p2p_pct'].max():+.0f} % PROXY")
        b.set_title("Hybrids vs point-to-point (zoom, origin = point-to-point)" + hs_txt, fontsize=9)
        b.margins(0.12)
    return fig


def save_figure(fig, base) -> Tuple[pathlib.Path, pathlib.Path]:
    base = pathlib.Path(base)
    svg, png = base.with_name(base.name + ".svg"), base.with_name(base.name + ".png")
    with plt.rc_context(_FIXED_RC):
        fig.savefig(svg, format="svg", metadata=_SVG_META)
        fig.savefig(png, format="png", metadata=_PNG_META)
    plt.close(fig)
    return svg, png
