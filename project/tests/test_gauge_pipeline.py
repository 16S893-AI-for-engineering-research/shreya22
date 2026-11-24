"""
NW-60: pipeline wiring of the demand-responsive aircraft size (gauge='observed' | 'responsive').

World (real coordinates; hub ORD only; p2p_rule 'all' so ORD->ATL is a nonstop in both structures):
  T-100  ORD->ATL (527 nm, band 2 of 500-750): 675 (ERJ-145 50 seats) 20 deps, 1000 seats, 800 pax
                                               614 (737-800 150 seats) 20 deps, 3000 seats, 2400 pax
         => 40 deps, 100 seats/dep, LF 0.8, observed traffic q_ref = 3200 pax.
  (ATL->ORD identical; BOS->ORD, ORD->BOS one 614 row each for the pooled-leg test.)
Gauge parameters used here are round numbers: beta 0.5 (seats), gamma 0 (load factor), LF range
(0.5, 0.9) in every band, so every expected value below is a hand calculation:
  r = q / 3200.   s* = 100 sqrt(r) ; mix path 675 -> 614 ; fuel per flight 2000 (675) / 5000 (614).
  q = 3200  r = 1     identity: flights 3200/(100 x .8) = 40, fuel/flight 3500.
  q = 4608  r = 1.44  s* = 120 -> 614 share 0.7, 675 share 0.3 ; flights 4608/(120 x .8) = 48 ; fuel/flight
                      0.3 x 2000 + 0.7 x 5000 = 4100 ; fuel 196,800 (observed mode: 57.6 flights x 3500 = 201,600).
  q = 800   r = 0.25  s* = 50 -> {675: 1} ; flights 800/(50 x .8) = 20 ; fuel 40,000 (observed: 10 x 3500 = 35,000).
Mistakes caught: identity broken (AC3), mode ignored, response applied after the LF/seat floors, option
accepted silently when invalid, default output changed.
"""
from __future__ import annotations

import csv
import json
import pathlib
import sys

import pytest

_SRC = pathlib.Path(__file__).resolve().parent.parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import gauge as gg  # noqa: E402
import pipeline  # noqa: E402
import p2p_rule as pr  # noqa: E402

_HDR = ("DEPARTURES_PERFORMED,SEATS,PASSENGERS,DISTANCE,AIR_TIME,UNIQUE_CARRIER,"
        "ORIGIN,DEST,AIRCRAFT_TYPE,AIRCRAFT_CONFIG,YEAR,MONTH\n")
_ROWS = [
    "20.00,1000.00,800.00,527.00,90.00,UA,ORD,ATL,675,1,2019,1\n",
    "20.00,3000.00,2400.00,527.00,90.00,UA,ORD,ATL,614,1,2019,1\n",
    "20.00,1000.00,800.00,527.00,90.00,UA,ATL,ORD,675,1,2019,1\n",
    "20.00,3000.00,2400.00,527.00,90.00,UA,ATL,ORD,614,1,2019,1\n",
    "20.00,3000.00,2400.00,751.00,120.00,UA,BOS,ORD,614,1,2019,1\n",
    "20.00,3000.00,2400.00,751.00,120.00,UA,ORD,BOS,614,1,2019,1\n",
]
_FUEL = {"675": 2000.0, "614": 5000.0}


def _perf(code, nm):
    return {"fuel_kg": _FUEL[code], "nox_kg": 10.0}


def _params(beta=0.5, gamma=0.0, lf=(0.5, 0.9), scale=1.0):
    nb = len(pr.DEFAULT_BAND_EDGES_NM) + 1
    return gg.GaugeParams(band_edges_nm=pr.DEFAULT_BAND_EDGES_NM, seats_elasticity=(beta,) * nb,
                          lf_elasticity=(gamma,) * nb, lf_range=(lf,) * nb, scale=scale)


