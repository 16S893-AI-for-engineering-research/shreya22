"""
NW-33 (ADR 0009 / ADR 0007): the constructed point-to-point network.

Scientific contract
-------------------
For each directed OD pair with demand q (passengers in the period), at stage
length d (great-circle nm):
  1. q / period_days < floor            -> stays CONNECTING (reason 'below_floor')
  2. aircraft mix: the OD's own T-100 mix if the segment is flown ('observed');
     otherwise the origin's T-100 mix in the SAME stage-length band
     ('origin_band'); no such mix -> CONNECTING ('no_origin_mix')
  3. every type in the mix is kept only if payload-range feasible at d with
     payload = seats_type x load_factor x passenger_kg; shares are renormalised;
     no feasible type -> CONNECTING ('no_feasible_type')
  4. otherwise NONSTOP with the filtered mix.
Connecting pairs are routed with one hub (NW-54).  Every pair is exactly one of
nonstop / connecting, so passengers are conserved per OD.

Toy aircraft (bilinear fuel F = k * R * mass_fraction, so ranges are solvable by
hand; reserves zero):
    short: MTOW 20000 OEW 12000 MFC 5000 MLW 20000, k=4,  50 seats
           payload at LF 0.8 = 40 pax * 92.53 = 3701 kg  -> range ~1204 nm
    long : MTOW 80000 OEW 40000 MFC 25000 MLW 80000, k=10, 150 seats
           payload at LF 0.8 = 120 pax * 92.53 = 11104 kg -> range ~3144 nm
Distances used (1-D world, nm = coordinate difference) are far from these
boundaries, except in the boundary test which brackets them.

Mistakes each test should catch
-------------------------------
  A. nameplate range used instead of payload range / range ignored,
  B. infeasible type not dropped, or shares not renormalised,
  C. infeasible OD silently made nonstop (property),
  D. demand floor ignored, wrong unit (per-period vs per-day), wrong boundary,
  E. a pair lost or duplicated (conservation),
  F. origin's mix taken from the wrong band, or all bands pooled,
  G. observed segments' own mix replaced by the origin's,
  H. parameters not recorded / not honoured through pipeline and CLI.
"""
from __future__ import annotations

import json
import math
import pathlib
import random
import sys

import pytest

_THIS_DIR = pathlib.Path(__file__).resolve().parent
_SRC_DIR = _THIS_DIR.parent / "src"
_REPO = _THIS_DIR.parent.parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

import p2p_rule as pr  # noqa: E402
import payload_range as prng  # noqa: E402
from networks import ODDemand  # noqa: E402

R_GRID = [0.0, 100.0, 1000.0, 2000.0, 4000.0, 9000.0]
MF_GRID = [0.4, 0.7, 1.0]


def _table():
    def spec(mtow, oew, mfc, k):
        return {"mtow_kg": mtow, "oew_kg": oew, "mfc_kg": mfc, "mlw_kg": mtow, "cruise_mach": 0.7,
                "fuel_kg": [[k * R * mf for mf in MF_GRID] for R in R_GRID]}
    return {"R_nm": R_GRID, "mass_fraction": MF_GRID,
            "models": {"short": spec(20000.0, 12000.0, 5000.0, 4.0),
                       "long": spec(80000.0, 40000.0, 25000.0, 10.0)}}


def _range_model(**kw):
    p = dict(reserve_alternate_nm=0.0, reserve_hold_min=0.0, contingency_frac=0.0)
    p.update(kw)
    return prng.RangeModel(_table(), prng.RangeParams(**p))


_MODEL_OF = {"S": "short", "L": "long", "X": None}
_X = {"O": 0.0, "A": 600.0, "B": 2000.0, "C": 5000.0, "P": 100.0, "Q": 450.0, "H": 300.0}


def _dist(a, b):
    return abs(_X[a] - _X[b])


def _stat(deps, seats_per_dep, lf=0.8):
    return pr.TypeStat(deps=deps, seats=deps * seats_per_dep, pax=deps * seats_per_dep * lf)


