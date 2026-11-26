"""
results_figs.py - figures of the interim proxy results page (NW-64).

Matplotlib, fixed rc, no timestamps, fixed hash salt: SVG and PNG are byte-stable within one locked environment.
Every air-quality quantity is the ADR 0013 interim PROXY (near-ground kg x persons within R km of the airports); nothing here is
exposure or health burden, and the axis text says PROXY.  Only numbers of the tables passed in are drawn.

Figures defined here: network totals by structure (bars from zero on linear axes), the per-airport proxy change on a US map,
the sensitivity sign-survival grid.  The distance x demand heatmaps and the fuel/proxy trade-off scatter are the NW-61 and NW-62
figure functions (conditions.heatmap_figure, hybrid_report.tradeoff_figure) which have their own truth tests; results_page /
scripts/run_results.py call them on the committed tables.
"""
from __future__ import annotations

import math
import re
from typing import Dict, List, Mapping, Sequence, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.collections import PolyCollection  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch, Rectangle  # noqa: E402

_FIXED_RC = {"font.family": "DejaVu Sans", "font.size": 9, "axes.titlesize": 9.5, "axes.labelsize": 9,
             "xtick.labelsize": 8, "ytick.labelsize": 8, "legend.fontsize": 8, "figure.dpi": 100, "savefig.dpi": 100,
             "svg.hashsalt": "nw64-results", "svg.fonttype": "none", "axes.autolimit_mode": "data"}
_SVG_META = {"Date": None, "Creator": None}
_PNG_META = {"Software": None}

STRUCT_LABEL = {"p2p": "point-to-point", "hybrid_fuel_led": "hybrid\nfuel-led", "hybrid_both_axes": "hybrid\nboth-axes",
                "hub_spoke": "hub-and-spoke"}
STRUCT_COLOR = {"p2p": "#ffffff", "hybrid_fuel_led": "#7aa6d6", "hybrid_both_axes": "#a9c7e8", "hub_spoke": "#1b4f9c"}
CONUS = {"lat": (24.0, 50.0), "lon": (-125.0, -66.0)}          # contiguous-US window of the airport map

# Natural Earth I, calibrated against data/routes.json by js/trip-tool-geo.js (the site's map space, 1000 x 500).
_SX, _TX = 178.50007536566645, 499.99988889175825
_SY, _TY = -178.50003758680518, 246.10383577942946


def natural_earth(lon: float, lat: float) -> Tuple[float, float]:
    """(x, y) in the site's 1000 x 500 map space; y grows southward (screen coordinates)."""
    lam, phi = math.radians(lon), math.radians(lat)
    p2 = phi * phi
    p4 = p2 * p2
    x = _SX * lam * (0.8707 - 0.131979 * p2 + p4 * (-0.013791 + p4 * (0.003971 * p2 - 0.001529 * p4))) + _TX
    y = _SY * phi * (1.007226 + p2 * (0.015085 + p4 * (-0.044475 + 0.028874 * p2 - 0.005916 * p4))) + _TY
    return x, y


_NUM = r"(-?\d+(?:\.\d+)?)"


def parse_outline(path_text: str) -> List[List[Tuple[float, float]]]:
    """Polygons of data/world-outline.path.txt (absolute M/L/Z commands only, as the file is written)."""
    polys = []
    for sub in path_text.split("Z"):
        pts = re.findall(r"[ML]\s*" + _NUM + r"[,\s]\s*" + _NUM, sub)
        if pts:
            polys.append([(float(a), float(b)) for a, b in pts])
    return polys


def _check_text(*texts: str) -> None:
    low = " ".join(texts).lower()
    if "exposure" in low or "health" in low:
        raise ValueError("figure text must not claim exposure or health (ADR 0013)")


# ── network totals ──────────────────────────────────────────────────────────────────────────────────────────
_TOT_PANELS = (("fuel_Mt", "flight fuel burn (Mt)", "fuel_vs_p2p_pct", "{:.3f}"),
               ("nox_kt", "NOx, all phases incl. ground (kt)", "nox_vs_p2p_pct", "{:.1f}"),
               ("proxy_NOx_R25_1e13", "NOx PROXY, R = 25 km\n(1e13 kg x persons)", "proxy_vs_p2p_pct", "{:.3f}"))


