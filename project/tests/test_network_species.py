"""
Tests (NW-40, AC#1/#3): per-segment, per-species, per-phase aggregation in network_perf.

Contract
--------
* If perf() returns ``species_kg`` {sp: {"LTO","CCD"}} and ``fuel_phase_kg``, then
  every segment row carries the same flights-weighted, share-weighted species
  masses, and the network totals are the sum over segments (additive).
* Existing keys (fuel_kg, nox_kg, totals) are unchanged when perf returns none.
* Totals are relabelling-invariant, linear in demand (doubling), invariant to
  splitting an OD flow, and LTO + CCD of each species equals the all-phase sum.
Hand calculation uses a fake perf so expected numbers are independent of OpenAP.
"""
from __future__ import annotations

import math

import pytest

from networks import RouteFlow
from network_perf import network_perf, segment_loads
import distance as _dist

# fake perf: A -> HC LTO 1.0 kg CCD 0.001*d ; B -> double.  nvPM, SO2 likewise scaled.
_K = {"A": 1.0, "B": 2.0}


def _perf(code, d):
    if code not in _K:
        return None
    k = _K[code]
    sp = {
        "NOx": {"LTO": 3.0 * k, "CCD": 0.01 * d * k},
        "HC": {"LTO": 1.0 * k, "CCD": 0.001 * d * k},
        "nvPM": {"LTO": 0.1 * k, "CCD": 0.0001 * d * k},
    }
    fuel = {"LTO": 100.0 * k, "CCD": 1.0 * d * k}
    return {"fuel_kg": fuel["LTO"] + fuel["CCD"], "nox_kg": sp["NOx"]["LTO"] + sp["NOx"]["CCD"],
            "fuel_phase_kg": fuel, "species_kg": sp}


def _mix(segs, shares=None, spd=100.0, lf=0.8):
    shares = shares or {"A": 0.5, "B": 0.5}
    return {s: {"shares": dict(shares), "seats_per_departure": spd, "load_factor": lf,
                "_total_departures": 10.0} for s in segs}


def _dist_fn(a, b):
    return _dist.distance_nm(a, b)


def _routes():
    return [RouteFlow("BOS", "SFO", ("BOS", "ORD", "SFO"), 160.0),
            RouteFlow("BOS", "ORD", ("BOS", "ORD"), 80.0)]


def test_segment_hand_calculation_all_species_and_phases():
    """Golden, rel 1e-12.  Segment BOS->ORD carries 240 pax; flights = 240/(100*0.8) = 3.
    Shares A .5, B .5 -> mean multiplier k = 1.5.  d = distance BOS-ORD.
        HC  LTO = 3 * 1.5 * 1.0           = 4.5 kg
        HC  CCD = 3 * 1.5 * 0.001 d
        fuel LTO = 3 * 1.5 * 100          = 450 kg
    Catches missing flights factor, missing share weighting, phase mixup."""
    r = _routes()
    res = network_perf(r, _mix(segment_loads(r)), _perf, _dist_fn)
    seg = res["segments"][("BOS", "ORD")]
    d = _dist.distance_nm("BOS", "ORD")
    assert seg["flights"] == pytest.approx(3.0, rel=1e-12)
    assert seg["species_kg"]["HC"]["LTO"] == pytest.approx(4.5, rel=1e-12)
    assert seg["species_kg"]["HC"]["CCD"] == pytest.approx(3 * 1.5 * 0.001 * d, rel=1e-12)
    assert seg["species_kg"]["nvPM"]["LTO"] == pytest.approx(3 * 1.5 * 0.1, rel=1e-12)
    assert seg["fuel_phase_kg"]["LTO"] == pytest.approx(450.0, rel=1e-12)


def test_totals_are_sum_over_segments_for_every_species_phase():
    """Additivity, rel 1e-12: total[sp][ph] == sum over segment rows."""
    r = _routes()
    res = network_perf(r, _mix(segment_loads(r)), _perf, _dist_fn)
    for sp in ("NOx", "HC", "nvPM"):
        for ph in ("LTO", "CCD"):
            tot = sum(s["species_kg"][sp][ph] for s in res["segments"].values())
            assert res["total_species_kg"][sp][ph] == pytest.approx(tot, rel=1e-12)
    for ph in ("LTO", "CCD"):
        assert res["total_fuel_phase_kg"][ph] == pytest.approx(
            sum(s["fuel_phase_kg"][ph] for s in res["segments"].values()), rel=1e-12)


def test_lto_plus_ccd_equals_existing_scalar_totals():
    """Consistency, rel 1e-12: legacy total_nox_kg / total_fuel_kg == LTO+CCD."""
    r = _routes()
    res = network_perf(r, _mix(segment_loads(r)), _perf, _dist_fn)
    assert res["total_nox_kg"] == pytest.approx(sum(res["total_species_kg"]["NOx"].values()), rel=1e-12)
    assert res["total_fuel_kg"] == pytest.approx(sum(res["total_fuel_phase_kg"].values()), rel=1e-12)


def test_doubling_demand_doubles_every_species_phase():
    """Metamorphic, rel 1e-12 (fluid flights are linear in passengers)."""
    r1 = _routes()
    r2 = [RouteFlow(x.origin, x.destination, x.route, 2 * x.passengers) for x in r1]
    a = network_perf(r1, _mix(segment_loads(r1)), _perf, _dist_fn)
    b = network_perf(r2, _mix(segment_loads(r2)), _perf, _dist_fn)
    for sp, ph in a["total_species_kg"].items():
        for k, v in ph.items():
            assert b["total_species_kg"][sp][k] == pytest.approx(2 * v, rel=1e-12)