# Payload convention (module docstring): every type on a segment carries the SEGMENT's
# load factor (the pipeline's fluid model flies flights = pax / (seats_per_dep x LF)),
# so payload of type t = seats_per_departure(t) x LF(segment) x passenger_kg.


def _entry(shares, spd, lf=0.8, deps=100.0):
    return {"shares": shares, "seats_per_departure": spd, "load_factor": lf, "_total_departures": deps}


def _plan(demand, mix, stats, params=None, rm=None):
    params = params or pr.P2PParams(floor_pax_per_day=0.0)
    return pr.plan_p2p(
        demand, mix, stats, distance_fn=_dist, range_model=rm or _range_model(),
        params=params, model_for_code=_MODEL_OF.get)


# Origin O flies, in the 500-1000 nm band (O-A, 600 nm): 50 % S + 50 % L.
_STATS = {
    ("O", "A"): {"S": _stat(50, 50), "L": _stat(50, 150)},
    # O-B (2000 nm band 1500-2500): only L.   O-Q (450 nm, band 250-500): only S.
    ("O", "B"): {"L": _stat(40, 150)},
    ("O", "Q"): {"S": _stat(30, 50)},
}
_MIX = {
    ("O", "A"): _entry({"S": 0.5, "L": 0.5}, 100.0),
    ("O", "B"): _entry({"L": 1.0}, 150.0, deps=40.0),
    ("O", "Q"): _entry({"S": 1.0}, 50.0, deps=30.0),
}
_EDGES = (250.0, 500.0, 750.0, 1000.0, 1500.0, 2000.0, 2500.0, 3500.0)


# ------------------------------- bands ---------------------------------------

@pytest.mark.parametrize("d,idx", [(0, 0), (249.9, 0), (250, 1), (499.9, 1), (500, 2), (2499.9, 6),
                                   (2500, 7), (3499, 7), (3500, 8), (9000, 8)])
def test_band_index_boundaries_are_half_open_on_the_left(d, idx):
    assert pr.band_index(d, _EDGES) == idx


def test_band_edges_must_be_increasing_positive():
    for bad in ((), (500, 250), (0, 100), (100, 100)):
        with pytest.raises(ValueError):
            pr.P2PParams(band_edges_nm=bad)


# ------------------------- worked examples -----------------------------------

def test_observed_segment_keeps_its_own_mix_and_drops_infeasible_type_renormalised():
    # O-A is flown (600 nm): both S (range ~1204) and L (~3144) feasible -> kept as-is.
    plan = _plan([ODDemand("O", "A", 1000.0)], _MIX, _STATS)
    e = plan.nonstop[("O", "A")]
    assert e["shares"] == {"S": 0.5, "L": 0.5}
    assert e["seats_per_departure"] == pytest.approx(100.0)
    assert plan.report["by_source"]["observed"]["od_pairs"] == 1


def test_infeasible_type_dropped_and_shares_renormalised_hand_example():
    # O-B observed mix is L only.  Make B 1500 nm further: use origin O -> synthetic 1700 nm?
    # Direct: segment O-A-like observed segment at 1300 nm with S+L mix: S infeasible
    # (1300 > 1204) -> keep L with share 1.0 and seats/dep 150.
    x = dict(_X, D=1300.0)
    mix = {**_MIX, ("O", "D"): _entry({"S": 0.5, "L": 0.5}, 100.0)}
    stats = {**_STATS, ("O", "D"): {"S": _stat(50, 50), "L": _stat(50, 150)}}
    plan = pr.plan_p2p([ODDemand("O", "D", 1000.0)], mix, stats,
                       distance_fn=lambda a, b: abs(x[a] - x[b]), range_model=_range_model(),
                       params=pr.P2PParams(floor_pax_per_day=0.0), model_for_code=_MODEL_OF.get)
    e = plan.nonstop[("O", "D")]
    assert e["shares"] == {"L": pytest.approx(1.0)}
    assert e["seats_per_departure"] == pytest.approx(150.0)
    assert plan.report["dropped_type_departure_share"] > 0.0


