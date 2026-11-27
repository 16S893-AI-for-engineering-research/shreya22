"""
NW-63: the committed data/band-edge/ files agree with independent committed sources and with their own invariants.

Mistakes caught: the default-pooling rows drifting from the NW-62 committed results (the default must reproduce them),
window pooling depending on the band edges (it must not: edges only define the pools in the default mode), a decomposition
whose observed-T-100 step differs from NW-62's, shares that do not sum to one.
"""
import json
import pathlib

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]
BE = REPO / "data" / "band-edge"
NW62 = REPO / "data" / "hybrid"
RUN = {"base": "observed_fuel_led", "e1500_1250": "bandedge_e1500_1250", "e1500_1750": "bandedge_e1500_1750",
       "scale0.833": "bandedge_scale0.833", "scale1.167": "bandedge_scale1.167"}


def _rows():
    return json.loads((BE / "results.json").read_text())["rows"]


def test_default_pooling_rows_reproduce_the_committed_nw62_results():
    nw62 = json.loads((NW62 / "results.json").read_text())["runs"]
    fits = {(r["variant"], r["rule"]): r for r in json.loads((NW62 / "band_edges_fits.json").read_text())["rows"]}
    n = 0
    for r in _rows():
        if r["mode"] != "adr0009":
            continue
        n += 1
        h, ref = r["hybrid_whole_network"], nw62[RUN[r["variant"]]]["hybrid_vs_p2p"]
        assert h["fuel_vs_p2p"] == pytest.approx(ref["fuel_kg"], abs=1e-9)
        assert h["proxy_R25_vs_p2p"] == pytest.approx(ref["proxy_NOx_R25"], abs=1e-9)
        f = fits[(r["variant"], "fuel_led")]
        assert r["refitted_fuel_led"]["distance_thresholds_nm"] == pytest.approx(f["distance_thresholds_nm"])
        assert r["refitted_fuel_led"]["attributed_fuel_vs_all_nonstop"] == pytest.approx(f["attributed_fuel_vs_all_nonstop"], abs=1e-9)
    assert n == 5


def test_window_pooling_does_not_depend_on_the_band_edges():
    rows = [r for r in _rows() if r["mode"] == "win250"]
    assert len(rows) == 5
    for key in ("network", "scan_best_change", "scan_best_T_nm", "refitted_fuel_led", "hybrid_whole_network"):
        first = rows[0][key]
        assert all(r[key] == first for r in rows), key


def test_decomposition_observed_step_matches_nw62_and_shares_sum_to_one():
    d = json.loads((BE / "decomposition.json").read_text())
    nw62 = json.loads((NW62 / "band_edges.json").read_text())["step_at_band_edge"]["variants"]["base"]["at_x_nm"]["1500"]
    e = d["modes"]["adr0009"]["by_edge"]["1500"]
    assert e["t100_step_above_over_below"] == pytest.approx(nw62["mix_source_t100"]["ratio"], rel=1e-9)
    assert e["origin_band_step_above_over_below"] == pytest.approx(nw62["mix_source_origin_band"]["ratio"], rel=1e-9)
    for mode in d["modes"].values():
        for edge in mode["by_edge"].values():
            for k, v in edge.items():
                if isinstance(v, dict) and v.get("flight_share_by_seat_class"):
                    assert sum(v["flight_share_by_seat_class"].values()) == pytest.approx(1.0)