def test_split_od_flow_gives_same_species_totals():
    """Metamorphic, rel 1e-12: splitting 160 pax into 60+100 on the same route."""
    whole = [RouteFlow("BOS", "SFO", ("BOS", "ORD", "SFO"), 160.0)]
    split = [RouteFlow("BOS", "SFO", ("BOS", "ORD", "SFO"), 60.0),
             RouteFlow("BOS", "SFO", ("BOS", "ORD", "SFO"), 100.0)]
    a = network_perf(whole, _mix(segment_loads(whole)), _perf, _dist_fn)
    b = network_perf(split, _mix(segment_loads(split)), _perf, _dist_fn)
    for sp, ph in a["total_species_kg"].items():
        for k, v in ph.items():
            assert b["total_species_kg"][sp][k] == pytest.approx(v, rel=1e-12)


def test_relabelling_invariance_of_species_totals_and_segment_rows():
    """Metamorphic, rel 1e-12: rename airports consistently (routes, mix keys,
    distance fn) -> identical totals, and segment rows map 1:1 under the rename."""
    r = _routes()
    mix = _mix(segment_loads(r))
    a = network_perf(r, mix, _perf, _dist_fn)
    ren = {"BOS": "Q1", "ORD": "ZZZZ", "SFO": "k"}
    inv = {v: k for k, v in ren.items()}
    r2 = [RouteFlow(ren[x.origin], ren[x.destination], tuple(ren[p] for p in x.route), x.passengers) for x in r]
    mix2 = {(ren[o], ren[d]): v for (o, d), v in mix.items()}
    b = network_perf(r2, mix2, _perf, lambda x, y: _dist_fn(inv[x], inv[y]))
    for sp, ph in a["total_species_kg"].items():
        for k, v in ph.items():
            assert b["total_species_kg"][sp][k] == pytest.approx(v, rel=1e-12)
    for (o, d), seg in a["segments"].items():
        s2 = b["segments"][(ren[o], ren[d])]
        for sp, ph in seg["species_kg"].items():
            for k, v in ph.items():
                assert s2["species_kg"][sp][k] == pytest.approx(v, rel=1e-12)


def test_unmapped_share_excluded_from_species_like_fuel():
    """Example, rel 1e-12: shares A .5 / X(unmapped) .5 -> species use only the A half
    (no renormalisation), identical rule to fuel."""
    r = [RouteFlow("BOS", "ORD", ("BOS", "ORD"), 80.0)]
    res = network_perf(r, _mix(segment_loads(r), shares={"A": 0.5, "X": 0.5}), _perf, _dist_fn)
    seg = res["segments"][("BOS", "ORD")]
    assert seg["unmapped_share"] == pytest.approx(0.5)
    assert seg["flights"] == pytest.approx(1.0)
    assert seg["species_kg"]["HC"]["LTO"] == pytest.approx(0.5 * 1.0, rel=1e-12)
    res_n = network_perf(r, _mix(segment_loads(r), shares={"A": 0.5, "X": 0.5}), _perf, _dist_fn, renormalise=True)
    assert res_n["segments"][("BOS", "ORD")]["species_kg"]["HC"]["LTO"] == pytest.approx(1.0, rel=1e-12)


def test_perf_without_species_keeps_legacy_output_and_no_species_keys():
    """Backward compat: a perf returning only fuel_kg/nox_kg behaves exactly as before
    and the result carries empty species totals (not KeyError, not silent zeros)."""
    def legacy(code, d):
        return {"fuel_kg": 10.0, "nox_kg": 1.0} if code in _K else None
    r = _routes()
    res = network_perf(r, _mix(segment_loads(r)), legacy, _dist_fn)
    assert res["total_species_kg"] == {}
    assert res["total_fuel_phase_kg"] == {}
    assert res["total_nox_kg"] == pytest.approx(1.0 * res["total_flights"], rel=1e-12)


def test_inconsistent_species_sets_between_aircraft_rejected():
    """Validation: aircraft A reports HC, B does not -> a silent partial sum would
    understate HC; must raise."""
    def bad(code, d):
        p = _perf(code, d)
        if code == "B" and p:
            del p["species_kg"]["HC"]
        return p
    r = [RouteFlow("BOS", "ORD", ("BOS", "ORD"), 80.0)]
    with pytest.raises(ValueError, match="species"):
        network_perf(r, _mix(segment_loads(r)), bad, _dist_fn)


def test_species_rows_long_format_sorted_and_complete():
    from flight_emissions import species_rows
    r = _routes()
    res = network_perf(r, _mix(segment_loads(r)), _perf, _dist_fn)
    rows = species_rows(res)
    # 2 segments x (fuel + 3 species) x 2 phases
    assert len(rows) == 2 * 4 * 2
    assert rows == sorted(rows, key=lambda t: (t[0], t[1])) or [t[:2] for t in rows] == sorted(t[:2] for t in rows)
    got = {(o, d, sp, ph): kg for o, d, sp, ph, kg in rows}
    assert got[("BOS", "ORD", "HC", "LTO")] == pytest.approx(4.5, rel=1e-12)
