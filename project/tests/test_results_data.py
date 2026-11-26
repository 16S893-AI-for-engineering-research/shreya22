"""
NW-64 tests: data loaders and tables of the interim proxy results page (src/results_data.py).

Scientific contract (written before the implementation)
-------------------------------------------------------
Everything air-quality here is the ADR 0013 PROXY (near-ground kg x persons within R km of the airports).
* Per-airport change = hub-and-spoke minus point-to-point proxy of that airport, for one species and one radius.  An
  airport present in only one structure counts as 0 in the other.  The sum of the changes over airports is the
  difference of the network proxies (an exact identity, since the network proxy is the sum over airports).
* Sensitivity grid: for each (axis, metric) the number of levels whose sign equals the baseline sign, out of all levels.
  Taken from the harness' own per-axis summary and recounted from its per-level rows.
* Network totals come from the committed pipeline output; they are re-derived here from segments.csv.gz.
Expected values: hand numbers on tiny synthetic files, and independent recomputation from raw committed files
(never from the function under test).
Mistakes caught: wrong species/radius filter, sign flipped (p2p - hs), airports missing from one structure dropped,
a share/ratio computed against the wrong structure, a stale committed file.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import math
import pathlib
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
import results_data as RD  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
NAT = DATA / "national-2019q1" / "gauge-observed"


# ── hashing ───────────────────────────────────────────────────────────────────────────────────
def test_sha256_file_known_vector(tmp_path):
    p = tmp_path / "a.txt"
    p.write_bytes(b"abc")
    assert RD.sha256_file(p) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"   # FIPS 180-2 example


def test_dir_digest_depends_on_content_and_names_not_on_listing_order(tmp_path):
    (tmp_path / "a").write_bytes(b"1")
    (tmp_path / "b").write_bytes(b"2")
    d1 = RD.dir_digest(tmp_path, ["a", "b"])
    assert d1 == RD.dir_digest(tmp_path, ["b", "a"])
    (tmp_path / "b").write_bytes(b"3")
    assert RD.dir_digest(tmp_path, ["a", "b"]) != d1
    with pytest.raises(FileNotFoundError):
        RD.dir_digest(tmp_path, ["a", "missing"])


# ── per-airport change ──────────────────────────────────────────────────────────────────────────
def _by_airport(tmp_path, rows):
    p = tmp_path / "by_airport.csv"
    pd.DataFrame(rows, columns=["structure", "species", "radius_km", "airport", "lat", "lon", "proxy_kg_person"]).to_csv(p, index=False)
    return p


def test_airport_changes_hand_numbers_filter_sign_and_one_sided_airports(tmp_path):
    rows = [("hub_spoke", "NOx", 25, "AAA", 40.0, -100.0, 30.0), ("p2p", "NOx", 25, "AAA", 40.0, -100.0, 10.0),   # +20
            ("hub_spoke", "NOx", 25, "BBB", 35.0, -90.0, 5.0), ("p2p", "NOx", 25, "BBB", 35.0, -90.0, 8.0),       # -3
            ("hub_spoke", "NOx", 25, "CCC", 30.0, -80.0, 0.0), ("p2p", "NOx", 25, "CCC", 30.0, -80.0, 2.0),       # -2
            ("p2p", "NOx", 25, "DDD", 45.0, -70.0, 4.0),                                                            # only p2p: -4
            ("hub_spoke", "NOx", 10, "AAA", 40.0, -100.0, 999.0), ("p2p", "NOx", 10, "AAA", 40.0, -100.0, 1.0),    # other radius
            ("hub_spoke", "HC", 25, "AAA", 40.0, -100.0, 999.0), ("p2p", "HC", 25, "AAA", 40.0, -100.0, 1.0)]      # other species
    a = RD.airport_changes(_by_airport(tmp_path, rows), species="NOx", radius_km=25)
    assert list(a["airport"]) == ["AAA", "DDD", "BBB", "CCC"]                   # sorted by |change| descending
    got = a.set_index("airport")
    assert got.loc["AAA", "delta"] == pytest.approx(20.0) and got.loc["BBB", "delta"] == pytest.approx(-3.0)
    assert got.loc["DDD", "hub_spoke"] == 0.0 and got.loc["DDD", "delta"] == pytest.approx(-4.0)
    assert got["delta"].sum() == pytest.approx(30 + 5 + 0 - (10 + 8 + 2 + 4))   # = hs total - p2p total (identity)
    assert got.loc["AAA", "lat"] == 40.0 and got.loc["AAA", "lon"] == -100.0


def test_airport_changes_rejects_nonfinite_duplicates_and_empty(tmp_path):
    ok = [("hub_spoke", "NOx", 25, "A", 1.0, 2.0, 3.0), ("p2p", "NOx", 25, "A", 1.0, 2.0, 1.0)]
    for bad, msg in ([("hub_spoke", "NOx", 25, "B", 1.0, 2.0, float("nan"))], "finite"), \
                    ([("p2p", "NOx", 25, "A", 1.0, 2.0, 9.0)], "duplicate"), \
                    ([("p2p", "NOx", 25, "B", 1.0, 2.0, -1.0)], "negative"):
        with pytest.raises(ValueError, match=msg):
            RD.airport_changes(_by_airport(tmp_path, ok + bad), species="NOx", radius_km=25)
    with pytest.raises(ValueError, match="no rows"):
        RD.airport_changes(_by_airport(tmp_path, ok), species="CO", radius_km=25)


def test_airport_change_sum_equals_network_proxy_difference_on_committed_run():
    """Identity on the real run: sum over 423 airports of (HS - P2P) = network HS proxy - network P2P proxy, and it equals the
    committed by-structure table (an independent file written by the same CLI)."""
    a = RD.airport_changes(NAT / "exposure-proxy" / "exposure_proxy_by_airport.csv", species="NOx", radius_km=25)
    s = pd.read_csv(NAT / "exposure-proxy" / "exposure_proxy_by_structure.csv")
    s = s[(s.species == "NOx") & (s.radius_km == 25)].set_index("structure")["proxy_kg_person"]
    assert len(a) == 423
    assert a["delta"].sum() == pytest.approx(s["hub_spoke"] - s["p2p"], rel=1e-9)
    assert a["hub_spoke"].sum() == pytest.approx(s["hub_spoke"], rel=1e-12)


# ── network totals ─────────────────────────────────────────────────────────────────────────────
def test_totals_frame_matches_segments_summed_independently():
    t = RD.totals_frame(DATA)
    seg = pd.read_csv(NAT / "segments.csv.gz")
    g = seg.groupby("structure")[["fuel_kg", "nox_kg"]].sum()
    row = t.set_index("structure")
    assert list(t["structure"]) == ["p2p", "hybrid_fuel_led", "hybrid_both_axes", "hub_spoke"]      # fixed plotting order
    assert row.loc["p2p", "fuel_Mt"] == pytest.approx(g.loc["p2p", "fuel_kg"] / 1e9, rel=1e-9)
    assert row.loc["hub_spoke", "nox_kt"] == pytest.approx(g.loc["hub_spoke", "nox_kg"] / 1e6, rel=1e-9)
    # README of the national run quotes HS/P2P flight fuel 1.129 and NOx proxy (R = 25) 1.370
    assert row.loc["hub_spoke", "fuel_Mt"] / row.loc["p2p", "fuel_Mt"] == pytest.approx(1.129, abs=5e-4)
    assert row.loc["hub_spoke", "proxy_NOx_R25_1e13"] / row.loc["p2p", "proxy_NOx_R25_1e13"] == pytest.approx(1.370, abs=5e-4)


def test_hybrid_file_p2p_and_hs_totals_equal_the_national_run():
    """Not a hypothesis about direction: the hybrid file's own P2P/HS totals must equal the national run's (same network, ADR 0017)."""
    t = RD.totals_frame(DATA).set_index("structure")
    h = json.loads((DATA / "hybrid" / "results.json").read_text())["runs"]["observed_fuel_led"]["values"]
    assert h["p2p"]["fuel_kg"] / 1e9 == pytest.approx(t.loc["p2p", "fuel_Mt"], rel=1e-9)
    assert h["hub_spoke"]["proxy_NOx_R25"] / 1e13 == pytest.approx(t.loc["hub_spoke", "proxy_NOx_R25_1e13"], rel=1e-9)
    assert h["hybrid"]["fuel_kg"] / 1e9 == pytest.approx(t.loc["hybrid_fuel_led", "fuel_Mt"], rel=1e-12)


def test_species_table_ratios_and_order():
    sp = RD.species_proxy_table(NAT / "exposure-proxy")
    assert list(sp["species"]) == ["NOx", "HC", "CO", "nvPM", "SO2", "SO4"]          # the species order of the CLI output
    s = pd.read_csv(NAT / "exposure-proxy" / "exposure_proxy_by_structure.csv")
    for sp_name in sp["species"]:
        for r in (10, 25, 50):
            q = s[(s.species == sp_name) & (s.radius_km == r)].set_index("structure")["proxy_kg_person"]
            assert sp.set_index("species").loc[sp_name, f"ratio_R{r}"] == pytest.approx(q["hub_spoke"] / q["p2p"], rel=1e-12)
    assert sp.set_index("species").loc["NOx", "ratio_R25"] == pytest.approx(1.3697, abs=5e-5)   # README / ADR 0013 run output


# ── sensitivity grid ───────────────────────────────────────────────────────────────────────────
def _sens_json(tmp_path):
    rows = []
    for ax, met, lev, sign, base in [("a1", "fuel_kg", "x", 1, 1), ("a1", "fuel_kg", "y", 1, 1), ("a1", "fuel_kg", "z", -1, 1),
                                     ("a1", "nox_kg", "x", 1, 1), ("a2", "fuel_kg", "x", 1, 1)]:
        rows.append({"axis": ax, "level": lev, "metric": met, "sign": sign, "baseline_sign": base, "survives": sign == base,
                     "rel_diff": 0.1 * sign})
    summ = [{"axis": "a1", "metric": "fuel_kg", "levels": 3, "survive": 2, "all_survive": False, "min_rel_diff": -0.1, "max_rel_diff": 0.1},
            {"axis": "a1", "metric": "nox_kg", "levels": 1, "survive": 1, "all_survive": True, "min_rel_diff": 0.1, "max_rel_diff": 0.1},
            {"axis": "a2", "metric": "fuel_kg", "levels": 1, "survive": 1, "all_survive": True, "min_rel_diff": 0.1, "max_rel_diff": 0.1}]
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"rows": rows, "summary": summ}))
    return p


def test_sensitivity_grid_hand_counts_and_recount_agreement(tmp_path):
    g = RD.sensitivity_grid(_sens_json(tmp_path))
    r = g.set_index(["axis", "metric"])
    assert r.loc[("a1", "fuel_kg"), "levels"] == 3 and r.loc[("a1", "fuel_kg"), "survive"] == 2
    assert bool(r.loc[("a1", "fuel_kg"), "all_survive"]) is False and bool(r.loc[("a2", "fuel_kg"), "all_survive"]) is True
    assert list(g["axis"].drop_duplicates()) == ["a1", "a2"]                         # first-appearance order of the harness


def test_sensitivity_grid_refuses_a_summary_that_disagrees_with_its_rows(tmp_path):
    p = _sens_json(tmp_path)
    d = json.loads(p.read_text())
    d["summary"][0]["survive"] = 3
    p.write_text(json.dumps(d))
    with pytest.raises(ValueError, match="recount"):
        RD.sensitivity_grid(p)


def test_sensitivity_grid_on_committed_tables_matches_markdown_failure_marks():
    for g in ("observed", "responsive"):
        grid = RD.sensitivity_grid(DATA / "sensitivity" / "national-q1-v2" / g / "sensitivity_table.json")
        md = (DATA / "sensitivity" / "national-q1-v2" / g / "sensitivity_table.md").read_text()
        summary = md.split("## Does the sign survive?")[1].split("\n## ")[0]            # the summary table only (levels table repeats it)
        n_no = summary.count("| NO |")
        assert int((~grid["all_survive"]).sum()) == n_no                              # independent: count the NO marks in the .md
        for _, r in grid.iterrows():                                                  # and every row's "levels | survive" cells
            line = [ln for ln in summary.splitlines() if ln.startswith(f"| {r['axis']} | {r['metric']} |")][0]
            assert f"| {int(r['levels'])} | {int(r['survive'])} |" in line
        assert (grid["survive"] <= grid["levels"]).all() and (grid["levels"] >= 1).all()


def test_totals_frame_refuses_a_hybrid_file_from_a_different_run(tmp_path):
    """The hybrid results must be reruns on the SAME point-to-point / hub-and-spoke networks as the national run; a hybrid file whose own
    P2P total differs (here by 0.1 %, far above the 1e-6 tolerance) must raise instead of mixing numbers of two runs."""
    (tmp_path / "national-2019q1").symlink_to(DATA / "national-2019q1")
    (tmp_path / "hybrid").mkdir()
    res = json.loads((DATA / "hybrid" / "results.json").read_text())
    res["runs"]["observed_fuel_led"]["values"]["p2p"]["fuel_kg"] *= 1.001
    (tmp_path / "hybrid" / "results.json").write_text(json.dumps(res))
    with pytest.raises(ValueError, match="not from the same run"):
        RD.totals_frame(tmp_path)
    res["runs"]["observed_fuel_led"]["values"]["p2p"]["fuel_kg"] /= 1.001                   # restored: accepted again
    (tmp_path / "hybrid" / "results.json").write_text(json.dumps(res))
    assert len(RD.totals_frame(tmp_path)) == 4


def test_totals_frame_refuses_nonpositive_or_nonfinite_hybrid_values(tmp_path):
    (tmp_path / "national-2019q1").symlink_to(DATA / "national-2019q1")
    (tmp_path / "hybrid").mkdir()
    res = json.loads((DATA / "hybrid" / "results.json").read_text())
    res["runs"]["observed_both_axes"]["values"]["hybrid"]["nox_kg"] = 0.0
    (tmp_path / "hybrid" / "results.json").write_text(json.dumps(res))
    with pytest.raises(ValueError, match="finite and positive"):
        RD.totals_frame(tmp_path)