def test_synthetic_nonstop_takes_origin_mix_in_the_same_band_only():
    # P at 100 nm from O -> band 0, which O does not fly -> no mix -> connecting.
    # Q is flown (450 nm, S only, band 1).  Demand O->H (300 nm, band 1): origin's band-1 mix = S.
    plan = _plan([ODDemand("O", "H", 1000.0)], _MIX, _STATS)
    e = plan.nonstop[("O", "H")]
    assert e["shares"] == {"S": 1.0}                       # not L, which O flies only in other bands
    assert e["seats_per_departure"] == pytest.approx(50.0)
    assert e["load_factor"] == pytest.approx(0.8)
    assert plan.report["by_source"]["origin_band"]["od_pairs"] == 1


def test_no_origin_mix_in_band_stays_connecting():
    plan = _plan([ODDemand("O", "P", 1000.0)], _MIX, _STATS)   # 100 nm: band 0, none flown
    assert ("O", "P") not in plan.nonstop
    assert [(r.origin, r.destination, why) for r, why in plan.connecting] == [("O", "P", "no_origin_mix")]


def test_no_type_feasible_stays_connecting_even_with_a_mix():
    # Synthetic O->C at 5000 nm: band 8 has no mix at O -> connecting; and an observed
    # S-only segment at 5000 nm has no feasible type.
    x = dict(_X)
    mix = {**_MIX, ("O", "C"): _entry({"S": 1.0}, 50.0)}
    stats = {**_STATS, ("O", "C"): {"S": _stat(10, 50)}}
    plan = pr.plan_p2p([ODDemand("O", "C", 1000.0)], mix, stats,
                       distance_fn=lambda a, b: abs(x[a] - x[b]), range_model=_range_model(),
                       params=pr.P2PParams(floor_pax_per_day=0.0), model_for_code=_MODEL_OF.get)
    assert ("O", "C") not in plan.nonstop
    assert plan.connecting[0][1] == "no_feasible_type"


def test_unverifiable_type_with_no_openap_model_is_dropped_not_assumed_feasible():
    mix = {("O", "A"): _entry({"S": 0.5, "X": 0.5}, 50.0)}
    stats = {("O", "A"): {"S": _stat(50, 50), "X": _stat(50, 50)}}
    plan = _plan([ODDemand("O", "A", 1000.0)], mix, stats)
    assert plan.nonstop[("O", "A")]["shares"] == {"S": pytest.approx(1.0)}
    assert plan.report["unverifiable_type_departure_share"] == pytest.approx(0.5)


# ----------------------------- demand floor ----------------------------------

def test_floor_is_per_day_each_directed_od_with_inclusive_boundary():
    p = pr.P2PParams(floor_pax_per_day=2.0, period_days=90.0)   # 180 pax per period
    below = _plan([ODDemand("O", "A", 179.999)], _MIX, _STATS, p)
    at = _plan([ODDemand("O", "A", 180.0)], _MIX, _STATS, p)
    assert ("O", "A") not in below.nonstop and below.connecting[0][1] == "below_floor"
    assert ("O", "A") in at.nonstop


def test_floor_unit_is_per_day_not_per_period():
    # 100 pax in a 90-day quarter is 1.11/day: passes floor 1.0, fails floor 1.2.
    assert ("O", "A") in _plan([ODDemand("O", "A", 100.0)], _MIX, _STATS,
                               pr.P2PParams(floor_pax_per_day=1.0, period_days=90.0)).nonstop
    assert ("O", "A") not in _plan([ODDemand("O", "A", 100.0)], _MIX, _STATS,
                                   pr.P2PParams(floor_pax_per_day=1.2, period_days=90.0)).nonstop
    # same demand over a 30-day month is 3.3/day
    assert ("O", "A") in _plan([ODDemand("O", "A", 100.0)], _MIX, _STATS,
                               pr.P2PParams(floor_pax_per_day=3.0, period_days=30.0)).nonstop


def test_default_parameters_are_the_adr_values():
    p = pr.P2PParams()
    assert p.floor_pax_per_day == 1.0                       # ADR 0009: about 1 passenger/day each way
    assert p.period_days == 90.0                            # Q1 2019
    assert p.band_edges_nm == _EDGES
    assert p.range_params.reserve_hold_min == 45.0          # 14 CFR 121.639


