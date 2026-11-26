"""
NW-63: selectable pooling of the ADR 0009 origin-band mix (p2p_rule.PoolBuilder, P2PParams.pool_*).

Scientific contract
-------------------
Default (pool_prior_departures = 0, pool_halfwidth_nm = 0) is EXACTLY the ADR 0009 rule: a leg of length d
takes the origin's T-100 departures on segments whose length is in d's stage-length band, pooled by type; the
network fallback pools all origins in that band.  Two optional, independent changes (neither is the default):

  prior   (pool_prior_departures = N0 > 0)   shrinkage: the origin's pool is added to the NETWORK pool of the same
          band scaled to N0 departures, so a pool of a handful of departures cannot be 100 % one rare type.
          Origins with no pool stay without one.  Large pools move by at most N0 / (N0 + deps).
  window  (pool_halfwidth_nm = h > 0)        overlapping bands: the pool of a leg of length d is the origin's segments
          within h nm of d, each with triangular weight 1 - |dist - d| / h applied to deps, seats and pax.  Band edges
          no longer matter for pooling (they still define the gauge bands).

Toy world (1-D, nm = |x_a - x_b|).  Types 'L' (150 seats) and 'M' (10 seats, a business-jet-like type) both
map to the 'long' toy aircraft so range never interferes with the pooling arithmetic.  Hand values below are
derived from the weights, not from the code under test.

Mistakes each test should catch
-------------------------------
  A. a non-default knob changes default output (default must equal the ADR 0009 pooling),
  B. prior weights wrong (network pool not scaled to N0, scaled by the wrong total, origin dropped),
  C. window weight wrong (not triangular, boundary included, segments outside h used, band ignored/used),
  D. a jump across a band edge persists in window mode (the thing the knob is for),
  E. shares not summing to one / infeasible type kept / pool invented for an origin without data,
  F. invalid parameters accepted; defaults not recorded unchanged in as_dict.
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

import leg_mix as lm  # noqa: E402
import p2p_rule as pr  # noqa: E402
import payload_range as prng  # noqa: E402
from networks import ODDemand  # noqa: E402

R_GRID = [0.0, 100.0, 1000.0, 2000.0, 4000.0, 9000.0]
MF_GRID = [0.4, 0.7, 1.0]


def _range_model():
    def spec(mtow, oew, mfc, k):
        return {"mtow_kg": mtow, "oew_kg": oew, "mfc_kg": mfc, "mlw_kg": mtow, "cruise_mach": 0.7,
                "fuel_kg": [[k * R * mf for mf in MF_GRID] for R in R_GRID]}
    table = {"R_nm": R_GRID, "mass_fraction": MF_GRID,
             "models": {"long": spec(80000.0, 40000.0, 25000.0, 10.0),
                        "short": spec(20000.0, 12000.0, 5000.0, 4.0)}}
    return prng.RangeModel(table, prng.RangeParams(reserve_alternate_nm=0.0, reserve_hold_min=0.0,
                                                   contingency_frac=0.0))


_MODEL_OF = {"L": "long", "M": "long", "S": "short"}
_X = {"O": 0.0, "Z": 50000.0, "H": 90000.0,
      "OA": 1480.0, "OB": 1520.0, "OC": 1300.0, "T1530": 1530.0, "T1499": 1499.0, "T1501": 1501.0,
      "ZB": 50000.0 + 1600.0, "ZC": 50000.0 + 1200.0}


def _dist(a, b):
    if a == "H":
        return abs(_X[b])
    return abs(_X[a] - _X[b])


def _stat(deps, spd, lf=0.8):
    return pr.TypeStat(deps=deps, seats=deps * spd, pax=deps * spd * lf)


def _entry(stats):
    deps = sum(s.deps for s in stats.values())
    seats = sum(s.seats for s in stats.values())
    pax = sum(s.pax for s in stats.values())
    return {"shares": {c: s.deps / deps for c, s in stats.items()}, "seats_per_departure": seats / deps,
            "load_factor": pax / seats, "_total_departures": deps}


# O flies: O-A 1480 nm (band 4 of the default edges): 100 deps of L;  O-B 1520 nm (band 5): ONE departure of M;
#          O-C 1300 nm (band 4): 40 deps of L.    Z flies Z-ZB 1600 nm (band 5): 99 deps of L.
_STATS = {
    ("O", "OA"): {"L": _stat(100, 150)},
    ("O", "OB"): {"M": _stat(1, 10)},
    ("O", "OC"): {"L": _stat(40, 150)},
    ("Z", "ZB"): {"L": _stat(99, 150)},
}
_MIX = {s: _entry(v) for s, v in _STATS.items()}


def _fill(legs, params):
    return lm.fill_leg_mixes(legs, _MIX, _STATS, distance_fn=_dist, range_model=_range_model(),
                             params=params, model_for_code=_MODEL_OF.get)


def _plan(demand, params):
    return pr.plan_p2p(demand, _MIX, _STATS, distance_fn=_dist, range_model=_range_model(),
                       params=params, model_for_code=_MODEL_OF.get)


# ------------------------------- defaults ---------------------------------------------------------------------

def test_defaults_are_off_and_not_recorded_so_default_manifests_are_unchanged():
    p = pr.P2PParams()
    assert p.pool_prior_departures == 0.0 and p.pool_halfwidth_nm == 0.0
    assert "pool_prior_departures" not in p.as_dict() and "pool_halfwidth_nm" not in p.as_dict()
    q = pr.P2PParams(pool_prior_departures=30.0, pool_halfwidth_nm=250.0).as_dict()
    assert q["pool_prior_departures"] == 30.0 and q["pool_halfwidth_nm"] == 250.0


@pytest.mark.parametrize("kw", [dict(pool_prior_departures=-1.0), dict(pool_halfwidth_nm=-5.0),
                                dict(pool_prior_departures=float("nan")), dict(pool_halfwidth_nm=float("inf"))])
def test_invalid_pool_parameters_are_rejected(kw):
    with pytest.raises(ValueError):
        pr.P2PParams(**kw)


def test_default_pooling_is_the_adr0009_band_pool_a_single_thin_departure_is_the_whole_mix():
    # Leg of 1530 nm is in band 5; O's band-5 pool is ONE departure of M -> 100 % M.  This is the ADR 0009 behaviour
    # whose consequence NW-63 documents; the default must keep it.
    filled, src, _ = _fill([("O", "T1530")], pr.P2PParams())
    assert src[("O", "T1530")] == "origin_band"
    assert filled[("O", "T1530")]["shares"] == {"M": pytest.approx(1.0)}
    assert filled[("O", "T1530")]["seats_per_departure"] == pytest.approx(10.0)


def test_explicit_zero_knobs_equal_defaults_in_plan_and_fill():
    legs = [("O", "T1530"), ("O", "T1499"), ("H", "T1530")]
    a, sa, _ = _fill(legs, pr.P2PParams())
    b, sb, _ = _fill(legs, pr.P2PParams(pool_prior_departures=0.0, pool_halfwidth_nm=0.0))
    assert a == b and sa == sb
    d = [ODDemand("O", "T1530", 1e6)]
    assert _plan(d, pr.P2PParams()).nonstop == _plan(d, pr.P2PParams(pool_prior_departures=0.0)).nonstop


# ------------------------------- prior (shrinkage) -------------------------------------------------------------

def test_prior_hand_values_network_pool_scaled_to_n0_is_added():
    # Network band-5 pool (default edges): O-B M 1 dep (10 seats) + Z-ZB L 99 deps (150 seats) = 100 deps.
    # N0 = 20 -> factor 0.2: M 0.2, L 19.8.  Origin pool M 1.  Blend: M 1.2, L 19.8, total 21.
    # seats = 1.2 * 10 + 19.8 * 150 = 12 + 2970 = 2982 ; seats/dep = 2982 / 21.  LF = 0.8 for both types.
    filled, src, _ = _fill([("O", "T1530")], pr.P2PParams(pool_prior_departures=20.0))
    e = filled[("O", "T1530")]
    assert src[("O", "T1530")] == "origin_band"
    assert e["shares"]["M"] == pytest.approx(1.2 / 21.0) and e["shares"]["L"] == pytest.approx(19.8 / 21.0)
    assert e["seats_per_departure"] == pytest.approx(2982.0 / 21.0)
    assert e["load_factor"] == pytest.approx(0.8)
    assert e["_total_departures"] == pytest.approx(21.0)


def test_prior_barely_moves_a_large_pool_property():
    # Blend = origin pool + N0/(network total) x network pool, so a pool of D departures moves, in total-variation
    # distance of the type shares, by at most N0 / (N0 + D) (the network pool carries total weight N0).
    rnd = random.Random(7)
    for _ in range(25):
        D, n0 = rnd.uniform(50, 5000), rnd.uniform(1, 40)
        st = {("O", "OA"): {"L": _stat(D, 150), "M": _stat(D * rnd.uniform(0.01, 0.3), 10)},
              ("Z", "ZC"): {"L": _stat(rnd.uniform(1, 500), 150), "M": _stat(rnd.uniform(1, 500), 10)}}
        mix = {s: _entry(v) for s, v in st.items()}
        base, _, _ = lm.fill_leg_mixes([("O", "T1499")], mix, st, distance_fn=_dist, range_model=_range_model(),
                                       params=pr.P2PParams(), model_for_code=_MODEL_OF.get)
        # T1499 is band 4: O's pool = O-OA; the network band-4 pool = O-OA + Z-ZC (1200 nm, band 4).
        out, _, _ = lm.fill_leg_mixes([("O", "T1499")], mix, st, distance_fn=_dist, range_model=_range_model(),
                                      params=pr.P2PParams(pool_prior_departures=n0), model_for_code=_MODEL_OF.get)
        a, b = base[("O", "T1499")]["shares"], out[("O", "T1499")]["shares"]
        tv = 0.5 * sum(abs(a.get(c, 0.0) - b.get(c, 0.0)) for c in set(a) | set(b))
        assert tv <= n0 / (n0 + sum(s.deps for s in st[("O", "OA")].values())) + 1e-12
        assert sum(b.values()) == pytest.approx(1.0)


def test_prior_never_invents_a_pool_for_an_origin_without_one():
    # H flies nothing.  In the P2P plan it stays connecting ('no_origin_mix') whatever the prior; in the leg fill it
    # takes the network fallback exactly as before.
    d = [ODDemand("H", "T1530", 1e6)]
    for n0 in (0.0, 20.0):
        plan = _plan(d, pr.P2PParams(pool_prior_departures=n0, floor_pax_per_day=0.0))
        assert plan.nonstop == {} and plan.connecting[0][1] == "no_origin_mix"
    a, sa, _ = _fill([("H", "T1530")], pr.P2PParams())
    b, sb, _ = _fill([("H", "T1530")], pr.P2PParams(pool_prior_departures=20.0))
    assert sa == sb == {("H", "T1530"): "fallback"} and a == b


def test_prior_applies_to_the_p2p_plan_too():
    plan = _plan([ODDemand("O", "T1530", 1e6)], pr.P2PParams(pool_prior_departures=20.0, floor_pax_per_day=0.0))
    assert plan.nonstop[("O", "T1530")]["shares"]["L"] == pytest.approx(19.8 / 21.0)


# ------------------------------- window (overlapping bands) ----------------------------------------------------

def test_window_hand_values_triangular_weights_and_cross_band_pooling():
    # Leg 1530 nm, h = 100.  O-A 1480 (|50| -> weight 0.5, band 4!): L 100 deps -> 50.  O-B 1520 (|10| -> 0.9): M 0.9.
    # O-C 1300 is 230 away -> excluded.  Pool: L 50, M 0.9, total 50.9.   Z is another origin: not in the origin pool.
    filled, src, _ = _fill([("O", "T1530")], pr.P2PParams(pool_halfwidth_nm=100.0))
    e = filled[("O", "T1530")]
    assert src[("O", "T1530")] == "origin_band"
    assert e["shares"]["L"] == pytest.approx(50.0 / 50.9) and e["shares"]["M"] == pytest.approx(0.9 / 50.9)
    assert e["seats_per_departure"] == pytest.approx((50.0 * 150 + 0.9 * 10) / 50.9)
    assert e["load_factor"] == pytest.approx(0.8)


def test_window_edge_of_the_window_has_zero_weight():
    # h = 50: O-A is exactly 50 nm from 1530 -> weight 0; only O-B (weight 0.8) remains: pure M.
    filled, _, _ = _fill([("O", "T1530")], pr.P2PParams(pool_halfwidth_nm=50.0))
    assert filled[("O", "T1530")]["shares"] == {"M": pytest.approx(1.0)}


def test_window_empty_origin_window_uses_the_network_window_fallback():
    # Origin H has no data at all: the network window of h = 100 around 1530 nm is used instead: O-A (w .5, L 100),
    # O-B (w .9, M 1), Z-ZB 1600 nm (|70| -> w .3, L 99): L 50 + 29.7 = 79.7, M 0.9, total 80.6.
    filled, src, _ = _fill([("H", "T1530")], pr.P2PParams(pool_halfwidth_nm=100.0))
    e = filled[("H", "T1530")]
    assert src[("H", "T1530")] == "fallback"
    assert e["shares"]["L"] == pytest.approx(79.7 / 80.6) and e["shares"]["M"] == pytest.approx(0.9 / 80.6)


def test_window_removes_the_jump_across_a_band_edge_that_the_band_pool_has():
    # Legs at 1499 (band 4: pool O-A + O-C, all L) and 1501 (band 5: pool O-B = M only).
    def m_share(params, leg):
        f, _, _ = _fill([leg], params)
        return f[leg]["shares"].get("M", 0.0)
    band = abs(m_share(pr.P2PParams(), ("O", "T1501")) - m_share(pr.P2PParams(), ("O", "T1499")))
    win = abs(m_share(pr.P2PParams(pool_halfwidth_nm=100.0), ("O", "T1501"))
              - m_share(pr.P2PParams(pool_halfwidth_nm=100.0), ("O", "T1499")))
    assert band == pytest.approx(1.0)            # default: all L below, all M above
    assert win < 0.01                            # overlapping: nearly continuous (hand: ~1e-4)


def test_window_pools_are_valid_property_shares_sum_to_one_and_only_nearby_types():
    rnd = random.Random(11)
    for _ in range(30):
        segs = {}
        for i in range(rnd.randint(1, 6)):
            x = rnd.uniform(200, 3000)
            _X[f"R{i}"] = x
            segs[("O", f"R{i}")] = {c: _stat(rnd.uniform(1, 200), spd) for c, spd in (("L", 150), ("M", 10)) if rnd.random() < 0.7} \
                or {"L": _stat(5, 150)}
        mix = {s: _entry(v) for s, v in segs.items()}
        x_leg = rnd.uniform(300, 2900)
        _X["TT"] = x_leg
        h = rnd.uniform(50, 800)
        f, src, _ = lm.fill_leg_mixes([("O", "TT")], mix, segs, distance_fn=_dist, range_model=_range_model(),
                                      params=pr.P2PParams(pool_halfwidth_nm=h), model_for_code=_MODEL_OF.get)
        near = [s for s in segs if abs(_X[s[1]] - x_leg) < h]
        if not near:
            assert src[("O", "TT")] in ("unpriced", "fallback")      # nothing nearby anywhere in this origin's data
            continue
        assert src[("O", "TT")] == "origin_band"
        e = f[("O", "TT")]
        assert sum(e["shares"].values()) == pytest.approx(1.0)
        assert set(e["shares"]) <= {c for s in near for c in segs[s]}
        assert 0.0 < e["load_factor"] <= 1.0


def test_window_scaling_all_departures_leaves_shares_unchanged():
    f1, _, _ = _fill([("O", "T1530")], pr.P2PParams(pool_halfwidth_nm=100.0))
    st2 = {s: {c: pr.TypeStat(t.deps * 7, t.seats * 7, t.pax * 7) for c, t in v.items()} for s, v in _STATS.items()}
    f2, _, _ = lm.fill_leg_mixes([("O", "T1530")], {s: _entry(v) for s, v in st2.items()}, st2, distance_fn=_dist,
                                 range_model=_range_model(), params=pr.P2PParams(pool_halfwidth_nm=100.0),
                                 model_for_code=_MODEL_OF.get)
    for c, v in f1[("O", "T1530")]["shares"].items():
        assert f2[("O", "T1530")]["shares"][c] == pytest.approx(v)


def test_window_still_applies_the_payload_range_filter():
    # 'S' (range ~1204 nm at LF .8, 50 seats) pooled next to L; a 1530 nm leg must drop it and renormalise.
    st = {("O", "OA"): {"S": _stat(60, 50), "L": _stat(40, 150)}}
    mix = {s: _entry(v) for s, v in st.items()}
    f, _, _ = lm.fill_leg_mixes([("O", "T1530")], mix, st, distance_fn=_dist, range_model=_range_model(),
                                params=pr.P2PParams(pool_halfwidth_nm=200.0), model_for_code=_MODEL_OF.get)
    assert f[("O", "T1530")]["shares"] == {"L": pytest.approx(1.0)}


# ------------------------------- manifest round trip (market-table replay) -------------------------------------

def test_manifest_round_trip_keeps_pool_knobs_and_old_manifests_mean_adr0009():
    import market
    p = pr.P2PParams(pool_prior_departures=30.0, pool_halfwidth_nm=250.0, floor_pax_per_day=2.0)
    assert market._p2p_params_from_manifest(p.as_dict()) == p
    d0 = pr.P2PParams().as_dict()                      # a manifest written before NW-63 has neither key
    assert "pool_halfwidth_nm" not in d0
    assert market._p2p_params_from_manifest(d0) == pr.P2PParams()