def totals_figure(totals: pd.DataFrame, species: pd.DataFrame):
    """2 x 2 bars: fuel, NOx mass, NOx PROXY (R = 25 km) for point-to-point, the two headline hybrids and hub-and-spoke, and the
    hub-and-spoke / point-to-point PROXY ratio by species.  Linear axes, bars from zero, value and change printed on each bar."""
    with plt.rc_context(_FIXED_RC):
        fig, axs = plt.subplots(2, 2, figsize=(10.6, 7.6), layout="constrained")
        order = list(totals["structure"])
        xl = [STRUCT_LABEL[s] for s in order]
        for ax, (col, ylab, chg, fmt) in zip(axs.flat[:3], _TOT_PANELS):
            ax.set_gid(f"totals:{col}")
            vals = totals[col].to_numpy(float)
            bars = ax.bar(range(len(order)), vals, color=[STRUCT_COLOR[s] for s in order], edgecolor="#1b4f9c", linewidth=1.2, width=0.7)
            for b, (_, r) in zip(bars, totals.iterrows()):
                s = "" if r["structure"] == "p2p" else f"\n{r[chg]:+.2f}%"
                ax.text(b.get_x() + b.get_width() / 2, b.get_height(), fmt.format(r[col]) + s, ha="center", va="bottom", fontsize=7.5)
            ax.set_xticks(range(len(order)), xl)
            ax.set_ylabel(ylab)
            ax.set_ylim(0, float(vals.max()) * 1.18)
            ax.set_title({"fuel_Mt": "Fuel", "nox_kt": "NOx mass", "proxy_NOx_R25_1e13": "NOx PROXY (interim, ADR 0013)"}[col], fontsize=9.5)
        ax = axs.flat[3]
        ax.set_gid("totals:species_ratio_R25")
        rat = species["ratio_R25"].to_numpy(float)
        bars = ax.bar(range(len(rat)), rat, color="#1b4f9c", width=0.7)
        for b, v in zip(bars, rat):
            ax.text(b.get_x() + b.get_width() / 2, v, f"{v:.2f}", ha="center", va="bottom", fontsize=7.5)
        ax.axhline(1.0, color="black", lw=0.8, ls=":")
        ax.set_xticks(range(len(rat)), list(species["species"]))
        ax.set_ylabel("hub-and-spoke / point-to-point")
        ax.set_ylim(0, float(rat.max()) * 1.18)
        ax.set_title("PROXY ratio by species, R = 25 km (dotted: ratio 1)", fontsize=9.5)
        fig.suptitle("Q1 2019 network totals, observed gauge: model outputs; air-quality quantity is the interim PROXY", fontsize=10)
        _check_text(*[a.get_title() + a.get_ylabel() for a in axs.flat], fig._suptitle.get_text())
    return fig


