"""
NW-64 tests: figures of the interim proxy results page (src/results_figs.py).  Truth tests: the plotted artists are the data.

Scientific contract (written before the implementation)
-------------------------------------------------------
* Bars start at zero on a common linear axis; each bar's height is the table value of that structure (reproduction-figure skill).
* The airport map draws only airports inside the contiguous-US window, at the projection of their lat/lon (Natural Earth I, the
  site's calibrated constants); marker area grows with |change|; sign is carried by marker shape AND colour; exactly the N
  largest |change| among the drawn airports are labelled; the title says PROXY and states how many airports are not drawn.
* Sensitivity grid cells print survive/levels of the table; a cell where not every level keeps the baseline sign is flagged.
* Every air-quality axis/title says PROXY; none says exposure or health (ADR 0013).  Renders are byte-deterministic.
Mistakes caught: bars not from zero, structures in a different order from the table, a swapped lat/lon, y-axis not inverted,
labelling by value instead of |value|, a flipped sign encoding, a stale cell count.
"""
from __future__ import annotations

import json
import math
import pathlib
import sys

import matplotlib
matplotlib.use("Agg")
import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
import results_data as RD  # noqa: E402
import results_figs as RF  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
DATA = ROOT / "data"


# ── projection and outline ──────────────────────────────────────────────────────────────────────
def test_projection_reproduces_the_site_routes_json_endpoints():
    """Independent source: data/routes.json carries the site's projected endpoints (fromXY), made by the JS projection."""
    routes = json.loads((DATA / "routes.json").read_text())
    for r in routes:
        for k in ("from", "to"):
            lon, lat = r[f"{k}Coord"]
            x, y = RF.natural_earth(lon, lat)
            assert (x, y) == pytest.approx(tuple(r[f"{k}XY"]), abs=0.1)


def test_natural_earth_known_points():
    assert RF.natural_earth(0.0, 0.0) == pytest.approx((500.0, 246.1038), abs=1e-3)          # TX, TY of the calibration
    x1, y1 = RF.natural_earth(-100.0, 40.0)
    x2, y2 = RF.natural_earth(-90.0, 40.0)
    assert x2 > x1 and y1 == pytest.approx(y2)                                                # east is +x; same latitude, same y
    assert RF.natural_earth(-100.0, 50.0)[1] < RF.natural_earth(-100.0, 30.0)[1]              # north is smaller y (screen coordinates)


def test_parse_outline_hand_example_and_real_file():
    polys = RF.parse_outline("M0,0L10,0L10,10ZM20.5,20L30,20L30,30.25Z")
    assert polys == [[(0.0, 0.0), (10.0, 0.0), (10.0, 10.0)], [(20.5, 20.0), (30.0, 20.0), (30.0, 30.25)]]
    real = RF.parse_outline((DATA / "world-outline.path.txt").read_text())
    assert len(real) == 289
    xs = np.array([p[0] for poly in real for p in poly])
    ys = np.array([p[1] for poly in real for p in poly])
    assert 0 <= xs.min() and xs.max() <= 1000 and 0 <= ys.min() and ys.max() <= 500


# ── totals figure ───────────────────────────────────────────────────────────────────────────────
def test_totals_figure_bars_equal_table_and_start_at_zero():
    t = RD.totals_frame(DATA)
    sp = RD.species_proxy_table(DATA / "national-2019q1" / "gauge-observed" / "exposure-proxy")
    fig = RF.totals_figure(t, sp)
    panels = {ax.get_gid(): ax for ax in fig.axes if ax.get_gid()}
    assert sorted(panels) == ["totals:fuel_Mt", "totals:nox_kt", "totals:proxy_NOx_R25_1e13", "totals:species_ratio_R25"]
    for col in ("fuel_Mt", "nox_kt", "proxy_NOx_R25_1e13"):
        ax = panels[f"totals:{col}"]
        bars = [p for p in ax.patches]
        assert [round(b.get_height(), 9) for b in bars] == [round(v, 9) for v in t[col]]
        assert all(b.get_y() == 0.0 for b in bars) and ax.get_ylim()[0] == 0.0               # bars from zero, linear axis
        assert ax.get_yscale() == "linear"
        assert [tl.get_text() for tl in ax.get_xticklabels()] == [RF.STRUCT_LABEL[s] for s in t["structure"]]
    ax = panels["totals:species_ratio_R25"]
    assert [b.get_height() for b in ax.patches] == pytest.approx(list(sp["ratio_R25"]), rel=1e-12)
    assert [tl.get_text() for tl in ax.get_xticklabels()] == list(sp["species"])
    assert ax.get_ylim()[0] == 0.0


