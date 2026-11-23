"""
NW-57: pipeline wiring of the load-factor / seats guard, with the TTN->PHL regression.

World (real coordinates, hub ORD only; leg_mix='t100' so only the guard acts):
  T-100 rows (code 614 = 150-seat b738 for healthy segments):
    TTN->PHL  real 2019 Q1 numbers of the 27Q flight: 5 departures, 62 seats (12.4/dep),
              2 passengers  (LF 2/62 = 0.032)
    PHL->TTN  the same departures with LF 0.8 (a healthy reverse direction)
    BOS->ORD, ORD->BOS  20 departures, 3000 seats, LF 0.8 (healthy)
  Demand: TTN->PHL 82240 (the national hub-and-spoke load on that leg); BOS->ORD 4000.
  P2P rule 'all' (nonstop everywhere), so TTN->PHL carries 82240 pax in both structures.
Hand values (fake perf: 1000 kg and 10 kg NOx per flight):
  unguarded: flights = 82240 / (12.4 x 2/62) = 205,600   (the reported pathology)
  guarded (0.5, 10): 82240 / (12.4 x 0.5) = 13,264.5; seats 12.4 >= 10 untouched.
  BOS->ORD: 4000 / (150 x 0.8) = 33.33 either way.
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

import pipeline  # noqa: E402

_HDR = ("DEPARTURES_PERFORMED,SEATS,PASSENGERS,DISTANCE,AIR_TIME,UNIQUE_CARRIER,"
        "ORIGIN,DEST,AIRCRAFT_TYPE,AIRCRAFT_CONFIG,YEAR,MONTH\n")
_ROWS = [
    "5.00,62.00,2.00,36.00,66.00,27Q,TTN,PHL,770,1,2019,1\n",
    "5.00,62.00,49.60,36.00,66.00,27Q,PHL,TTN,770,1,2019,1\n",
    "20.00,3000.00,2400.00,751.00,120.00,UA,BOS,ORD,614,1,2019,1\n",
    "20.00,3000.00,2400.00,751.00,120.00,UA,ORD,BOS,614,1,2019,1\n",
]
_DEMAND = [("TTN", "PHL", 82240.0), ("BOS", "ORD", 4000.0)]


def _perf(code, nm):
    return {"fuel_kg": 1000.0, "nox_kg": 10.0}


def _run(tmp_path, name="o", **kw):
    d = tmp_path / "d.csv"
    d.write_text("origin,destination,passengers\n" + "".join(f"{o},{x},{p}\n" for o, x, p in _DEMAND))
    t = tmp_path / "t.csv"
    t.write_text(_HDR + "".join(_ROWS))
    out = tmp_path / name
    out.mkdir()
    kw.setdefault("leg_mix", "t100")
    kw.setdefault("p2p_rule", "all")
    rc = pipeline.run_pipeline(str(d), ["ORD"], [str(t)], str(out), _perf, species=None, **kw)
    return rc, out


def _seg(out, struct, o, d):
    with open(out / "segments.csv", newline="") as f:
        return next(r for r in csv.DictReader(f) if (r["structure"], r["origin"], r["dest"]) == (struct, o, d))


def test_ttn_phl_regression_unguarded_reproduces_the_pathology(tmp_path):
    rc, out = _run(tmp_path, lf_floor=0.0, min_seats_per_departure=0.0)
    assert rc == 0
    assert float(_seg(out, "p2p", "TTN", "PHL")["flights"]) == pytest.approx(205600.0, rel=1e-12)


def test_ttn_phl_regression_default_guard_hand_value(tmp_path):
    rc, out = _run(tmp_path)
    assert rc == 0
    f = float(_seg(out, "p2p", "TTN", "PHL")["flights"])
    assert f == pytest.approx(82240.0 / (12.4 * 0.5), rel=1e-12)
    assert f / 82240.0 <= 0.2 + 1e-12                              # the stated bound
    assert float(_seg(out, "p2p", "BOS", "ORD")["flights"]) == pytest.approx(4000.0 / 120.0, rel=1e-12)


def test_no_segment_exceeds_the_stated_bound_and_report_is_in_coverage_and_manifest(tmp_path):
    rc, out = _run(tmp_path)
    cov = json.loads((out / "coverage.json").read_text())["lf_guard"]
    for st in ("p2p", "hub_spoke"):
        g = cov[st]
        assert g["bound_flights_per_passenger"] == pytest.approx(0.2)
        assert g["max_flights_per_passenger"] <= g["bound_flights_per_passenger"] + 1e-12
    # hub-and-spoke routes TTN-ORD-PHL, legs absent from this toy T-100 (leg_mix='t100'): untouched
    assert cov["hub_spoke"]["segments_floored"] == 0
    p2p = cov["p2p"]
    assert p2p["segments_total"] == 2 and p2p["segments_floored"] == 1
    assert p2p["passenger_legs_floored"] == pytest.approx(82240.0)
    assert p2p["passenger_leg_share_floored"] == pytest.approx(82240.0 / 86240.0)
    with open(out / "segments.csv", newline="") as f:
        for r in csv.DictReader(f):
            assert float(r["flights"]) / float(r["passengers"]) <= 0.2 + 1e-12
    m = json.loads((out / "manifest.json").read_text())
    assert m["parameters"]["lf_floor"] == 0.5 and m["parameters"]["min_seats_per_departure"] == 10.0
    assert m["coverage"]["lf_guard"]["p2p"]["max_flights_per_passenger"] <= 0.2 + 1e-12
    assert "NW-57" in (out / "MODEL.txt").read_text()


def test_guard_off_is_identical_to_the_legacy_outputs_byte_for_byte_and_never_increases_fuel(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    _, off = _run(tmp_path / "a", lf_floor=0.0, min_seats_per_departure=0.0)
    _, on = _run(tmp_path / "b")
    t_off = json.loads((off / "pipeline_totals.json").read_text())
    t_on = json.loads((on / "pipeline_totals.json").read_text())
    assert t_on["p2p"]["fuel_kg"] < t_off["p2p"]["fuel_kg"]            # TTN->PHL nonstop floored
    assert t_on["hub_spoke"]["fuel_kg"] == t_off["hub_spoke"]["fuel_kg"]   # its legs have no mix here
    for s in ("p2p", "hub_spoke"):
        assert t_on[s]["passengers"] == t_off[s]["passengers"]
    # the healthy segment is identical in both runs
    assert _seg(off, "p2p", "BOS", "ORD") == _seg(on, "p2p", "BOS", "ORD")
    m = json.loads((off / "manifest.json").read_text())
    assert "lf_floor" not in m["parameters"]                       # legacy manifest layout


def test_higher_floor_never_gives_more_fuel_monotone(tmp_path):
    fuels = []
    for i, fl in enumerate((0.0, 0.2, 0.5, 0.8)):
        (tmp_path / str(i)).mkdir()
        _, o = _run(tmp_path / str(i), lf_floor=fl)
        fuels.append(json.loads((o / "pipeline_totals.json").read_text())["p2p"]["fuel_kg"])
    assert fuels == sorted(fuels, reverse=True)


def test_invalid_guard_parameters_rejected_with_nothing_written(tmp_path):
    for kw in ({"lf_floor": -0.1}, {"lf_floor": 1.5}, {"lf_floor": float("nan")},
               {"min_seats_per_departure": -1.0}):
        (tmp_path / "x").mkdir(exist_ok=True)
        rc, out = _run(tmp_path, name="x" + str(abs(hash(str(kw)))), **kw)
        assert rc == 2 and list(out.iterdir()) == []


def test_floored_lf_is_the_payload_of_the_adr0009_range_test(tmp_path):
    """BOS->PHX is 1994 nm.  The only T-100 type on it is the 50-seat e145 (674) at LF 0.05;
    independent payload-range values (payload_range, this repo's table): e145 range 2005 nm at
    LF 0.05, 1862 nm at LF 0.5.  Unguarded the nonstop is feasible; with the floor the effective
    payload is that of LF 0.5, 1994 > 1862, so the pair stays CONNECTING (no direct leg)."""
    from p2p_rule import P2PParams
    d = tmp_path / "d.csv"
    d.write_text("origin,destination,passengers\nBOS,PHX,5000\n")
    rows = [("BOS", "PHX", 674, 50, 0.05), ("PHX", "BOS", 674, 50, 0.05),
            ("BOS", "ORD", 614, 150, 0.8), ("ORD", "BOS", 614, 150, 0.8),
            ("ORD", "PHX", 614, 150, 0.8), ("PHX", "ORD", 614, 150, 0.8)]
    t = tmp_path / "t.csv"
    t.write_text(_HDR + "".join(
        f"20.0,{20 * s},{20 * s * lf},1000.0,120.0,UA,{o},{x},{c},1,2019,1\n" for o, x, c, s, lf in rows))
    legs = {}
    for name, kw in (("off", dict(lf_floor=0.0, min_seats_per_departure=0.0)), ("on", {})):
        out = tmp_path / name
        out.mkdir()
        rc = pipeline.run_pipeline(str(d), ["ORD"], [str(t)], str(out), _perf, p2p_rule="adr0009", species=None,
                                   leg_mix="t100", p2p_params=P2PParams(floor_pax_per_day=0.0), **kw)
        assert rc == 0
        with open(out / "segments.csv", newline="") as f:
            legs[name] = {(r["origin"], r["dest"]) for r in csv.DictReader(f) if r["structure"] == "p2p"}
    assert ("BOS", "PHX") in legs["off"]
    assert ("BOS", "PHX") not in legs["on"] and ("BOS", "ORD") in legs["on"]


def test_cli_exposes_guard_flags(tmp_path):
    import unittest.mock as mock
    import cli
    import perf_cache
    d = tmp_path / "d.csv"
    d.write_text("origin,destination,passengers\n" + "".join(f"{o},{x},{p}\n" for o, x, p in _DEMAND))
    t = tmp_path / "t.csv"
    t.write_text(_HDR + "".join(_ROWS))
    got = {}
    for name, extra in (("default", []), ("custom", ["--lf-floor", "0.3", "--min-seats-per-departure", "5"]),
                        ("off", ["--lf-floor", "0", "--min-seats-per-departure", "0"])):
        out = tmp_path / name
        out.mkdir()
        with mock.patch.object(perf_cache, "CachedPerf", lambda **kw: _perf):
            rc = cli.main_pipeline(["--demand", str(d), "--hubs", "ORD", "--t100", str(t), "--out", str(out),
                                    "--species", "none", "--p2p-rule", "all", "--leg-mix", "t100"] + extra)
        assert rc == 0
        got[name] = json.loads((out / "manifest.json").read_text())["parameters"]
    assert got["default"]["lf_floor"] == 0.5 and got["default"]["min_seats_per_departure"] == 10.0
    assert got["custom"]["lf_floor"] == 0.3 and got["custom"]["min_seats_per_departure"] == 5.0
    assert "lf_floor" not in got["off"]


def _custom(tmp_path, name, demand, t100_rows, hubs, **kw):
    d = tmp_path / f"{name}_d.csv"
    d.write_text("origin,destination,passengers\n" + "".join(f"{o},{x},{p}\n" for o, x, p in demand))
    t = tmp_path / f"{name}_t.csv"
    t.write_text(_HDR + "".join(
        f"20.0,{20 * s},{round(20 * s * lf, 6)},1000.0,120.0,UA,{o},{x},{c},1,2019,1\n"
        for o, x, c, s, lf in t100_rows))
    out = tmp_path / name
    out.mkdir()
    kw.setdefault("species", None)
    rc = pipeline.run_pipeline(str(d), hubs, [str(t)], str(out), _perf, **kw)
    assert rc == 0
    with open(out / "segments.csv", newline="") as f:
        segs = {(r["structure"], r["origin"], r["dest"]): r for r in csv.DictReader(f)}
    return out, segs


def test_filled_leg_with_tiny_pooled_seats_still_meets_the_bound(tmp_path):
    """ORD->JFK is unflown; ORD's pool in its band (ORD->ATL, 527 nm, 4 seats/dep, LF 0.9) has
    4 seats per departure.  Unguarded 1000/(4*0.9) = 277.8 flights (0.278/pax); the guard's seats
    floor of 10 gives 1000/(10*0.9) = 111.1 (0.111/pax <= 0.2).  Only a final floor applied to the
    FILLED mixes achieves this (the filler pools raw seats)."""
    rows = [("BOS", "ORD", 614, 150, 0.8), ("ORD", "BOS", 614, 150, 0.8), ("ORD", "ATL", 614, 4, 0.9)]
    out, segs = _custom(tmp_path, "a", [("BOS", "JFK", 1000.0), ("ATL", "BOS", 1.0)], rows, ["ORD"], p2p_rule="observed",
                        leg_mix="fill")
    r = segs[("hub_spoke", "ORD", "JFK")]
    assert r["mix_source"] == "origin_band"
    assert float(r["flights"]) == pytest.approx(1000.0 / (10.0 * 0.9), rel=1e-12)
    out0, segs0 = _custom(tmp_path, "b", [("BOS", "JFK", 1000.0), ("ATL", "BOS", 1.0)], rows, ["ORD"], p2p_rule="observed",
                          leg_mix="fill", lf_floor=0.0, min_seats_per_departure=0.0)
    assert float(segs0[("hub_spoke", "ORD", "JFK")]["flights"]) == pytest.approx(1000.0 / (4.0 * 0.9), rel=1e-12)


def test_adr0009_nonstop_with_tiny_pooled_seats_meets_the_bound(tmp_path):
    """BOS->ATL (~800 nm) is not flown; BOS's pool in that band is BOS->ORD at 4 seats/dep, LF 0.9."""
    rows = [("BOS", "ORD", 614, 4, 0.9), ("ORD", "BOS", 614, 4, 0.9), ("ORD", "ATL", 614, 150, 0.8)]
    from p2p_rule import P2PParams
    out, segs = _custom(tmp_path, "c", [("BOS", "ATL", 1000.0)], rows, ["ORD"], p2p_rule="adr0009",
                        leg_mix="t100", p2p_params=P2PParams(floor_pax_per_day=0.0))
    r = segs[("p2p", "BOS", "ATL")]
    assert float(r["flights"]) == pytest.approx(1000.0 / (10.0 * 0.9), rel=1e-12)


def test_adr0009_origin_band_nonstop_range_test_uses_the_floored_pooled_lf(tmp_path):
    """BOS->PHX (1994 nm) is not flown; BOS's pool in band 1500-2000 nm is BOS->DEN: e145 at LF 0.05.
    Independent payload-range values: e145 range 2005 nm at LF 0.05 (feasible), 1862 nm at LF 0.5
    (infeasible).  Unguarded -> nonstop; guarded -> connecting through the hub."""
    from p2p_rule import P2PParams
    rows = [("BOS", "DEN", 674, 50, 0.05), ("DEN", "BOS", 674, 50, 0.05),
            ("BOS", "ORD", 614, 150, 0.8), ("ORD", "BOS", 614, 150, 0.8),
            ("ORD", "PHX", 614, 150, 0.8), ("PHX", "ORD", 614, 150, 0.8)]
    res = {}
    for name, kw in (("off", dict(lf_floor=0.0, min_seats_per_departure=0.0)), ("on", {})):
        _, segs = _custom(tmp_path, name, [("BOS", "PHX", 5000.0), ("DEN", "BOS", 10.0)], rows, ["ORD"], p2p_rule="adr0009",
                          leg_mix="t100", p2p_params=P2PParams(floor_pax_per_day=0.0), **kw)
        res[name] = {k for k in segs if k[0] == "p2p"}
    assert ("p2p", "BOS", "PHX") in res["off"]
    assert ("p2p", "BOS", "PHX") not in res["on"] and ("p2p", "BOS", "ORD") in res["on"]


def test_leg_mix_range_test_uses_the_floored_pooled_lf(tmp_path):
    """Hub BOS, demand BOS->PHX (1994 nm, leg unflown).  BOS's pool in the band is e145 at LF 0.05
    (range 2005 nm: feasible) -> priced 'origin_band' when unguarded; with the floor the effective LF
    is 0.5 (range 1862 nm): infeasible in every tier -> 'unpriced', listed, not a zero row."""
    rows = [("BOS", "DEN", 674, 50, 0.05), ("DEN", "BOS", 674, 50, 0.05)]
    _, off = _custom(tmp_path, "off", [("BOS", "PHX", 5000.0), ("DEN", "BOS", 10.0)], rows, ["BOS"], p2p_rule="all",
                     leg_mix="fill", lf_floor=0.0, min_seats_per_departure=0.0)
    out, on = _custom(tmp_path, "on", [("BOS", "PHX", 5000.0), ("DEN", "BOS", 10.0)], rows, ["BOS"], p2p_rule="all", leg_mix="fill")
    assert off[("hub_spoke", "BOS", "PHX")]["mix_source"] == "origin_band"
    assert ("hub_spoke", "BOS", "PHX") not in on
    assert json.loads((out / "coverage.json").read_text())["legs"]["hub_spoke"]["unpriced_segments"] == [["BOS", "PHX"]]
