"""
NW-60: demand-responsive aircraft size on a leg (gauge.py; ADR 0015).

Scientific contract
-------------------
A leg has a REFERENCE state: a mix entry (type shares, seats per departure s_ref, load factor
LF_ref) flown at a REFERENCE traffic q_ref (its own T-100 passengers for a flown segment; for
a leg priced from a pool, the departure-weighted geometric mean traffic of the pool's segments).
The leg now carries q.  With r = q / q_ref and the band's calibrated elasticities beta (seats)
and gamma (load factor):

    LF*  = clip(LF_ref r^gamma, lf_lo, lf_hi)               (observed band range, ADR 0015)
    s*   = s_ref r^beta                                      (target seats per departure)
    flights = q / (s* LF*)  =>  frequency elasticity 1 - beta - gamma >= 0

The type mix that delivers s* is a piecewise-linear path over distributions
    K0 = reference mix (types verified infeasible at LF* dropped, only those that the change of
         LF made infeasible)
    K1 = the feasible pool types on the required side of s_ref, weighted by pool departures
    K2 = the extreme feasible type (largest if s* > s_ref, smallest otherwise)
and s* is clamped to what the path can reach.  Pool = the leg's origin's T-100 departures in the
leg's stage-length band; the network-wide band pool is used for the direction in which the
origin has no feasible type (documented fallback, as leg_mix).  Types must pass the ADR 0009
payload-range check at (s_t x LF*).  r = 1 returns the reference entry unchanged.

Toy world (1-D coordinates, nm = |dx|; payload-range of test_leg_mix: S 50 seats short-range
model, M/L long-range models; reserves zero).  Origin O, band 2 (500-750 nm):
    O->A 600 nm   S 40 deps, M 40 deps (50/100 seats, LF 0.8)  => q_ref = 0.8 x 6000 = 4800
    O->B 620 nm   L 20 deps (150 seats, LF 0.8)               => pax 2400
  origin pool (O, band 2): S 40, M 40, L 20 (seats 50/100/150);
  O3 flies only S (10 deps, 50 seats, LF 0.8) on O3->C 600 nm; network band-2 pool: S 50, M 40, L 20.

Mistakes each test should catch
-------------------------------
  A. response applied at r = 1 (identity broken) or sign of the response wrong,
  B. mean seats of the returned entry not equal to the target (shares and seats inconsistent),
  C. types outside the feasible set (range) or outside observed types used; clamps ignored,
  D. LF outside the observed range,
  E. flights not monotone in traffic / elasticities over 1 (frequency elasticity negative),
  F. pool reference traffic not the departure-weighted geometric mean,
  G. input mixes mutated, non-deterministic output.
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

import gauge as g  # noqa: E402
import p2p_rule as pr  # noqa: E402
import payload_range as prng  # noqa: E402

R_GRID = [0.0, 100.0, 1000.0, 2000.0, 4000.0, 9000.0]
MF_GRID = [0.4, 0.7, 1.0]
_MODEL_OF = {"S": "short", "M": "long", "L": "long", "X": None}
_X = {"O": 0.0, "O3": 50000.0, "A": 600.0, "B": 620.0, "C": 50600.0, "D": 50600.0, "A13": 1300.0,
      "T600": 600.0}


def _range_model():
    def spec(mtow, oew, mfc, k):
        return {"mtow_kg": mtow, "oew_kg": oew, "mfc_kg": mfc, "mlw_kg": mtow, "cruise_mach": 0.7,
                "fuel_kg": [[k * R * mf for mf in MF_GRID] for R in R_GRID]}
    table = {"R_nm": R_GRID, "mass_fraction": MF_GRID,
             "models": {"short": spec(20000.0, 12000.0, 5000.0, 4.0),
                        "long": spec(80000.0, 40000.0, 25000.0, 10.0)}}
    return prng.RangeModel(table, prng.RangeParams(reserve_alternate_nm=0.0, reserve_hold_min=0.0,
                                                   contingency_frac=0.0))


def _dist(a, b):
    return abs(_X[a] - _X[b])


def _ts(deps, spd, lf):
    return pr.TypeStat(deps=deps, seats=deps * spd, pax=deps * spd * lf)


def _entry(stats):
    deps = sum(s.deps for s in stats.values())
    seats = sum(s.seats for s in stats.values())
    pax = sum(s.pax for s in stats.values())
    return {"shares": {c: s.deps / deps for c, s in stats.items()}, "seats_per_departure": seats / deps,
            "load_factor": pax / seats, "_total_departures": deps}


# T-100 of the toy world
_STATS = {
    ("O", "A"): {"S": _ts(40, 50, 0.8), "M": _ts(40, 100, 0.8)},
    ("O", "B"): {"L": _ts(20, 150, 0.8)},
    ("O3", "C"): {"S": _ts(10, 50, 0.8)},
}
_MIX = {s: _entry(v) for s, v in _STATS.items()}
EDGES = pr.DEFAULT_BAND_EDGES_NM          # band 2 = [500, 750)


def _params(beta=0.5, gamma=0.0, lf_range=(0.5, 0.9), scale=1.0):
    nb = len(EDGES) + 1
    return g.GaugeParams(band_edges_nm=EDGES, seats_elasticity=(beta,) * nb, lf_elasticity=(gamma,) * nb,
                         lf_range=((lf_range),) * nb, scale=scale)


def _ctx(params=None):
    return g.GaugeContext(range_model=_range_model(), p2p_params=pr.P2PParams(), model_for_code=_MODEL_OF.get,
                          params=params or _params())


def _pools():
    ob = pr._origin_band_mixes(_MIX, _STATS, _dist, EDGES)
    return ob, g.network_band_pools(ob)


def _respond(q_ratio, *, origin="O", seg=("O", "A"), d=600.0, params=None, q_ref=4800.0, entry=None,
             ref_types=None):
    ob, net = _pools()
    band = pr.band_index(d, EDGES)
    return g.respond_entry(
        _ctx(params), entry if entry is not None else _MIX[seg],
        ref_types if ref_types is not None else _STATS[seg], q_ref, q_ref * q_ratio, d,
        origin_pool=ob.get(origin, {}).get(band), network_pool=net.get(band))


# ── identity and hand values ────────────────────────────────────────────────

def test_equal_traffic_returns_the_reference_entry_unchanged():
    e, info = _respond(1.0)
    assert e == _MIX[("O", "A")]
    assert info["action"] == "identity"
    # also at an extreme parameter set: identity does not depend on the elasticities
    e, _ = _respond(1.0, params=_params(beta=1.0, gamma=0.0))
    assert e == _MIX[("O", "A")]


def test_upsize_hand_values_interpolated_between_reference_and_larger_pool_types():
    """beta .5, r = 16/9: s* = 75 x 4/3 = 100.  K1 = {M 40, L 20} -> weights 2/3, 1/3, mean 350/3.
    lambda = (100-75)/(350/3-75) = 0.6 ; S = .5 x .4 = .2 ; M = .5 x .4 + .6 x 2/3 = .6 ; L = .6/3 = .2."""
    e, info = _respond(16 / 9)
    assert e["shares"]["S"] == pytest.approx(0.2) and e["shares"]["M"] == pytest.approx(0.6)
    assert e["shares"]["L"] == pytest.approx(0.2)
    assert e["seats_per_departure"] == pytest.approx(100.0)
    assert sum(e["shares"].values()) == pytest.approx(1.0)
    assert sum(s * {"S": 50, "M": 100, "L": 150}[c] for c, s in e["shares"].items()) == pytest.approx(100.0)
    assert e["load_factor"] == pytest.approx(0.8)
    assert info["action"] == "up" and info["limited_by"] is None and info["pool_tier"] == "origin"


def test_upsize_beyond_the_pool_is_clamped_to_the_largest_feasible_type():
    """r = 4: s* = 150 = the largest type: shares {L: 1}.  r = 16 asks for 300: still {L: 1}, 150 seats,
    and the report says the types limited it."""
    e, info = _respond(4.0)
    assert e["shares"] == {"L": pytest.approx(1.0)} and e["seats_per_departure"] == pytest.approx(150.0)
    e, info = _respond(16.0)
    assert e["shares"] == {"L": pytest.approx(1.0)} and e["seats_per_departure"] == pytest.approx(150.0)
    assert info["limited_by"] == "types" and info["seat_target"] == pytest.approx(300.0)


def test_downsize_hand_values_and_floor_at_the_smallest_type():
    """r = 25/36: s* = 75 x 5/6 = 62.5.  K1 = {S} (only type below 75), mean 50.
    lambda = (75-62.5)/(75-50) = .5 -> S = .25 + .5 = .75, M = .25 (mean 62.5).  r = 1/4: s* = 37.5 < 50:
    {S: 1}, seats 50."""
    e, _ = _respond(25 / 36)
    assert e["shares"]["S"] == pytest.approx(0.75) and e["shares"]["M"] == pytest.approx(0.25)
    assert e["seats_per_departure"] == pytest.approx(62.5)
    e, info = _respond(0.25)
    assert e["shares"] == {"S": pytest.approx(1.0)} and e["seats_per_departure"] == pytest.approx(50.0)
    assert info["limited_by"] == "types" and info["action"] == "down"


def test_origin_without_a_larger_type_borrows_the_network_band_pool():
    """O3 flies only S (50 seats).  r = 4: s* = 100.  Origin pool has nothing larger -> network band-2
    pool: M 40, L 20 above 50 seats (mean 350/3).  lambda = (100-50)/(350/3-50) = 0.75:
    S .25, M .75 x 2/3 = .5, L .75/3 = .25 (mean 12.5 + 50 + 37.5 = 100)."""
    ent = {"shares": {"S": 1.0}, "seats_per_departure": 50.0, "load_factor": 0.8, "_total_departures": 10.0}
    e, info = _respond(4.0, origin="O3", seg=("O3", "C"), q_ref=400.0, entry=ent)
    assert e["shares"]["S"] == pytest.approx(0.25) and e["shares"]["M"] == pytest.approx(0.5)
    assert e["shares"]["L"] == pytest.approx(0.25)
    assert info["pool_tier"] == "network"


def test_downsizing_is_blocked_when_the_smaller_type_cannot_fly_the_stage():
    """At 1300 nm the toy S (range ~1204 nm at LF 0.8) is infeasible, so a thin leg cannot shrink
    to it: the reference entry (M) is kept and the report says range limited it."""
    rm = _range_model()
    assert not rm.feasible("short", 50 * 0.8 * rm.params.passenger_kg, 1300.0)
    stats = {("O", "A13"): {"M": _ts(30, 100, 0.8)}, ("O", "B13"): {"S": _ts(30, 50, 0.8)}}
    _X["B13"] = 1300.0
    ob = pr._origin_band_mixes({k: _entry(v) for k, v in stats.items()}, stats, _dist, EDGES)
    net = g.network_band_pools(ob)
    ent = _entry(stats[("O", "A13")])
    e, info = g.respond_entry(_ctx(), ent, stats[("O", "A13")], 1000.0, 100.0, 1300.0,
                              origin_pool=ob["O"][4], network_pool=net[4])
    assert e["shares"] == {"M": pytest.approx(1.0)} and e["seats_per_departure"] == pytest.approx(100.0)
    assert info["limited_by"] == "range"


# ── load factor ──────────────────────────────────────────────────────────────

def test_load_factor_responds_and_is_clipped_to_the_observed_band_range():
    p = _params(beta=0.0, gamma=0.1, lf_range=(0.5, 0.9))
    e, _ = _respond(16 / 9, params=p)
    assert e["load_factor"] == pytest.approx(0.8 * (16 / 9) ** 0.1)
    e, info = _respond(1e6, params=p)
    assert e["load_factor"] == pytest.approx(0.9) and info["lf_clipped"]
    e, info = _respond(1e-6, params=p)
    assert e["load_factor"] == pytest.approx(0.5) and info["lf_clipped"]


def test_zero_scale_freezes_seats_and_load_factor():
    e, _ = _respond(7.0, params=_params(beta=0.5, gamma=0.1, scale=0.0))
    assert e["shares"] == _MIX[("O", "A")]["shares"]
    assert e["seats_per_departure"] == pytest.approx(75.0) and e["load_factor"] == pytest.approx(0.8)


# ── reference traffic of a pool ──────────────────────────────────────────────

def test_pool_reference_traffic_is_the_departure_weighted_geometric_mean():
    """Origin O band 2: O->A pax 4800 (80 deps), O->B pax 2400 (20 deps):
    q_ref = 4800^0.8 x 2400^0.2 = 4800 x 0.5^0.2."""
    ref = g.pool_reference_traffic(_MIX, _STATS, _dist, EDGES)
    assert ref["origin"]["O"][2] == pytest.approx(4800.0 * 0.5 ** 0.2, rel=1e-12)
    # network band 2: add O3->C (600 nm; 10 deps, pax 0.8 x 500 = 400):
    expected = math.exp((80 * math.log(4800) + 20 * math.log(2400) + 10 * math.log(400)) / 110)
    assert ref["network"][2] == pytest.approx(expected, rel=1e-12)


# ── properties ───────────────────────────────────────────────────────────────

def test_property_entries_valid_monotone_and_within_observed_types():
    rng = random.Random(3)
    observed_types = {"S", "M", "L"}
    for _ in range(80):
        beta = rng.uniform(0.0, 0.8)
        gamma = rng.uniform(0.0, 1.0 - beta)
        p = _params(beta=beta, gamma=gamma, lf_range=(0.55, 0.85))
        rs = sorted(math.exp(rng.uniform(-4, 4)) for _ in range(6))
        prev = None
        for r in rs:
            e, info = _respond(r, params=p)
            assert math.isclose(sum(e["shares"].values()), 1.0, rel_tol=1e-12)
            assert all(v >= -1e-15 for v in e["shares"].values())
            assert set(e["shares"]) <= observed_types
            assert 50.0 - 1e-9 <= e["seats_per_departure"] <= 150.0 + 1e-9
            assert 0.55 - 1e-12 <= e["load_factor"] <= 0.85 + 1e-12
            # the entry's mean seats equals the sum of share x type seats (shares/seats consistent)
            seats_of = {"S": 50, "M": 100, "L": 150}
            assert e["seats_per_departure"] == pytest.approx(sum(s * seats_of[c] for c, s in e["shares"].items()))
            flights = 4800.0 * r / (e["seats_per_departure"] * e["load_factor"])
            if prev is not None:
                assert e["seats_per_departure"] >= prev[0] - 1e-9          # gauge never shrinks with traffic
                assert e["load_factor"] >= prev[1] - 1e-12
                assert flights >= prev[2] - 1e-9                           # frequency elasticity >= 0
            prev = (e["seats_per_departure"], e["load_factor"], flights)


def test_inputs_not_mutated_and_output_is_deterministic():
    ob, net = _pools()
    snap = (copy.deepcopy(_MIX), copy.deepcopy(ob))
    a, _ = _respond(2.0)
    b, _ = _respond(2.0)
    assert a == b
    assert snap == (_MIX, ob)


def test_params_validation_and_round_trip():
    p = _params(beta=0.3, gamma=0.05)
    assert g.GaugeParams.from_dict(p.as_dict()) == p
    nb = len(EDGES) + 1
    bad = [dict(seats_elasticity=(-0.1,) * nb), dict(seats_elasticity=(0.8,) * nb, lf_elasticity=(0.3,) * nb),
           dict(lf_range=((0.9, 0.5),) * nb), dict(lf_range=((0.5, 1.2),) * nb), dict(scale=-1.0),
           dict(seats_elasticity=(0.3,) * (nb - 1)), dict(scale=float("nan"))]
    for kw in bad:
        args = dict(band_edges_nm=EDGES, seats_elasticity=(0.3,) * nb, lf_elasticity=(0.05,) * nb,
                    lf_range=((0.5, 0.9),) * nb)
        args.update(kw)
        with pytest.raises(ValueError):
            g.GaugeParams(**args)


def test_default_parameter_file_loads_and_is_admissible():
    p = g.GaugeParams.from_file()
    assert len(p.seats_elasticity) == len(p.band_edges_nm) + 1
    assert all(b >= 0 and c >= 0 and b + c <= 1 + 1e-9 for b, c in zip(p.seats_elasticity, p.lf_elasticity))