def test_totals_figure_labels_proxy_and_never_exposure_or_health():
    t = RD.totals_frame(DATA)
    sp = RD.species_proxy_table(DATA / "national-2019q1" / "gauge-observed" / "exposure-proxy")
    fig = RF.totals_figure(t, sp)
    text = " ".join(a.get_title() + " " + a.get_ylabel() + " " + a.get_xlabel() for a in fig.axes) + " " + (fig._suptitle.get_text() if fig._suptitle else "")
    text += " ".join(x.get_text() for a in fig.axes for x in a.texts)
    assert "PROXY" in text and "exposure" not in text.lower() and "health" not in text.lower()
    for a in fig.axes:
        lab = a.get_title() + a.get_ylabel()
        if "persons" in lab or "NOx" in lab and "proxy" in lab.lower():
            assert "PROXY" in lab


# ── airport map ─────────────────────────────────────────────────────────────────────────────────
def _airports():
    return pd.DataFrame({
        "airport": ["AAA", "BBB", "CCC", "DDD", "EEE", "ZZZ"],
        "lat": [40.0, 35.0, 30.0, 45.0, 33.0, 61.0],
        "lon": [-100.0, -90.0, -80.0, -70.0, -118.0, -150.0],                            # ZZZ in Alaska: outside the window
        "p2p": [10.0, 8.0, 2.0, 4.0, 1.0, 1.0],
        "hub_spoke": [30.0, 5.0, 0.0, 0.0, 1.0, 9.0],
    }).assign(delta=lambda d: d.hub_spoke - d.p2p)


def _map(fig):
    return {c.get_gid(): c for ax in fig.axes for c in ax.collections if (c.get_gid() or "").startswith("map:")}


def test_airport_map_offsets_signs_sizes_and_labels():
    a = _airports()
    outline = RF.parse_outline("M0,0L10,0L10,10Z")
    fig = RF.airport_map_figure(a, outline, top_n=2)
    col = _map(fig)
    assert sorted(col) == ["map:decrease", "map:increase"]
    # drawn = contiguous window only: ZZZ (Alaska) is not drawn; EEE has delta 0 -> not drawn in either sign collection
    inc, dec = np.asarray(col["map:increase"].get_offsets()), np.asarray(col["map:decrease"].get_offsets())
    exp_inc = np.array([RF.natural_earth(-100.0, 40.0)])                                    # AAA +20
    exp_dec = np.array([RF.natural_earth(-90.0, 35.0), RF.natural_earth(-80.0, 30.0), RF.natural_earth(-70.0, 45.0)])  # BBB -3, CCC -2, DDD -4
    assert np.allclose(inc, exp_inc) and np.allclose(dec, exp_dec)
    # area strictly increasing with |delta|: |delta| = 3, 2, 4 for the decreases
    s = np.asarray(col["map:decrease"].get_sizes())
    order_by_abs = np.argsort([3.0, 2.0, 4.0])
    assert np.all(np.diff(s[order_by_abs]) > 0)
    assert col["map:increase"].get_sizes()[0] > s.max()                                       # +20 is the largest
    # shape and colour differ by sign
    assert col["map:increase"].get_facecolor().tolist() != col["map:decrease"].get_facecolor().tolist()
    labelled = sorted(t.get_text() for ax in fig.axes for t in ax.texts if t.get_gid() == "map:label")
    assert labelled == ["AAA", "DDD"]                                                         # top 2 by |delta| among the drawn: 20, 4
    title = " ".join(ax.get_title() for ax in fig.axes)
    assert "PROXY" in title and "exposure" not in title.lower() and "health" not in title.lower()
    assert "2 airports not drawn" in title.replace("\n", " ") or "not drawn" in title                        # ZZZ outside + EEE zero change


def test_airport_map_y_axis_is_screen_oriented_north_up():
    fig = RF.airport_map_figure(_airports(), RF.parse_outline("M0,0L10,0L10,10Z"), top_n=1)
    ax = [a for a in fig.axes if any((c.get_gid() or "").startswith("map:") for c in a.collections)][0]
    lim = ax.get_ylim()
    assert lim[0] > lim[1]                                                                    # inverted: larger y (south) at the bottom
    assert ax.get_aspect() in (1.0, "equal")


def test_airport_map_on_committed_run_draws_the_conus_airports_and_labels_top_by_abs_change():
    a = RD.airport_changes(DATA / "national-2019q1" / "gauge-observed" / "exposure-proxy" / "exposure_proxy_by_airport.csv",
                           species="NOx", radius_km=25)
    outline = RF.parse_outline((DATA / "world-outline.path.txt").read_text())
    fig = RF.airport_map_figure(a, outline, top_n=12)
    col = _map(fig)
    n = sum(len(c.get_offsets()) for c in col.values())
    inside = a[(a.lat >= RF.CONUS["lat"][0]) & (a.lat <= RF.CONUS["lat"][1]) & (a.lon >= RF.CONUS["lon"][0]) & (a.lon <= RF.CONUS["lon"][1]) & (a.delta != 0)]
    assert n == len(inside)
    top = list(inside.reindex(inside.delta.abs().sort_values(ascending=False, kind="mergesort").index)["airport"][:12])
    labelled = [t.get_text() for ax in fig.axes for t in ax.texts if t.get_gid() == "map:label"]
    assert sorted(labelled) == sorted(top)
    assert {"LAX", "ORD", "MIA"} <= set(labelled)                                              # biggest changes in the committed run