def _run(tmp_path, demand, name="o", rows=None, **kw):
    d = tmp_path / "d.csv"
    d.write_text("origin,destination,passengers\n" + "".join(f"{o},{x},{p}\n" for o, x, p in demand))
    t = tmp_path / "t.csv"
    t.write_text(_HDR + "".join(_ROWS if rows is None else rows))
    out = tmp_path / name
    out.mkdir()
    kw.setdefault("p2p_rule", "all")
    rc = pipeline.run_pipeline(str(d), ["ORD"], [str(t)], str(out), _perf, species=None, **kw)
    return rc, out


def _seg(out, struct, o, d):
    with open(out / "segments.csv", newline="") as f:
        for r in csv.DictReader(f):
            if (r["structure"], r["origin"], r["dest"]) == (struct, o, d):
                return r
    raise KeyError((struct, o, d))


def _totals(out):
    return json.loads((out / "pipeline_totals.json").read_text())


def test_equal_traffic_reproduces_the_observed_mix_in_both_structures(tmp_path):
    """AC3: demand = T-100 traffic on the leg (3200) -> responsive output == observed output."""
    (tmp_path / "a").mkdir(); (tmp_path / "b").mkdir()
    rc1, a = _run(tmp_path / "a", [("ORD", "ATL", 3200.0)], gauge="observed")
    rc2, b = _run(tmp_path / "b", [("ORD", "ATL", 3200.0)], gauge="responsive", gauge_params=_params(0.5, 0.1))
    assert rc1 == rc2 == 0
    assert (a / "segments.csv").read_text() == (b / "segments.csv").read_text()
    for s in ("p2p", "hub_spoke"):
        assert float(_seg(b, s, "ORD", "ATL")["flights"]) == pytest.approx(40.0, rel=1e-12)
        assert float(_seg(b, s, "ORD", "ATL")["fuel_kg"]) == pytest.approx(40.0 * 3500.0, rel=1e-12)
    ta, tb = _totals(a), _totals(b)
    for s in ("p2p", "hub_spoke"):
        assert ta[s]["fuel_kg"] == tb[s]["fuel_kg"] and ta[s]["flights"] == tb[s]["flights"]


def test_more_traffic_gives_a_larger_aircraft_and_fewer_flights_than_observed_mode(tmp_path):
    (tmp_path / "a").mkdir(); (tmp_path / "b").mkdir()
    _, obs = _run(tmp_path / "a", [("ORD", "ATL", 4608.0)], gauge="observed")
    _, rsp = _run(tmp_path / "b", [("ORD", "ATL", 4608.0)], gauge="responsive", gauge_params=_params())
    assert float(_seg(obs, "p2p", "ORD", "ATL")["flights"]) == pytest.approx(57.6, rel=1e-12)
    assert float(_seg(obs, "p2p", "ORD", "ATL")["fuel_kg"]) == pytest.approx(57.6 * 3500.0, rel=1e-12)
    for s in ("p2p", "hub_spoke"):
        r = _seg(rsp, s, "ORD", "ATL")
        assert float(r["flights"]) == pytest.approx(48.0, rel=1e-12)
        assert float(r["fuel_kg"]) == pytest.approx(48.0 * 4100.0, rel=1e-12)
    assert _totals(rsp)["p2p"]["passengers"] == _totals(obs)["p2p"]["passengers"] == 4608.0   # demand untouched


def test_less_traffic_gives_the_smaller_aircraft_and_more_flights_per_passenger_of_fuel(tmp_path):
    (tmp_path / "a").mkdir(); (tmp_path / "b").mkdir()
    _, obs = _run(tmp_path / "a", [("ORD", "ATL", 800.0)], gauge="observed")
    _, rsp = _run(tmp_path / "b", [("ORD", "ATL", 800.0)], gauge="responsive", gauge_params=_params())
    assert float(_seg(obs, "p2p", "ORD", "ATL")["fuel_kg"]) == pytest.approx(10 * 3500.0, rel=1e-12)
    r = _seg(rsp, "p2p", "ORD", "ATL")
    assert float(r["flights"]) == pytest.approx(20.0, rel=1e-12)
    assert float(r["fuel_kg"]) == pytest.approx(20 * 2000.0, rel=1e-12)


