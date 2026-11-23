"""
NW-57: guard against degenerate T-100 load factors inflating flight counts.

Scientific contract
-------------------
network_perf flies  flights = pax / (seats_per_departure x load_factor).  The T-100
load factor of a segment is a property of the traffic observed on it; routed demand
that differs from it (hub<->spoke legs fed by rerouted demand, tiny samples) must not
inherit a near-zero observed LF.  The rule (parameters ``lf_floor`` and
``min_seats_per_departure``, both varied in NW-46):

    effective LF    = max(observed LF, lf_floor)
    effective seats = max(observed seats/departure, min_seats_per_departure)
    flights per passenger = 1 / (effective seats x effective LF)
                          <= B = 1 / (lf_floor x min_seats_per_departure)

so B is a stated bound that holds for EVERY segment by construction.  lf_floor = 0 and
min_seats = 0 switch the guard off (legacy numbers).

Mistakes each test should catch
-------------------------------
  A. floor applied the wrong way (min instead of max) or to the wrong quantity,
  B. a segment above the floor modified (the guard must be inactive there),
  C. input mix mutated, shares/_total_departures changed,
  D. bound not honoured (property over random mixes), parameters not validated,
  E. TTN->PHL (real 2019 Q1 numbers) still inflated: 205,600 flights for 82,240 pax.
"""
from __future__ import annotations

import copy
import math
import pathlib
import random
import sys

import pytest

_SRC = pathlib.Path(__file__).resolve().parent.parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import lf_guard as G  # noqa: E402
from networks import RouteFlow  # noqa: E402
from network_perf import network_perf  # noqa: E402


def _e(spd, lf, deps=10.0):
    return {"shares": {"614": 1.0}, "seats_per_departure": spd, "load_factor": lf, "_total_departures": deps}


def test_bound_is_one_over_product_hand_values():
    assert G.flights_per_passenger_bound(0.5, 10.0) == pytest.approx(0.2)
    assert G.flights_per_passenger_bound(0.25, 8.0) == pytest.approx(0.5)
    assert math.isinf(G.flights_per_passenger_bound(0.0, 10.0))
    assert math.isinf(G.flights_per_passenger_bound(0.5, 0.0))


def test_ttn_phl_hand_value():
    # TTN->PHL, 27Q, real 2019 Q1: 5 deps, 62 seats, 2 pax -> spd 12.4, LF 2/62.
    mix = {("TTN", "PHL"): _e(12.4, 2 / 62, deps=5.0)}
    g, _ = G.floor_mix(mix, lf_floor=0.5, min_seats=10.0)
    e = g[("TTN", "PHL")]
    assert e["load_factor"] == 0.5 and e["seats_per_departure"] == 12.4
    legacy = 82240 / (12.4 * (2 / 62))
    assert legacy == pytest.approx(205600.0)                       # the reported pathology
    assert 82240 / (e["seats_per_departure"] * e["load_factor"]) == pytest.approx(82240 / 6.2)


def test_floor_is_max_not_min_and_inactive_above_the_floor():
    mix = {("A", "B"): _e(100.0, 0.8), ("A", "C"): _e(100.0, 0.2), ("A", "D"): _e(4.0, 0.9)}
    g, _ = G.floor_mix(mix, lf_floor=0.5, min_seats=10.0)
    assert g[("A", "B")] == mix[("A", "B")]                         # above both floors: untouched
    assert g[("A", "C")]["load_factor"] == 0.5 and g[("A", "C")]["seats_per_departure"] == 100.0
    assert g[("A", "D")]["seats_per_departure"] == 10.0 and g[("A", "D")]["load_factor"] == 0.9
    assert g[("A", "C")]["shares"] == mix[("A", "C")]["shares"]
    assert g[("A", "C")]["_total_departures"] == mix[("A", "C")]["_total_departures"]


def test_input_not_mutated_and_idempotent():
    mix = {("A", "B"): _e(5.0, 0.05), ("A", "C"): _e(100.0, 0.9)}
    snap = copy.deepcopy(mix)
    g, _ = G.floor_mix(mix, lf_floor=0.5, min_seats=10.0)
    assert mix == snap
    g2, _ = G.floor_mix(g, lf_floor=0.5, min_seats=10.0)
    assert g2 == g