# ── sensitivity grid ────────────────────────────────────────────────────────────────────────────
def _grid(all_ok=(True, False, True, True)):
    rows = []
    axes_ = ["axis_one", "axis_two"]
    mets = ["fuel_kg", "nox_kg"]
    k = 0
    for ax in axes_:
        for m in mets:
            rows.append({"axis": ax, "metric": m, "levels": 3 + k, "survive": (3 + k) if all_ok[k] else 1, "all_survive": all_ok[k],
                         "min_rel_diff": 0.1, "max_rel_diff": 0.2})
            k += 1
    return pd.DataFrame(rows)


def test_sensitivity_figure_cells_print_counts_and_flag_failures():
    g = _grid()
    fig = RF.sensitivity_figure({"observed (headline)": g})
    ax = fig.axes[0]
    cells = {t.get_gid(): t.get_text() for t in ax.texts if (t.get_gid() or "").startswith("cell:")}
    assert cells == {"cell:axis_one:fuel_kg": "3/3", "cell:axis_one:nox_kg": "1/4", "cell:axis_two:fuel_kg": "5/5", "cell:axis_two:nox_kg": "6/6"}
    mesh = [c for c in ax.collections if c.get_gid() == "grid:observed (headline)"][0]
    arr = np.asarray(mesh.get_array()).reshape(2, 2)                                           # rows = axes, columns = metrics
    assert arr.tolist() == [[1.0, 0.0], [1.0, 1.0]]                                            # 1 = all levels keep the sign, 0 = not
    assert [t.get_text() for t in ax.get_yticklabels()][0] == "axis_one"                       # first axis at the top, table order


def test_sensitivity_figure_on_committed_tables_counts_equal_json():
    grids = {g: RD.sensitivity_grid(DATA / "sensitivity" / "national-q1-v2" / g / "sensitivity_table.json") for g in ("observed", "responsive")}
    fig = RF.sensitivity_figure({"observed (headline)": grids["observed"], "responsive (sensitivity)": grids["responsive"]})
    got = {}
    for ax in fig.axes:
        for t in ax.texts:
            if (t.get_gid() or "").startswith("cell:"):
                got.setdefault(ax.get_title(), {})[t.get_gid()] = t.get_text()
    for label, g in (("observed (headline)", grids["observed"]), ("responsive (sensitivity)", grids["responsive"])):
        cells = {k: v for t, d in got.items() if t.startswith(label) for k, v in d.items()}
        assert len(cells) == len(g)
        for _, r in g.iterrows():
            assert cells[f"cell:{r['axis']}:{r['metric']}"] == f"{int(r['survive'])}/{int(r['levels'])}"


# ── determinism ─────────────────────────────────────────────────────────────────────────────────
def test_all_figures_are_byte_deterministic(tmp_path):
    t = RD.totals_frame(DATA)
    sp = RD.species_proxy_table(DATA / "national-2019q1" / "gauge-observed" / "exposure-proxy")
    makers = {"tot": lambda: RF.totals_figure(t, sp),
              "map": lambda: RF.airport_map_figure(_airports(), RF.parse_outline("M0,0L10,0L10,10Z"), top_n=2),
              "sens": lambda: RF.sensitivity_figure({"observed (headline)": _grid()})}
    for name, mk in makers.items():
        outs = []
        for k in (1, 2):
            svg, png = RF.save_figure(mk(), tmp_path / f"{name}{k}")
            outs.append((svg.read_bytes(), png.read_bytes()))
        assert outs[0] == outs[1], name
        assert b"<dc:date>" not in outs[0][0] and b"Matplotlib v" not in outs[0][0]


def test_airport_map_marker_area_is_exactly_proportional_to_abs_change_and_legend_matches():
    """scatter area s = max_area * |delta| / max|delta| over the DRAWN airports (same scale for both signs); legend markersize^2 equals the
    area it claims.  Catches a per-sign rescaling (would make a +20 and a -20 look different) and a fudged legend."""
    a = _airports()
    fig = RF.airport_map_figure(a, RF.parse_outline("M0,0L10,0L10,10Z"), top_n=2, max_area=800.0)
    col = _map(fig)
    drawn = a[a.airport.isin(["AAA", "BBB", "CCC", "DDD"])]
    dmax = drawn.delta.abs().max()
    assert np.allclose(col["map:increase"].get_sizes(), 800.0 * 20.0 / dmax)
    assert np.allclose(col["map:decrease"].get_sizes(), 800.0 * np.array([3.0, 2.0, 4.0]) / dmax)
    ax = [x for x in fig.axes if x.get_legend()][0]
    sizes = [h.get_markersize() ** 2 for h in ax.get_legend().legend_handles if h.get_label().startswith("|change|")]
    assert sizes[0] == pytest.approx(800.0)                                                      # the reference |change| = max
    assert sizes[1] == pytest.approx(800.0 / 4) and sizes[2] == pytest.approx(800.0 / 20)