def test_load_factor_stays_inside_the_observed_range(tmp_path):
    """gamma .1 at r = 1.44 would give LF 0.8 x 1.44^.1 = 0.8297; the range caps it at 0.82."""
    _, out = _run(tmp_path, [("ORD", "ATL", 4608.0)], gauge="responsive",
                  gauge_params=_params(0.5, 0.1, lf=(0.5, 0.82)))
    assert float(_seg(out, "p2p", "ORD", "ATL")["flights"]) == pytest.approx(4608.0 / (120.0 * 0.82), rel=1e-12)


def test_pooled_leg_uses_the_pool_traffic_as_reference_and_only_load_factor_moves_when_no_smaller_type(tmp_path):
    """BOS->ORD carries 1000 via the hub BOS-ORD-JFK?  Use hub routing: demand BOS->ATL 1000 (rule
    'observed': ATL<->BOS not flown, connects via ORD).  Leg ORD->ATL is flown (q_ref 3200); leg BOS->ORD flown
    (q_ref 2400, only 614).  Flown legs: r = 1000/2400 for BOS->ORD: s* < 150 but no smaller type in the pool
    -> clamped by types, LF*: 0.8 x (1000/2400)^0.1."""
    gam = 0.1
    _, out = _run(tmp_path, [("BOS", "ATL", 1000.0)], p2p_rule="observed", gauge="responsive",
                  gauge_params=_params(0.5, gam))
    r = _seg(out, "hub_spoke", "BOS", "ORD")
    lf = 0.8 * (1000.0 / 2400.0) ** gam
    assert float(r["flights"]) == pytest.approx(1000.0 / (150.0 * lf), rel=1e-12)
    cov = json.loads((out / "coverage.json").read_text())["gauge"]
    assert cov["mode"] == "responsive"
    hs = cov["hub_spoke"]
    assert hs["limited_by_types"]["legs"] >= 1
    assert hs["legs"] == 2 and hs["passenger_legs"] == pytest.approx(2000.0)


def test_default_is_the_documented_default_and_observed_output_has_no_gauge_keys(tmp_path):
    assert pipeline.DEFAULT_GAUGE in gg.GAUGES
    _, out = _run(tmp_path, [("ORD", "ATL", 3200.0)], gauge="observed")
    man = json.loads((out / "manifest.json").read_text())
    assert "gauge" not in man["parameters"]
    assert "gauge" not in json.loads((out / "coverage.json").read_text())


def test_responsive_mode_records_parameters_in_the_manifest(tmp_path):
    _, out = _run(tmp_path, [("ORD", "ATL", 3200.0)], gauge="responsive", gauge_params=_params(0.5, 0.1))
    man = json.loads((out / "manifest.json").read_text())
    assert man["parameters"]["gauge"] == "responsive"
    assert man["parameters"]["gauge_params"]["seats_elasticity"][2] == 0.5
    assert man["coverage"]["gauge"]["mode"] == "responsive"


def test_zero_scale_reproduces_observed_mode_everywhere(tmp_path):
    (tmp_path / "a").mkdir(); (tmp_path / "b").mkdir()
    dem = [("ORD", "ATL", 4608.0), ("BOS", "ATL", 1000.0)]
    _, a = _run(tmp_path / "a", dem, p2p_rule="observed", gauge="observed")
    _, b = _run(tmp_path / "b", dem, p2p_rule="observed", gauge="responsive", gauge_params=_params(0.5, 0.1, scale=0.0))
    assert (a / "segments.csv").read_text() == (b / "segments.csv").read_text()