def test_zero_parameters_switch_the_guard_off():
    mix = {("A", "B"): _e(5.0, 0.05)}
    g, rep = G.floor_mix(mix, lf_floor=0.0, min_seats=0.0)
    assert g == mix
    assert rep == {"lf_floor": 0.0, "min_seats_per_departure": 0.0,
                   "bound_flights_per_passenger": math.inf, "segments_lf_floored": 0,
                   "segments_seats_floored": 0}


@pytest.mark.parametrize("lf,seats", [(-0.1, 10), (1.1, 10), (float("nan"), 10), (0.5, -1), (0.5, float("inf")),
                                      (0.5, float("nan"))])
def test_invalid_parameters_rejected(lf, seats):
    with pytest.raises(ValueError):
        G.floor_mix({("A", "B"): _e(50.0, 0.8)}, lf_floor=lf, min_seats=seats)


def test_report_counts_floored_segments_and_passenger_legs_hand_values():
    mix = {("A", "B"): _e(5.0, 0.05), ("A", "C"): _e(100.0, 0.2), ("A", "D"): _e(100.0, 0.9)}
    routes = [RouteFlow("A", "B", ("A", "B"), 10.0), RouteFlow("A", "C", ("A", "C"), 30.0),
              RouteFlow("A", "D", ("A", "D"), 60.0)]
    g, params = G.floor_mix(mix, lf_floor=0.5, min_seats=10.0)
    rep = G.guard_report(routes, mix, g, params)
    assert rep["segments_total"] == 3
    assert rep["segments_lf_floored"] == 2 and rep["segments_seats_floored"] == 1
    assert rep["segments_floored"] == 2                             # B (both) and C (lf)
    assert rep["passenger_legs_floored"] == pytest.approx(40.0)
    assert rep["passenger_leg_share_floored"] == pytest.approx(0.4)
    # B: 10 / (10 * 0.5) = 2; C: 30/(100*.5)=0.6; D: 60/(90) -> max flights/pax = 2/10 = 0.2
    assert rep["max_flights_per_passenger"] == pytest.approx(0.2)
    assert rep["bound_flights_per_passenger"] == pytest.approx(0.2)


def test_property_bound_holds_for_every_segment_of_random_mixes_through_network_perf():
    rng = random.Random(3)
    for trial in range(40):
        lf_floor = rng.choice([0.2, 0.5, 0.7, 1.0])
        min_seats = rng.choice([1.0, 5.0, 10.0, 30.0])
        mix, routes = {}, []
        for i in range(25):
            lf = 10 ** rng.uniform(-4, 0)
            spd = 10 ** rng.uniform(-1, 2.5)
            mix[("O", f"D{i}")] = _e(spd, lf)
            routes.append(RouteFlow("O", f"D{i}", ("O", f"D{i}"), 10 ** rng.uniform(0, 5)))
        g, params = G.floor_mix(mix, lf_floor=lf_floor, min_seats=min_seats)
        res = network_perf(routes, g, lambda c, d: {"fuel_kg": 1.0, "nox_kg": 1.0}, lambda a, b: 100.0)
        bound = G.flights_per_passenger_bound(lf_floor, min_seats)
        for seg, r in res["segments"].items():
            assert r["flights"] / r["passengers"] <= bound * (1 + 1e-12)
            lo = mix[seg]
            assert g[seg]["load_factor"] >= lo["load_factor"] and g[seg]["seats_per_departure"] >= lo["seats_per_departure"]
        rep = G.guard_report(routes, mix, g, params)
        assert rep["max_flights_per_passenger"] <= bound * (1 + 1e-12)


def test_flooring_never_increases_flights_or_fuel_property():
    rng = random.Random(11)
    mix = {("O", f"D{i}"): _e(10 ** rng.uniform(-1, 2.5), 10 ** rng.uniform(-4, 0)) for i in range(40)}
    routes = [RouteFlow("O", f"D{i}", ("O", f"D{i}"), 100.0) for i in range(40)]
    perf = lambda c, d: {"fuel_kg": 7.0, "nox_kg": 1.0}
    a = network_perf(routes, mix, perf, lambda a, b: 1.0)
    for fl in (0.1, 0.5, 0.9):
        g, _ = G.floor_mix(mix, lf_floor=fl, min_seats=10.0)
        b = network_perf(routes, g, perf, lambda a, b: 1.0)
        assert b["total_fuel_kg"] <= a["total_fuel_kg"] * (1 + 1e-12)