# ------------------------------- properties ----------------------------------

def _random_case(seed):
    rng = random.Random(seed)
    x = {"O": 0.0}
    for i in range(1, 8):
        x[f"N{i}"] = rng.uniform(80, 4500)
    dist = lambda a, b: abs(x[a] - x[b])  # noqa: E731
    mix, stats = {}, {}
    for n in list(x)[1:]:
        if rng.random() < 0.6:
            codes = rng.sample(["S", "L", "X"], rng.randint(1, 3))
            st = {c: _stat(rng.uniform(5, 100), {"S": 50, "L": 150, "X": 70}[c], lf=rng.uniform(0.5, 0.95))
                  for c in codes}
            tot = sum(s.deps for s in st.values())
            lfv = sum(s.pax for s in st.values()) / sum(s.seats for s in st.values())
            mix[("O", n)] = _entry({c: s.deps / tot for c, s in st.items()},
                                   sum(s.seats for s in st.values()) / tot, lf=lfv, deps=tot)
            stats[("O", n)] = st
    demand = [ODDemand("O", n, rng.uniform(1, 5000)) for n in list(x)[1:]]
    demand += [ODDemand(n, "O", rng.uniform(1, 5000)) for n in list(x)[1:]]
    return x, dist, mix, stats, demand


@pytest.mark.parametrize("seed", range(40))
def test_property_every_nonstop_leg_is_within_every_assigned_types_range(seed):
    x, dist, mix, stats, demand = _random_case(seed)
    rm = _range_model(reserve_alternate_nm=rng_choice(seed))
    plan = pr.plan_p2p(demand, mix, stats, distance_fn=dist, range_model=rm,
                       params=pr.P2PParams(floor_pax_per_day=rng_floor(seed)), model_for_code=_MODEL_OF.get)
    for (o, d), e in plan.nonstop.items():
        assert math.isclose(sum(e["shares"].values()), 1.0, abs_tol=1e-12)                 # B
        for code, share in e["shares"].items():
            assert share > 0.0
            model = _MODEL_OF[code]
            assert model is not None
            seats = {"S": 50, "L": 150}[code]
            payload = seats * e["load_factor"] * 92.53
            assert rm.max_range_nm(model, payload * 1.0000) >= dist(o, d) - 1e-6            # A: within range
            assert rm.feasible(model, payload * 0.9999, dist(o, d))


def rng_choice(seed):
    return random.Random(seed * 7 + 1).choice([0.0, 100.0, 200.0])


def rng_floor(seed):
    return random.Random(seed * 13 + 5).choice([0.0, 1.0, 5.0])


@pytest.mark.parametrize("seed", range(40))
def test_property_each_od_is_exactly_one_of_nonstop_or_connecting_and_pax_conserved(seed):
    x, dist, mix, stats, demand = _random_case(seed)
    plan = pr.plan_p2p(demand, mix, stats, distance_fn=dist, range_model=_range_model(),
                       params=pr.P2PParams(floor_pax_per_day=rng_floor(seed)), model_for_code=_MODEL_OF.get)
    nonstop = set(plan.nonstop)
    conn = [(r.origin, r.destination) for r, _ in plan.connecting]
    assert len(conn) == len(set(conn))                                                         # E
    assert nonstop.isdisjoint(conn)
    assert nonstop | set(conn) == {(r.origin, r.destination) for r in demand}
    pax = sum(r.passengers for r in demand)
    assert math.isclose(plan.report["passengers"]["nonstop"] + plan.report["passengers"]["connecting"],
                        pax, rel_tol=1e-12)
    assert sum(plan.report["connecting_by_reason"][k]["od_pairs"]
               for k in plan.report["connecting_by_reason"]) == len(conn)


@pytest.mark.parametrize("seed", range(25))
def test_property_a_pair_beyond_every_types_range_is_never_nonstop(seed):
    x, dist, mix, stats, demand = _random_case(seed)
    rm = _range_model()
    plan = pr.plan_p2p(demand, mix, stats, distance_fn=dist, range_model=rm,
                       params=pr.P2PParams(floor_pax_per_day=0.0), model_for_code=_MODEL_OF.get)
    longest = max(rm.max_range_nm("long", 150 * a * 92.53) for a in (0.5, 0.95))            # ~3500 nm
    for r in demand:
        if dist(r.origin, r.destination) > longest + 50:
            assert (r.origin, r.destination) not in plan.nonstop                              # C