def test_invalid_gauge_options_are_rejected_before_anything_is_written(tmp_path):
    rc, out = _run(tmp_path, [("ORD", "ATL", 3200.0)], gauge="nope")
    assert rc == 2 and not any(out.iterdir())
    (tmp_path / "x").mkdir()
    rc, out = _run(tmp_path / "x", [("ORD", "ATL", 3200.0)], gauge="responsive", gauge_scale=-1.0)
    assert rc == 2 and not any(out.iterdir())


def test_the_packaged_calibration_runs_end_to_end(tmp_path):
    """Default (file) parameters: the run succeeds and its totals are finite and positive."""
    rc, out = _run(tmp_path, [("ORD", "ATL", 4608.0), ("BOS", "ATL", 1000.0)], p2p_rule="observed", gauge="responsive")
    assert rc == 0
    t = _totals(out)
    for s in ("p2p", "hub_spoke"):
        assert t[s]["fuel_kg"] > 0 and t[s]["flights"] > 0


def test_cli_exposes_gauge_flags(tmp_path):
    import unittest.mock as mock
    import cli
    import perf_cache
    d = tmp_path / "d.csv"
    d.write_text("origin,destination,passengers\nORD,ATL,4608\n")
    t = tmp_path / "t.csv"
    t.write_text(_HDR + "".join(_ROWS))
    got = {}
    for name, extra in (("default", []), ("responsive", ["--gauge", "responsive"]),
                        ("scaled", ["--gauge", "responsive", "--gauge-scale", "0.5"])):
        out = tmp_path / name
        out.mkdir()
        with mock.patch.object(perf_cache, "CachedPerf", lambda **kw: _perf):
            rc = cli.main_pipeline(["--demand", str(d), "--hubs", "ORD", "--t100", str(t), "--out", str(out),
                                    "--species", "none", "--p2p-rule", "all"] + extra)
        assert rc == 0
        got[name] = json.loads((out / "manifest.json").read_text())["parameters"]
    assert pipeline.DEFAULT_GAUGE == "observed" and "gauge" not in got["default"]
    assert got["responsive"]["gauge"] == "responsive" and got["responsive"]["gauge_params"]["scale"] == 1.0
    assert got["scaled"]["gauge_params"]["scale"] == 0.5


def test_pooled_leg_is_referenced_to_its_ORIGIN_pool_not_the_network_pool(tmp_path):
    """ORD->CLT (521 nm, band 2) is flown by nobody: the leg is priced from ORD's band-2 pool (ORD->ATL:
    675 and 614, 40 deps, 100 seats/dep, LF .8, q_ref 3200).  The network band-2 pool is different
    (an extra JFK->ORD segment whose 614 has 180 seats and 2400 pax): its 614 averages 160 seats and its
    geometric-mean traffic is not 3200, so a leg referenced to the wrong pool cannot give the hand value.
    Demand 4608 -> r 1.44, s* 120 -> 614 share .7 / 675 .3, flights 4608/(120 x .8) = 48, fuel/flight 4100.
    (ATL and JFK are put in the region by identity-traffic demand: ATL->ORD 3200, JFK->ORD 2400.)"""
    rows = _ROWS + ["20.00,3600.00,2400.00,641.00,100.00,UA,JFK,ORD,614,1,2019,1\n"]
    for mode in ("adr0009",):
        _, out = _run(tmp_path, [("ORD", "CLT", 4608.0), ("ORD", "ATL", 3200.0), ("JFK", "ORD", 2400.0)], rows=rows, p2p_rule=mode, gauge="responsive",
                      gauge_params=_params(), p2p_params=pr.P2PParams(floor_pax_per_day=0.0))
        for st in ("p2p", "hub_spoke"):
            r = _seg(out, st, "ORD", "CLT")
            assert r["mix_source"] == "origin_band"
            assert float(r["flights"]) == pytest.approx(48.0, rel=1e-12)
            assert float(r["fuel_kg"]) == pytest.approx(48.0 * 4100.0, rel=1e-12)
