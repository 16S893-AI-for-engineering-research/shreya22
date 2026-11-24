"""
NW-55: network_perf(ground=...) - ground (taxi/idle + APU) emissions per segment, per airport, in total.

Scientific contract
-------------------
Every flight of a segment (o, d) is one DEPARTURE at o and one ARRIVAL at d.  With
flights F = pax / (seats x LF) and mapped aircraft shares w_c:
    ground at o  = F x sum_c w_c x G(c, o, 'dep')        (kept as phase GND at o)
    ground at d  = F x sum_c w_c x G(c, d, 'arr')
where G is the injected per-movement function.  Flight-phase numbers (LTO/CCD, fuel_kg, nox_kg,
flights) must be IDENTICAL with and without ground.  Totals are additive: the sum over segments
of (dep + arr sides) = the sum over airports = total_ground, per species, and taxi + apu = total.

Toy (hand values, G is a fake with simple factors):
  A->B 100 pax, one type each: X share 0.6, Y share 0.4, 100 seats, LF 0.8  => F = 1.25
  G(c, airport, kind): fuel = base[c] x kindfac[kind] x apt[airport], base X=10 Y=20, dep 1 / arr 0.5,
       apt A=1 B=2; NOx = fuel/10; taxi share of fuel 0.75, APU 0.25.
  dep at A = 1.25 x (0.6x10 + 0.4x20) x 1   = 17.5 kg fuel
  arr at B = 1.25 x (0.6x10 + 0.4x20) x .5 x 2 = 17.5 kg fuel

Mistakes each test should catch: ground on the wrong airport, dep/arr swapped, unmapped codes given
ground, renormalise ignored, flights double-counted, additivity broken, flight numbers changed.
"""
from __future__ import annotations

import math
import pathlib
import random
import sys

import pytest

_SRC = pathlib.Path(__file__).resolve().parent.parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from network_perf import network_perf  # noqa: E402
from networks import RouteFlow  # noqa: E402

BASE = {"X": 10.0, "Y": 20.0}
KIND = {"dep": 1.0, "arr": 0.5}
APT = {"A": 1.0, "B": 2.0, "C": 3.0}


def _mv(fuel):
    sp = {"NOx": fuel / 10.0}
    tx = {"fuel_kg": 0.75 * fuel, "species_kg": {"NOx": 0.75 * fuel / 10.0}}
    ap = {"fuel_kg": 0.25 * fuel, "species_kg": {"NOx": 0.25 * fuel / 10.0}}
    return {"fuel_kg": fuel, "species_kg": sp, "taxi": tx, "apu": ap}


def ground(code, airport, kind):
    if code not in BASE:
        return None
    return _mv(BASE[code] * KIND[kind] * APT[airport])


def perf(code, d):
    if code not in BASE:
        return None
    return {"fuel_kg": 100.0 + d, "nox_kg": 1.0, "fuel_phase_kg": {"LTO": 10.0, "CCD": 90.0 + d},
            "species_kg": {"NOx": {"LTO": 0.4, "CCD": 0.6}}}


def _mix(shares, spd=100.0, lf=0.8):
    return {"shares": shares, "seats_per_departure": spd, "load_factor": lf, "_total_departures": 10.0}


def test_hand_values_dep_at_origin_arr_at_destination():
    routes = [RouteFlow("A", "B", ("A", "B"), 100.0)]
    mix = {("A", "B"): _mix({"X": 0.6, "Y": 0.4})}
    r = network_perf(routes, mix, perf, lambda a, b: 500.0, ground=ground)
    g = r["segments"][("A", "B")]["ground"]
    assert g["dep"]["fuel_kg"] == pytest.approx(17.5)
    assert g["arr"]["fuel_kg"] == pytest.approx(17.5)
    assert g["dep"]["species_kg"]["NOx"] == pytest.approx(1.75)
    assert g["dep"]["taxi"]["fuel_kg"] == pytest.approx(0.75 * 17.5)
    assert g["dep"]["apu"]["fuel_kg"] == pytest.approx(0.25 * 17.5)
    ap = r["ground_by_airport"]
    assert ap["A"]["departures"] == pytest.approx(1.25) and ap["A"]["arrivals"] == 0.0
    assert ap["B"]["arrivals"] == pytest.approx(1.25) and ap["B"]["departures"] == 0.0
    assert ap["A"]["fuel_kg"] == pytest.approx(17.5) and ap["B"]["fuel_kg"] == pytest.approx(17.5)
    assert r["total_ground"]["fuel_kg"] == pytest.approx(35.0)
    assert r["total_ground"]["species_kg"]["NOx"] == pytest.approx(3.5)
    assert r["total_ground"]["taxi"]["fuel_kg"] == pytest.approx(0.75 * 35.0)