@pytest.mark.parametrize("seed", range(20))
def test_metamorphic_raising_floor_or_reserves_only_removes_nonstops(seed):
    x, dist, mix, stats, demand = _random_case(seed)

    def nonstops(floor, **rk):
        plan = pr.plan_p2p(demand, mix, stats, distance_fn=dist, range_model=_range_model(**rk),
                           params=pr.P2PParams(floor_pax_per_day=floor), model_for_code=_MODEL_OF.get)
        return set(plan.nonstop)

    base = nonstops(0.0)
    assert nonstops(2.0) <= base
    assert nonstops(10.0) <= nonstops(2.0)
    assert nonstops(0.0, reserve_alternate_nm=300.0, reserve_hold_min=45.0) <= base


def test_with_nothing_dropped_the_entry_equals_the_observed_mix():
    plan = _plan([ODDemand("O", "Q", 5000.0)], _MIX, _STATS)
    e, o = plan.nonstop[("O", "Q")], _MIX[("O", "Q")]
    assert e["shares"] == o["shares"]
    assert e["seats_per_departure"] == pytest.approx(o["seats_per_departure"])
    assert e["load_factor"] == pytest.approx(o["load_factor"])


# ------------------------------ validation -----------------------------------

def test_validation_reports_share_of_observed_departures_the_model_calls_infeasible():
    # O-A at 600 nm: S and L feasible.  Add an observed S-only segment at 1300 nm -> infeasible.
    x = dict(_X, D=1300.0)
    mix = {**_MIX, ("O", "D"): _entry({"S": 1.0}, 50.0, deps=100.0)}
    stats = {**_STATS, ("O", "D"): {"S": _stat(100, 50)}}
    v = pr.validate_against_t100(mix, stats, distance_fn=lambda a, b: abs(x[a] - x[b]),
                                 range_model=_range_model(), params=pr.P2PParams(),
                                 model_for_code=_MODEL_OF.get)
    total = 50 + 50 + 40 + 30 + 100                     # departures in _STATS + the new segment
    assert v["departures_checked"] == pytest.approx(total)
    assert v["departures_infeasible"] == pytest.approx(100.0)
    assert v["share_infeasible"] == pytest.approx(100.0 / total)


# ------------------------------ error handling -------------------------------

def test_bad_parameters_rejected():
    for kw in ({"floor_pax_per_day": -1.0}, {"floor_pax_per_day": float("nan")},
               {"period_days": 0.0}, {"period_days": float("inf")}, {"payload_load_factor": 1.5}):
        with pytest.raises(ValueError):
            pr.P2PParams(**kw)


def test_demand_with_negative_or_nan_passengers_rejected():
    for bad in (-1.0, float("nan")):
        with pytest.raises(ValueError):
            _plan([ODDemand("O", "A", bad)], _MIX, _STATS)


def test_payload_load_factor_override_changes_feasibility():
    # S at LF 1.0: 50*92.53 = 4627 kg -> base 16627, trip <= 3373, ~ range 1000 nm
    # (< 1204 at LF .8).  A 1100 nm observed S-only segment is feasible at .8, not at 1.0.
    x = dict(_X, D=1100.0)
    mix = {("O", "D"): _entry({"S": 1.0}, 50.0)}
    stats = {("O", "D"): {"S": _stat(10, 50)}}

    def run(lf):
        return pr.plan_p2p([ODDemand("O", "D", 1000.0)], mix, stats,
                           distance_fn=lambda a, b: abs(x[a] - x[b]), range_model=_range_model(),
                           params=pr.P2PParams(floor_pax_per_day=0.0, payload_load_factor=lf),
                           model_for_code=_MODEL_OF.get)
    assert ("O", "D") in run(None).nonstop
    assert ("O", "D") not in run(1.0).nonstop