# ── per-airport proxy change on a US map ───────────────────────────────────────────────────────────────────
def _in_window(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    return (lat >= CONUS["lat"][0]) & (lat <= CONUS["lat"][1]) & (lon >= CONUS["lon"][0]) & (lon <= CONUS["lon"][1])


def airport_map_figure(changes: pd.DataFrame, outline: Sequence[Sequence[Tuple[float, float]]], *, top_n: int = 12,
                       max_area: float = 900.0):
    """Hub-and-spoke minus point-to-point NOx PROXY (R = 25 km) per airport, contiguous US.  Marker area is proportional to
    |change| (largest marker = ``max_area`` pt^2); upward triangle / vermilion = hub-and-spoke higher, downward triangle / blue =
    lower; the ``top_n`` largest |change| among the drawn airports are labelled.  Airports outside the window or with zero
    change are not drawn and counted in the title."""
    a = changes.copy()
    lat, lon = a["lat"].to_numpy(float), a["lon"].to_numpy(float)
    drawn = _in_window(lat, lon) & (a["delta"].to_numpy(float) != 0.0)
    n_not = int((~drawn).sum())
    d = a[drawn].copy()
    xy = np.array([natural_earth(lo, la) for la, lo in zip(d["lat"], d["lon"])]).reshape(-1, 2)
    corners = np.array([natural_earth(lo, la) for lo in CONUS["lon"] for la in CONUS["lat"]])
    pad = 6.0
    x0, x1 = corners[:, 0].min() - pad, corners[:, 0].max() + pad
    y0, y1 = corners[:, 1].min() - pad, corners[:, 1].max() + pad
    W, H = x1 - x0, y1 - y0
    fw = 10.4
    ax_w, ax_h = 0.98 * fw, 0.98 * fw * H / W
    with plt.rc_context(_FIXED_RC):
        fig = plt.figure(figsize=(fw, ax_h + 0.9))
        ax = fig.add_axes([0.01, 0.01, ax_w / fw, ax_h / (ax_h + 0.9)])   # leaves 0.9 in above the map for the title
        ax.add_collection(PolyCollection([list(p) for p in outline], facecolors="#eceef2", edgecolors="#b8bcc8", linewidths=0.5))
        ax.collections[-1].set_gid("land")
        ax.set_xlim(x0, x1)
        ax.set_ylim(y1, y0)                                     # north up: y grows southward, so invert
        ax.set_aspect("equal")
        ax.set_xticks([])
        ax.set_yticks([])
        for sp in ax.spines.values():
            sp.set_visible(False)
        dmax = float(d["delta"].abs().max()) if len(d) else 1.0
        area = lambda v: max_area * np.abs(v) / dmax
        for name, sel, mk, col in (("increase", d["delta"].to_numpy(float) > 0, "^", "#d55e00"),
                                   ("decrease", d["delta"].to_numpy(float) < 0, "v", "#0072b2")):
            sc = ax.scatter(xy[sel, 0], xy[sel, 1], s=area(d["delta"].to_numpy(float)[sel]), marker=mk, c=col, alpha=0.62,
                            edgecolors="white", linewidths=0.4, zorder=3)
            sc.set_gid(f"map:{name}")
        order = d.reindex(d["delta"].abs().sort_values(ascending=False, kind="mergesort").index)
        pt_per_unit = 72.0 * ax_w / W
        placed: List[Tuple[float, float, float, float]] = []
        cand = [(1, -1), (1, 1), (-1, -1), (-1, 1), (0, -1.6), (0, 1.6), (1.8, 0), (-1.8, 0), (2.4, -1.6), (-2.4, -1.6), (2.4, 1.6), (-2.4, 1.6)]
        for _, r in order.head(top_n).iterrows():
            px, py = natural_earth(r["lon"], r["lat"])
            rad = math.sqrt(area(r["delta"]) / math.pi) / pt_per_unit             # marker radius in map units
            tw, th = 3 * 5.2 / pt_per_unit, 8.0 / pt_per_unit                      # label box in map units (3 letters, 7.5 pt)
            pick = None
            for cx, cy in cand:
                bx = px + cx * (rad + 1.0) + (0 if cx > 0 else -tw if cx < 0 else -tw / 2)
                by = py + cy * (rad + 1.0) - (th if cy < 0 else 0)
                box = (bx, by, bx + tw, by + th)
                if all(box[2] < p[0] or box[0] > p[2] or box[3] < p[1] or box[1] > p[3] for p in placed):
                    pick = box
                    break
            if pick is None:
                pick = box
            placed.append(pick)
            t = ax.text(pick[0], pick[1] + th * 0.85, r["airport"], fontsize=7.5, ha="left", va="baseline", zorder=5,
                        bbox={"facecolor": "white", "alpha": 0.7, "edgecolor": "none", "pad": 0.6})
            t.set_gid("map:label")
        ref = [dmax, dmax / 4, dmax / 20]
        handles = [Line2D([], [], marker="^", ls="", mfc="#d55e00", mec="white", alpha=0.8, markersize=8, label="hub-and-spoke higher"),
                   Line2D([], [], marker="v", ls="", mfc="#0072b2", mec="white", alpha=0.8, markersize=8, label="hub-and-spoke lower")]
        # scatter area s (pt^2) = markersize^2 for the same marker path, so the legend sizes are exact
        handles += [Line2D([], [], marker="^", ls="", mfc="#999999", mec="white", markersize=math.sqrt(area(v)),
                           label=f"|change| = {v:.2g} kg x persons") for v in ref]
        ax.legend(handles=handles, loc="lower left", frameon=True, framealpha=0.85, fontsize=7.5, borderpad=0.5)
        title = (f"Change in the NOx PROXY (R = 25 km), hub-and-spoke minus point-to-point, by airport\n"
                 f"{len(d)} airports drawn, {n_not} airports not drawn (outside the contiguous-US window or zero change)\n"
                 f"marker area proportional to |change|; labelled: the {min(top_n, len(d))} largest |change|")
        _check_text(title)
        ax.set_title(title, fontsize=8.5)
    return fig


# ── sensitivity sign survival ──────────────────────────────────────────────────────────────────────────────
METRIC_LABEL = {"fuel_kg": "fuel", "nox_kg": "NOx mass", "exposure_proxy_NOx": "NOx PROXY", "exposure_proxy_nvPM": "nvPM PROXY"}


def sensitivity_figure(grids: Mapping[str, pd.DataFrame]):
    """One panel per entry of ``grids`` (label -> sensitivity_grid frame).  Rows = sensitivity axes in the harness' order (first
    at the top), columns = metrics.  Cell text = levels that keep the baseline sign / levels; a cell where not every level keeps it
    is orange and hatched, the others pale blue.  Cells with no such (axis, metric) are blank."""
    axes_all: List[str] = []
    mets: List[str] = []
    for g in grids.values():
        for a in g["axis"]:
            if a not in axes_all:
                axes_all.append(a)
        for m in g["metric"]:
            if m not in mets:
                mets.append(m)
    n_r, n_c = len(axes_all), len(mets)
    with plt.rc_context(_FIXED_RC):
        fig, axs = plt.subplots(1, len(grids), figsize=(5.4 * len(grids) + 1.4, 0.36 * n_r + 2.3), squeeze=False, layout="constrained")
        for ax, (label, g) in zip(axs[0], grids.items()):
            z = np.full((n_r, n_c), np.nan)
            idx = g.set_index(["axis", "metric"])
            for i, a in enumerate(axes_all):
                for j, m in enumerate(mets):
                    if (a, m) in idx.index:
                        z[i, j] = 1.0 if bool(idx.loc[(a, m), "all_survive"]) else 0.0
            mesh = ax.pcolormesh(np.arange(n_c + 1), np.arange(n_r + 1), np.ma.masked_invalid(z), cmap=matplotlib.colors.ListedColormap(["#f2a65a", "#dbe7f5"]),
                                 vmin=0, vmax=1, edgecolors="white", linewidth=1.0)
            mesh.set_gid(f"grid:{label}")
            for i, a in enumerate(axes_all):
                for j, m in enumerate(mets):
                    if (a, m) in idx.index:
                        r = idx.loc[(a, m)]
                        t = ax.text(j + 0.5, i + 0.5, f"{int(r['survive'])}/{int(r['levels'])}", ha="center", va="center", fontsize=8,
                                    fontweight="bold" if not bool(r["all_survive"]) else "normal")
                        t.set_gid(f"cell:{a}:{m}")
                        if not bool(r["all_survive"]):
                            ax.add_patch(Rectangle((j, i), 1, 1, fill=False, hatch="///", edgecolor="#b45309", linewidth=0))
            ax.set_xlim(0, n_c)
            ax.set_ylim(0, n_r)
            ax.invert_yaxis()
            ax.set_xticks(np.arange(n_c) + 0.5, [METRIC_LABEL.get(m, m) for m in mets], rotation=30, ha="right")
            ax.set_yticks(np.arange(n_r) + 0.5, axes_all)
            ax.tick_params(length=0)
            for sp in ax.spines.values():
                sp.set_visible(False)
            ax.set_title(f"{label}\ncell = levels keeping the baseline sign / levels; hatched orange: not all keep it", fontsize=8.5)
        _check_text(*[a.get_title() for a in axs.flat])
    return fig


def save_figure(fig, base):
    """Write base.svg and base.png without timestamps or version strings; closes the figure."""
    import pathlib
    base = pathlib.Path(base)
    svg, png = base.with_name(base.name + ".svg"), base.with_name(base.name + ".png")
    with plt.rc_context(_FIXED_RC):
        fig.savefig(svg, format="svg", metadata=_SVG_META)
        fig.savefig(png, format="png", metadata=_PNG_META)
    plt.close(fig)
    return svg, png