def test_flight_phase_numbers_identical_with_and_without_ground():
    routes = [RouteFlow("A", "B", ("A", "B"), 100.0), RouteFlow("A", "C", ("A", "B", "C"), 60.0)]
    mix = {("A", "B"): _mix({"X": 0.6, "Y": 0.4}), ("B", "C"): _mix({"X": 1.0})}
    a = network_perf(routes, mix, perf, lambda x, y: 500.0)
    b = network_perf(routes, mix, perf, lambda x, y: 500.0, ground=ground)
    for k in ("total_fuel_kg", "total_nox_kg", "total_flights", "unmapped_share", "total_species_kg",
              "total_fuel_phase_kg", "by_class"):
        assert a[k] == b[k], k
    for seg, s in a["segments"].items():
        t = dict(b["segments"][seg])
        t.pop("ground")
        assert s == t
    assert "total_ground" not in a and "ground_by_airport" not in a
    assert all("ground" not in s for s in a["segments"].values())


def test_unmapped_share_gets_no_ground_and_renormalise_redistributes():
    routes = [RouteFlow("A", "B", ("A", "B"), 100.0)]
    mix = {("A", "B"): _mix({"X": 0.5, "Z": 0.5})}          # Z unmapped (perf and ground return None)
    r = network_perf(routes, mix, perf, lambda a, b: 500.0, ground=ground)
    assert r["segments"][("A", "B")]["ground"]["dep"]["fuel_kg"] == pytest.approx(1.25 * 0.5 * 10.0)
    rr = network_perf(routes, mix, perf, lambda a, b: 500.0, ground=ground, renormalise=True)
    assert rr["segments"][("A", "B")]["ground"]["dep"]["fuel_kg"] == pytest.approx(1.25 * 10.0)


def test_ground_returning_none_for_a_mapped_code_is_an_error_never_a_silent_zero():
    routes = [RouteFlow("A", "B", ("A", "B"), 100.0)]
    mix = {("A", "B"): _mix({"X": 1.0})}
    with pytest.raises(ValueError, match="ground"):
        network_perf(routes, mix, perf, lambda a, b: 500.0, ground=lambda c, ap, k: None)


def test_missing_segments_have_no_ground():
    routes = [RouteFlow("A", "B", ("A", "B"), 100.0)]
    r = network_perf(routes, {}, perf, lambda a, b: 500.0, ground=ground, allow_missing=True)
    assert r["total_ground"]["fuel_kg"] == 0.0 and r["ground_by_airport"] == {}


def test_property_segments_airports_and_totals_are_additive_and_taxi_plus_apu_is_total():
    rng = random.Random(5)
    nodes = ["A", "B", "C"]
    for _ in range(25):
        mix, routes = {}, []
        for o in nodes:
            for d in nodes:
                if o != d and rng.random() < 0.8:
                    w = rng.random()
                    mix[(o, d)] = _mix({"X": w, "Y": 1.0 - w} if rng.random() < 0.7 else {"X": 1.0},
                                       spd=rng.choice([50.0, 100.0, 180.0]), lf=rng.uniform(0.3, 1.0))
                    routes.append(RouteFlow(o, d, (o, d), rng.uniform(1.0, 1e4)))
        r = network_perf(routes, mix, perf, lambda a, b: 500.0, ground=ground)
        seg_f = math.fsum(s["ground"][side]["fuel_kg"] for s in r["segments"].values() for side in ("dep", "arr"))
        ap_f = math.fsum(a["fuel_kg"] for a in r["ground_by_airport"].values())
        tot = r["total_ground"]
        assert seg_f == pytest.approx(tot["fuel_kg"], rel=1e-12)
        assert ap_f == pytest.approx(tot["fuel_kg"], rel=1e-12)
        assert ap_f == pytest.approx(math.fsum(
            a["taxi"]["fuel_kg"] + a["apu"]["fuel_kg"] for a in r["ground_by_airport"].values()), rel=1e-12)
        assert tot["taxi"]["fuel_kg"] + tot["apu"]["fuel_kg"] == pytest.approx(tot["fuel_kg"], rel=1e-12)
        assert math.fsum(a["species_kg"]["NOx"] for a in r["ground_by_airport"].values()) == \
            pytest.approx(tot["species_kg"]["NOx"], rel=1e-12)
        # every flight departs once and arrives once
        assert math.fsum(a["departures"] for a in r["ground_by_airport"].values()) == \
            pytest.approx(r["total_flights"], rel=1e-12)
        assert math.fsum(a["arrivals"] for a in r["ground_by_airport"].values()) == \
            pytest.approx(r["total_flights"], rel=1e-12)


def test_property_ground_is_linear_in_passengers_and_zero_for_zero_passengers():
    mix = {("A", "B"): _mix({"X": 0.3, "Y": 0.7})}
    f = lambda p: network_perf([RouteFlow("A", "B", ("A", "B"), p)], mix, perf, lambda a, b: 1.0, ground=ground)
    assert f(0.0)["total_ground"]["fuel_kg"] == 0.0
    assert f(200.0)["total_ground"]["fuel_kg"] == pytest.approx(2.0 * f(100.0)["total_ground"]["fuel_kg"])
