"""
NW-62 tests: hybrid network built from a market rule and run through the same pipeline (ADR 0014, 0015).

Scientific contract (written before the implementation)
-------------------------------------------------------
A market is in the *decision set* when the constructed point-to-point network flies it nonstop and the
hub-and-spoke network connects it (nonstop in P2P, via a hub in HS).  Only there can a rule choose.
The hybrid takes, per market, EXACTLY the route of one pure network:
    decision-set market: P2P nonstop if the rule says nonstop, else its HS route;
    every other market : its P2P route (outside='p2p', the default) or its HS route (outside='hs').
Passengers are conserved per market (demand never changes).  The aircraft on a leg: the P2P (ADR 0009
filtered) mix when the leg is a market the hybrid flies nonstop *as a P2P market*, else the HS mix.
Limits that must hold whatever the rule:
    rule 'always nonstop'                  -> hybrid == point-to-point, leg by leg;
    rule 'always connect' with outside=hs  -> hybrid == hub-and-spoke, leg by leg.
Mistakes each test is meant to catch are in its docstring; hand numbers are derived from the
T-100 / demand tables below, not by the code under test.

World (hubs ORD, DEN; fake perf: fuel = 1000 + nm per flight; type 614 = 150 seats, 674 = 50 seats, LF 0.8):
  decision set: BOS->SFO 5000 (55.6 pax/day) and SFO->BOS 800 (8.9/day): P2P nonstop, HS via ORD.
  outside: BOS->PHX, JFK->SFO connect in both; BOS->ORD, JFK->ORD, JFK->DEN nonstop in both;
           DEN->JFK 30 is HS-nonstop but P2P-connecting (below the 90/quarter floor) via ORD.
"""
from __future__ import annotations

import csv
import itertools
import json
import math
import pathlib
import random
import sys

import numpy as np
import pandas as pd
import pytest

_SRC = pathlib.Path(__file__).resolve().parent.parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import conditions as C  # noqa: E402
import hybrid as hy  # noqa: E402
import pipeline  # noqa: E402
from distance import distance_nm  # noqa: E402
from networks import ODDemand, RouteFlow  # noqa: E402

REPO = pathlib.Path(__file__).resolve().parents[2]

# ═══════════════════════════════════════════════════════════════════════════
# rules
# ═══════════════════════════════════════════════════════════════════════════
def rule_dict(leaves, features=("distance_nm", "passengers_per_day", "hs_detour", "n_small_endpoints")):
    return {"kind": "test", "features": list(features), "leaves": leaves}


ALWAYS_NONSTOP = rule_dict([{"if": [], "nonstop": True}])
ALWAYS_CONNECT = rule_dict([{"if": [], "nonstop": False}])
PPD20 = rule_dict([{"if": [{"feature": "passengers_per_day", "op": "<=", "threshold": 20.0}], "nonstop": True},
                   {"if": [{"feature": "passengers_per_day", "op": ">", "threshold": 20.0}], "nonstop": False}])


def test_parse_accepts_a_well_formed_rule_and_records_a_stable_hash():
    r1, r2 = hy.parse_rule(PPD20, "x"), hy.parse_rule(json.loads(json.dumps(PPD20)), "y")
    assert r1.sha256 == r2.sha256 and len(r1.sha256) == 64          # key order / identity do not matter
    assert hy.parse_rule(ALWAYS_CONNECT, "x").sha256 != r1.sha256


@pytest.mark.parametrize("bad", [
    {"features": ["distance_nm"]},                                                     # no leaves
    {"features": ["distance_nm"], "leaves": []},
    rule_dict([{"if": [{"feature": "mach", "op": "<=", "threshold": 1.0}], "nonstop": True}]),     # unknown feature
    rule_dict([{"if": [{"feature": "distance_nm", "op": "<", "threshold": 1.0}], "nonstop": True}]),  # op
    rule_dict([{"if": [{"feature": "distance_nm", "op": "<=", "threshold": float("nan")}], "nonstop": True}]),
    rule_dict([{"if": [{"feature": "distance_nm", "op": "<=", "threshold": float("inf")}], "nonstop": True}]),
    rule_dict([{"if": [], "nonstop": "yes"}]),                                         # not a bool
    rule_dict([{"nonstop": True}]),                                                    # no 'if'
])
def test_parse_rejects_malformed_rules(bad):
    with pytest.raises(ValueError):
        hy.parse_rule(bad, "bad")


def test_keeps_nonstop_hand_cases_and_inclusive_left_boundary():
    """'<=' sends a market left: exactly at the threshold it is on the left.  Catches '<' for '<='."""
    spec = rule_dict([
        {"if": [{"feature": "distance_nm", "op": "<=", "threshold": 1500.0}], "nonstop": True},
        {"if": [{"feature": "distance_nm", "op": ">", "threshold": 1500.0},
                {"feature": "passengers_per_day", "op": "<=", "threshold": 10.0}], "nonstop": False},
        {"if": [{"feature": "distance_nm", "op": ">", "threshold": 1500.0},
                {"feature": "passengers_per_day", "op": ">", "threshold": 10.0}], "nonstop": True}])
    r = hy.parse_rule(spec, "t")
    f = lambda d, p: {"distance_nm": d, "passengers_per_day": p, "hs_detour": 1.0, "n_small_endpoints": 0.0}
    assert hy.keeps_nonstop(r, f(1500.0, 1.0)) is True          # on the boundary: left, nonstop
    assert hy.keeps_nonstop(r, f(1500.0001, 10.0)) is False     # right, thin: connect (10 is on the left of 10)
    assert hy.keeps_nonstop(r, f(1500.0001, 10.0001)) is True
    assert hy.keeps_nonstop(r, f(100.0, 0.0)) is True


def test_keeps_nonstop_refuses_a_rule_that_does_not_partition():
    """A row matching no leaf or two leaves is a corrupt rule: raise, never guess."""
    f = {"distance_nm": 100.0, "passengers_per_day": 5.0, "hs_detour": 1.0, "n_small_endpoints": 0.0}
    gap = hy.parse_rule(rule_dict([{"if": [{"feature": "distance_nm", "op": ">", "threshold": 500.0}], "nonstop": True}]), "g")
    overlap = hy.parse_rule(rule_dict([{"if": [], "nonstop": True}, {"if": [], "nonstop": False}]), "o")
    for r in (gap, overlap):
        with pytest.raises(ValueError, match="partition"):
            hy.keeps_nonstop(r, f)


def test_missing_feature_value_is_an_error():
    r = hy.parse_rule(PPD20, "t")
    with pytest.raises((KeyError, ValueError)):
        hy.keeps_nonstop(r, {"distance_nm": 1.0})


@pytest.mark.parametrize("name", ["observed_fuel_led", "observed_both_axes", "responsive_fuel_led", "observed_proxy_led"])
def test_committed_rule_files_agree_with_the_conditions_module_on_random_markets(name):
    """The pure-python evaluator here is independent of conditions.apply_rules_json; they must agree on
    random markets, including values at the committed thresholds (strict vs inclusive)."""
    path = REPO / "data" / "conditions" / "hybrid_rules" / f"{name}.json"
    spec = json.loads(path.read_text())
    rule = hy.load_rule(path)
    assert rule.sha256 == __import__("hashlib").sha256(path.read_bytes()).hexdigest()   # file hash, not a re-dump
    rng = random.Random(7)
    ths = {c["feature"]: [] for lf in spec["leaves"] for c in lf["if"]}
    for lf in spec["leaves"]:
        for c in lf["if"]:
            ths[c["feature"]].append(c["threshold"])
    rows = []
    for i in range(400):
        dist = rng.choice([rng.uniform(50, 4000)] + ths.get("distance_nm", [1000.0]))
        ppd = rng.choice([rng.uniform(0.1, 300)] + ths.get("passengers_per_day", [10.0]))
        det = rng.choice([rng.uniform(1.0, 2.5)] + ths.get("hs_detour", [1.1]))
        ns = rng.choice(["hub-large", "large-large", "large-small", "small-small", "hub-small"])
        rows.append((dist, ppd, det, ns))
    d = pd.DataFrame(rows, columns=["distance_nm", "passengers_per_day", "hs_detour", "endpoint_class"])
    ref = C.apply_rules_json(spec, d)
    for (dist, ppd, det, ns), want in zip(rows, ref):
        got = hy.keeps_nonstop(rule, {"distance_nm": dist, "passengers_per_day": ppd, "hs_detour": det,
                                      "n_small_endpoints": float(ns.count("small"))})
        assert got == bool(want)


# ═══════════════════════════════════════════════════════════════════════════
# building the hybrid from two route sets (unit level, hand-made routes)
# ═══════════════════════════════════════════════════════════════════════════
# airports A, B, C non-hub; H, G hubs.  Straight-line coordinates on a line are enough for distance_fn:
D = {("A", "B"): 1000.0, ("A", "H"): 600.0, ("H", "B"): 700.0, ("A", "C"): 300.0, ("H", "C"): 200.0,
     ("G", "C"): 250.0, ("H", "G"): 100.0, ("C", "B"): 500.0, ("C", "H"): 200.0}


def dist(a, b):
    return D[(a, b)] if (a, b) in D else D[(b, a)]


DEMAND = [ODDemand("A", "B", 100.0), ODDemand("B", "A", 400.0), ODDemand("A", "H", 50.0),
          ODDemand("C", "A", 30.0), ODDemand("H", "C", 20.0)]


def _routes():
    p2p = [RouteFlow("A", "B", ("A", "B"), 100.0), RouteFlow("B", "A", ("B", "A"), 400.0),
           RouteFlow("A", "H", ("A", "H"), 50.0), RouteFlow("C", "A", ("C", "H", "A"), 30.0),
           RouteFlow("H", "C", ("H", "G", "C"), 20.0)]
    hs = [RouteFlow("A", "B", ("A", "H", "B"), 100.0), RouteFlow("B", "A", ("B", "H", "A"), 400.0),
          RouteFlow("A", "H", ("A", "H"), 50.0), RouteFlow("C", "A", ("C", "H", "A"), 30.0),
          RouteFlow("H", "C", ("H", "C"), 20.0)]
    return p2p, hs


def _build(rule, outside="p2p", **kw):
    p2p, hs = _routes()
    return hy.build_hybrid(DEMAND, p2p, hs, hy.parse_rule(rule, "t"), hubs=["H", "G"], distance_fn=dist,
                           period_days=10.0, large_share=0.1, outside=outside, **kw)


def test_decision_set_is_p2p_nonstop_and_hs_connecting_only():
    """A>B and B>A are the only decision-set markets (A>H identical nonstop; C>A identical connecting;
    H>C HS-nonstop/P2P-connecting).  Catches treating the H>C market as a decision."""
    plan = _build(ALWAYS_NONSTOP)
    assert plan.report["decision_set"]["markets"] == 2
    assert plan.report["decision_set"]["passengers"] == pytest.approx(500.0)
    assert plan.report["markets_by_case"] == {"p2p_nonstop_hs_connecting": 2, "identical_nonstop": 1,
                                              "identical_connecting": 1, "hs_nonstop_p2p_connecting": 1}


def test_rule_picks_per_market_with_hand_numbers():
    """ppd = pax / 10 days: A>B 10 (<= 20: nonstop), B>A 40 (> 20: connect via H)."""
    plan = _build(PPD20)
    by = {(r.origin, r.destination): r.route for r in plan.routes}
    assert by[("A", "B")] == ("A", "B") and by[("B", "A")] == ("B", "H", "A")
    assert plan.report["decision_set"]["connected_markets"] == 1
    assert plan.report["decision_set"]["connected_passengers"] == pytest.approx(400.0)
    assert plan.report["decision_set"]["connected_passenger_share"] == pytest.approx(0.8)


def test_outside_markets_follow_the_stated_routing():
    """Outside the decision set the market keeps its P2P route (default) or its HS route: they differ only
    for H>C (P2P connecting through G, HS nonstop).  Catches an unstated / swapped default."""
    p2p_out = {(r.origin, r.destination): r.route for r in _build(PPD20, "p2p").routes}
    hs_out = {(r.origin, r.destination): r.route for r in _build(PPD20, "hs").routes}
    assert p2p_out[("H", "C")] == ("H", "G", "C") and hs_out[("H", "C")] == ("H", "C")
    assert p2p_out[("C", "A")] == hs_out[("C", "A")] == ("C", "H", "A")
    assert p2p_out[("A", "H")] == hs_out[("A", "H")] == ("A", "H")
    assert {k: v for k, v in p2p_out.items() if k != ("H", "C")} == {k: v for k, v in hs_out.items() if k != ("H", "C")}


def test_every_hybrid_route_is_a_pure_network_route_and_passengers_are_conserved():
    p2p, hs = _routes()
    for rule, outside in itertools.product((ALWAYS_NONSTOP, ALWAYS_CONNECT, PPD20), ("p2p", "hs")):
        plan = _build(rule, outside)
        assert len(plan.routes) == len(DEMAND)
        for r, rp, rh, dm in zip(plan.routes, p2p, hs, DEMAND):
            assert r in (rp, rh)
            assert (r.origin, r.destination) == (dm.origin, dm.destination) and r.passengers == dm.passengers


def test_limits_always_nonstop_is_p2p_and_always_connect_with_hs_outside_is_hs():
    p2p, hs = _routes()
    assert _build(ALWAYS_NONSTOP, "p2p").routes == p2p
    assert _build(ALWAYS_CONNECT, "hs").routes == hs
    # always-connect with p2p outside differs from HS exactly on the market HS routes nonstop and P2P connects
    diff = [(a.origin, a.destination) for a, b in zip(_build(ALWAYS_CONNECT, "p2p").routes, hs) if a != b]
    assert diff == [("H", "C")]


def test_features_use_the_run_definitions():
    """n_small_endpoints from origin shares (large_share 0.1 of 600 pax = 60): C (30) is small; hub H;
    ppd = pax / period; detour = HS path / great circle (A-H-B: 1300 / 1000)."""
    plan = _build(ALWAYS_NONSTOP)
    f = plan.features[("A", "B")]
    assert f["distance_nm"] == pytest.approx(1000.0) and f["passengers_per_day"] == pytest.approx(10.0)
    assert f["hs_detour"] == pytest.approx(1.3) and f["n_small_endpoints"] == 0.0
    assert f["endpoint_class"] == "large-large"
    p2p, hs = _routes()
    demand = DEMAND + [ODDemand("C", "B", 20.0)]
    p2p = p2p + [RouteFlow("C", "B", ("C", "B"), 20.0)]
    hs = hs + [RouteFlow("C", "B", ("C", "H", "B"), 20.0)]
    plan = hy.build_hybrid(demand, p2p, hs, hy.parse_rule(ALWAYS_NONSTOP, "t"), hubs=["H", "G"], distance_fn=dist,
                           period_days=10.0, large_share=0.1)
    assert plan.features[("C", "B")]["n_small_endpoints"] == 1.0       # C originates 30 + 20 = 50 < 62 = 10 % of 620: small; B 400: large
    assert plan.features[("C", "B")]["hs_detour"] == pytest.approx((200 + 700) / 500)


def test_mismatched_route_sets_are_refused():
    p2p, hs = _routes()
    with pytest.raises(ValueError):
        hy.build_hybrid(DEMAND, p2p[:-1], hs, hy.parse_rule(PPD20, "t"), hubs=["H", "G"], distance_fn=dist,
                        period_days=10.0, large_share=0.1)
    bad = list(hs)
    bad[0] = RouteFlow("A", "B", ("A", "H", "B"), 99.0)
    with pytest.raises(ValueError):
        hy.build_hybrid(DEMAND, p2p, bad, hy.parse_rule(PPD20, "t"), hubs=["H", "G"], distance_fn=dist,
                        period_days=10.0, large_share=0.1)
    with pytest.raises(ValueError):
        _build(PPD20, outside="both")


def test_hybrid_leg_mix_follows_the_network_that_supplies_the_leg_traffic():
    """Leg aircraft: any P2P-sourced route on the leg -> the P2P entry; only HS-sourced routes -> the HS entry; a leg
    only P2P has comes from P2P; every HS leg stays in the base mix (the response pools are built from its observed legs)."""
    p2p_mix = {("A", "B"): {"id": "p2p-AB"}, ("A", "H"): {"id": "p2p-AH"}, ("H", "G"): {"id": "p2p-HG"},
               ("B", "A"): {"id": "p2p-BA"}, ("B", "H"): {"id": "p2p-BH"}, ("H", "A"): {"id": "p2p-HA"}}
    hs_mix = {("A", "B"): {"id": "hs-AB"}, ("A", "H"): {"id": "hs-AH"}, ("B", "H"): {"id": "hs-BH"}, ("H", "A"): {"id": "hs-HA"},
              ("H", "C"): {"id": "hs-HC"}}
    plan = _build(PPD20)    # A>B nonstop (P2P); B>A connects B-H-A (HS); A>H nonstop; C>A C-H-A (identical, P2P-sourced); H>C P2P H-G-C
    mix, src = hy.hybrid_leg_mix(plan, p2p_mix, hs_mix, {("A", "B"): "p", ("A", "H"): "p"},
                                 {("A", "B"): "h", ("A", "H"): "h", ("B", "H"): "h", ("H", "A"): "h", ("H", "C"): "h"})
    assert mix[("A", "B")]["id"] == "p2p-AB" and src[("A", "B")] == "p"      # P2P-sourced market A>B
    assert mix[("A", "H")]["id"] == "p2p-AH"      # A>H: P2P-sourced (outside = p2p)
    assert mix[("H", "G")]["id"] == "p2p-HG"      # only P2P has it
    assert mix[("B", "H")]["id"] == "hs-BH"       # B>A's connected route is the only traffic on B->H: HS-sourced
    assert mix[("H", "A")]["id"] == "p2p-HA"      # shared: B>A (HS-sourced) and C>A (P2P-sourced) -> P2P entry
    assert mix[("H", "C")]["id"] == "hs-HC"       # H>C's own HS leg: no route of the hybrid uses it, base HS mix stays
    plan_hs = _build(PPD20, outside="hs")
    mix2, _ = hy.hybrid_leg_mix(plan_hs, p2p_mix, hs_mix, {}, {})
    assert mix2[("A", "H")]["id"] == "hs-AH"       # outside='hs': A>H is HS-sourced; C>A (H->A) HS-sourced too
    assert mix2[("H", "A")]["id"] == "hs-HA"
    assert set(hs_mix) <= set(mix) and set(hs_mix) <= set(mix2)       # base = the full HS mix


def test_p2p_mix_enters_only_through_p2p_sourced_routes():
    """With every market HS-sourced (rule 'connect', outside 'hs') nothing of the P2P mix may enter, whatever p2p_mix holds."""
    p2p_mix = {("A", "H"): {"id": "p2p-AH"}, ("H", "C"): {"id": "p2p-HC"}, ("H", "B"): {"id": "p2p-HB"}}
    hs_mix = {("A", "H"): {"id": "hs-AH"}, ("H", "C"): {"id": "hs-HC"}, ("H", "B"): {"id": "hs-HB"}}
    mix, _ = hy.hybrid_leg_mix(_build(ALWAYS_CONNECT, outside="hs"), p2p_mix, hs_mix, {}, {})
    assert {k: v["id"] for k, v in mix.items()} == {k: v["id"] for k, v in hs_mix.items()}
    mix_p, _ = hy.hybrid_leg_mix(_build(ALWAYS_CONNECT, outside="p2p"), p2p_mix, hs_mix, {}, {})
    assert mix_p[("A", "H")]["id"] == "p2p-AH"      # A>H nonstop in P2P and outside = p2p


# ═══════════════════════════════════════════════════════════════════════════
# the pipeline (hand numbers)
# ═══════════════════════════════════════════════════════════════════════════
_HDR = ("DEPARTURES_PERFORMED,SEATS,PASSENGERS,DISTANCE,AIR_TIME,UNIQUE_CARRIER,"
        "ORIGIN,DEST,AIRCRAFT_TYPE,AIRCRAFT_CONFIG,YEAR,MONTH\n")
_SEGS = [("BOS", "ORD", "614", 150), ("ORD", "BOS", "614", 150), ("BOS", "DEN", "674", 50), ("DEN", "BOS", "674", 50),
         ("BOS", "SFO", "614", 150), ("SFO", "BOS", "614", 150), ("JFK", "ORD", "614", 150), ("ORD", "JFK", "614", 150),
         ("ORD", "SFO", "614", 150), ("SFO", "ORD", "614", 150), ("DEN", "PHX", "614", 150), ("PHX", "DEN", "614", 150),
         ("ORD", "PHX", "614", 150), ("PHX", "ORD", "614", 150), ("DEN", "SFO", "614", 150), ("SFO", "DEN", "614", 150),
         ("JFK", "DEN", "614", 150), ("DEN", "JFK", "614", 150), ("ORD", "DEN", "614", 150), ("DEN", "ORD", "614", 150),
         ("BOS", "SFO", "674", 50), ("SFO", "BOS", "674", 50)]
_DEMAND = [("BOS", "SFO", 5000.0), ("SFO", "BOS", 800.0), ("BOS", "PHX", 5000.0), ("JFK", "SFO", 5000.0),
           ("BOS", "ORD", 5000.0), ("JFK", "ORD", 50.0), ("JFK", "DEN", 3000.0), ("DEN", "JFK", 30.0)]


def _fake_perf(code, nm):
    return {"fuel_kg": 1000.0 + nm, "nox_kg": 10.0}


def _world(tmp_path, demand=_DEMAND):
    d = tmp_path / "d.csv"
    d.write_text("origin,destination,passengers\n" + "".join(f"{o},{x},{p}\n" for o, x, p in demand))
    t = tmp_path / "t.csv"
    t.write_text(_HDR + "".join(
        f"20.0,{20 * s},{int(20 * s * 0.8)},1000.0,120.0,UA,{o},{x},{c},1,2019,1\n" for o, x, c, s in _SEGS))
    return d, t


def _run(tmp_path, rule=None, name="out", demand=_DEMAND, **kw):
    d, t = _world(tmp_path, demand)
    out = tmp_path / name
    out.mkdir(exist_ok=True)
    if rule is not None:
        kw.setdefault("structure", "hybrid")
        kw["hybrid_rule"] = hy.parse_rule(rule, "test-rule")
    kw.setdefault("p2p_rule", "adr0009")
    rc = pipeline.run_pipeline(str(d), ["ORD", "DEN"], [str(t)], str(out), _fake_perf, **kw)
    return rc, out


def _rows(out, struct):
    with open(out / "segments.csv", newline="") as f:
        return {(r["origin"], r["dest"]): r for r in csv.DictReader(f) if r["structure"] == struct}


def _totals(out):
    return json.loads((out / "pipeline_totals.json").read_text())


def _nm(a, b):
    return distance_nm(a, b)


def test_hybrid_hand_numbers_mixed_rule(tmp_path):
    """BOS->SFO (55.6/day > 20) connects BOS-ORD-SFO; SFO->BOS (8.9/day) stays nonstop (filtered mix 614 only:
    150 seats x 0.8 = 120 pax/flight).  Leg loads / flights / fuel by hand (module docstring)."""
    rc, out = _run(tmp_path, PPD20)
    assert rc == 0
    legs = _rows(out, "hybrid")
    load = {("BOS", "ORD"): 15000.0, ("ORD", "SFO"): 10000.0, ("SFO", "BOS"): 800.0, ("ORD", "PHX"): 5000.0,
            ("JFK", "ORD"): 5050.0, ("JFK", "DEN"): 3000.0, ("DEN", "ORD"): 30.0, ("ORD", "JFK"): 30.0}
    assert set(legs) == set(load)
    for leg, q in load.items():
        assert float(legs[leg]["passengers"]) == pytest.approx(q, rel=1e-12)
        assert float(legs[leg]["flights"]) == pytest.approx(q / 120.0, rel=1e-12)
        assert float(legs[leg]["fuel_kg"]) == pytest.approx(q / 120.0 * (1000.0 + _nm(*leg)), rel=1e-9)
    t = _totals(out)["hybrid"]
    assert t["passengers"] == pytest.approx(sum(p for *_, p in _DEMAND))
    assert t["flights"] == pytest.approx(sum(load.values()) / 120.0, rel=1e-12)
    assert t["passenger_legs"] == pytest.approx(5000 * 2 + 800 + 5000 * 2 + 5000 * 2 + 5000 + 50 + 3000 + 30 * 2)
    assert t["fuel_kg"] == pytest.approx(sum(q / 120.0 * (1000.0 + _nm(*l)) for l, q in load.items()), rel=1e-9)


def test_kept_nonstop_leg_uses_the_p2p_filtered_mix_not_the_hs_mix(tmp_path):
    """BOS-SFO is flown by b738 (150 seats) AND e145 (50 seats): the T-100 mix has 100 seats/departure (62.5
    flights for 5000 pax), the ADR 0009 filter drops the e145 (150 seats: 41.67 flights).  A hybrid that keeps
    the market nonstop must use the filtered mix.  Catches taking the hub-and-spoke mix for every leg."""
    rule = rule_dict([{"if": [], "nonstop": True}])
    rc, out = _run(tmp_path, rule)
    assert float(_rows(out, "hybrid")[("BOS", "SFO")]["flights"]) == pytest.approx(5000.0 / 120.0, rel=1e-12)


def test_always_nonstop_hybrid_is_the_p2p_network_leg_by_leg(tmp_path):
    rc, out = _run(tmp_path, ALWAYS_NONSTOP)
    assert rc == 0
    h, p = _rows(out, "hybrid"), _rows(out, "p2p")
    assert set(h) == set(p)
    for k in h:
        assert [h[k][c] for c in h[k] if c != "structure"] == [p[k][c] for c in p[k] if c != "structure"]
    t = _totals(out)
    for key in ("passengers", "passenger_legs", "flights", "fuel_kg", "nox_kg"):
        assert t["hybrid"][key] == t["p2p"][key]


def test_always_connect_with_hs_outside_is_the_hs_network_leg_by_leg(tmp_path):
    rc, out = _run(tmp_path, ALWAYS_CONNECT, hybrid_outside="hs")
    assert rc == 0
    h, s = _rows(out, "hybrid"), _rows(out, "hub_spoke")
    assert set(h) == set(s)
    for k in h:
        assert [h[k][c] for c in h[k] if c != "structure"] == [s[k][c] for c in s[k] if c != "structure"]
    t = _totals(out)
    for key in ("passengers", "passenger_legs", "flights", "fuel_kg", "nox_kg"):
        assert t["hybrid"][key] == t["hub_spoke"][key]


def test_default_outside_is_p2p_and_differs_from_hs_only_on_the_forced_connection(tmp_path):
    (tmp_path / "a").mkdir(); (tmp_path / "b").mkdir()
    _, a = _run(tmp_path / "a", ALWAYS_CONNECT)
    _, b = _run(tmp_path / "b", ALWAYS_CONNECT, hybrid_outside="hs")
    ra, rb = _rows(a, "hybrid"), _rows(b, "hybrid")
    # DEN->JFK (30 pax, below the floor): P2P connects DEN-ORD-JFK, HS flies it nonstop
    assert ("DEN", "JFK") not in ra and ("DEN", "JFK") in rb
    assert float(ra[("DEN", "ORD")]["passengers"]) == 30.0 and ("DEN", "ORD") not in rb


def test_pure_networks_are_unchanged_by_asking_for_a_hybrid(tmp_path):
    """The hybrid is added, never substituted: p2p and hub_spoke rows and totals equal the two-structure run."""
    (tmp_path / "a").mkdir(); (tmp_path / "b").mkdir()
    _, base = _run(tmp_path / "a")
    _, hyb = _run(tmp_path / "b", PPD20)
    for st in ("p2p", "hub_spoke"):
        assert _rows(base, st) == _rows(hyb, st)
        assert _totals(base)[st] == _totals(hyb)[st]


def test_passenger_conservation_and_invariants_hold_for_random_rules(tmp_path):
    """Property: any rule on any threshold gives a hybrid whose passengers per OD equal demand, whose routes
    are P2P or HS routes of the same market, and which the run itself accepts (rc 0)."""
    rng = random.Random(3)
    for i in range(6):
        thr = rng.uniform(0.0, 80.0)
        rule = rule_dict([{"if": [{"feature": "passengers_per_day", "op": "<=", "threshold": thr}], "nonstop": rng.random() < .5},
                          {"if": [{"feature": "passengers_per_day", "op": ">", "threshold": thr}], "nonstop": rng.random() < .5}])
        sub = tmp_path / f"r{i}"; sub.mkdir()
        rc, out = _run(sub, rule, hybrid_outside=rng.choice(["p2p", "hs"]))
        assert rc == 0
        t = _totals(out)
        assert t["hybrid"]["passengers"] == pytest.approx(t["p2p"]["passengers"], rel=1e-12)
        hr = list(csv.DictReader(open(out / "hybrid_routes.csv")))
        got = {(r["origin"], r["dest"]): float(r["passengers"]) for r in hr}
        assert got == {(o, d): p for o, d, p in _DEMAND}
        for r in hr:
            assert r["route"] in (r["p2p_route"], r["hs_route"])


def test_observed_gauge_hybrid_fuel_is_the_leg_sum_of_per_passenger_costs(tmp_path):
    """Under the observed gauge each leg's fuel is linear in its passengers.  Hybrid fuel = sum of
    (passengers on leg x fuel per passenger of that leg in the network whose mix it uses): derived here from the
    pure networks' own rows and the hybrid routes, independently of the hybrid mix code."""
    rc, out = _run(tmp_path, PPD20)
    h, s, p = _rows(out, "hybrid"), _rows(out, "hub_spoke"), _rows(out, "p2p")
    for leg, row in h.items():
        src = p if leg in p else s
        if leg in p and leg in s and not math.isclose(float(p[leg]["flights"]) / float(p[leg]["passengers"]),
                                                       float(s[leg]["flights"]) / float(s[leg]["passengers"])):
            src = p
        per_pax = float(src[leg]["fuel_kg"]) / float(src[leg]["passengers"])
        assert float(row["fuel_kg"]) == pytest.approx(float(row["passengers"]) * per_pax, rel=1e-9)


def test_manifest_records_the_rule_and_the_decision_counts(tmp_path):
    rc, out = _run(tmp_path, PPD20)
    m = json.loads((out / "manifest.json").read_text())
    h = m["parameters"]["hybrid"]
    assert m["parameters"]["structure"] == "hybrid"
    assert h["rule_sha256"] == hy.parse_rule(PPD20, "x").sha256 and h["outside"] == "p2p"
    assert h["rule"]["leaves"] == PPD20["leaves"]
    assert h["decision_set"]["markets"] == 2 and h["decision_set"]["connected_markets"] == 1
    assert h["decision_set"]["connected_passengers"] == 5000.0
    assert h["markets_by_case"]["p2p_nonstop_hs_connecting"] == 2
    assert "hybrid" in (out / "MODEL.txt").read_text().lower()
    assert "hybrid_routes.csv" in m["outputs"]
    tot = _totals(out)
    assert tot["structure"] == "hybrid" and "hybrid" in tot


def test_default_run_has_no_hybrid_trace_and_is_byte_identical_to_before(tmp_path):
    """sha256 of segments.csv / pipeline_totals.json of this fixture, recorded from main (10a5d72) BEFORE the
    change (scratch/golden.py).  Catches any leak of the hybrid into default output."""
    import hashlib
    rc, out = _run(tmp_path)
    assert rc == 0
    assert hashlib.sha256((out / "segments.csv").read_bytes()).hexdigest() == \
        "c7fa2d71079faac650d73b9a10eb8096edb31db3b78cf8569be1e8cb6c7a84e3"
    assert "hybrid" not in (out / "pipeline_totals.json").read_text()
    assert not (out / "hybrid_routes.csv").exists()


@pytest.mark.parametrize("kw", [dict(structure="triangle"), dict(structure="hybrid"), dict(hybrid_outside="neither"),
                                dict(structure="both", hybrid_rule="x")])
def test_bad_hybrid_options_are_rejected_before_anything_is_written(tmp_path, kw):
    if kw.get("structure") == "hybrid" and "hybrid_rule" not in kw:
        pass                                                # structure=hybrid without a rule
    if "hybrid_rule" in kw:
        kw["hybrid_rule"] = hy.parse_rule(PPD20, "x")
    rc, out = _run(tmp_path, None, **kw)
    assert rc == 2 and list(out.iterdir()) == []


def test_responsive_gauge_hybrid_responds_to_the_hybrid_loads(tmp_path):
    """With the demand-responsive gauge the leg aircraft respond to the hybrid's own loads: BOS-ORD carries
    15000 in HS and in this hybrid (BOS->SFO connects), but SFO-BOS carries 800 only when ... the response is
    a function of the leg's load, so the always-nonstop hybrid still equals P2P and always-connect/hs equals HS."""
    import gauge as gg
    import p2p_rule as pr
    nb = len(pr.DEFAULT_BAND_EDGES_NM) + 1
    gp = gg.GaugeParams(band_edges_nm=pr.DEFAULT_BAND_EDGES_NM, seats_elasticity=(0.3,) * nb,
                        lf_elasticity=(0.05,) * nb, lf_range=((0.5, 0.9),) * nb)
    (tmp_path / "a").mkdir(); (tmp_path / "b").mkdir(); (tmp_path / "c").mkdir()
    rc, a = _run(tmp_path / "a", ALWAYS_NONSTOP, gauge="responsive", gauge_params=gp)
    assert rc == 0
    for k, r in _rows(a, "hybrid").items():
        assert r["flights"] == _rows(a, "p2p")[k]["flights"]
    rc, b = _run(tmp_path / "b", ALWAYS_CONNECT, hybrid_outside="hs", gauge="responsive", gauge_params=gp)
    for k, r in _rows(b, "hybrid").items():
        assert r["fuel_kg"] == _rows(b, "hub_spoke")[k]["fuel_kg"]
    rc, c = _run(tmp_path / "c", PPD20, gauge="responsive", gauge_params=gp)
    cov = json.loads((c / "coverage.json").read_text())["gauge"]
    assert "hybrid" in cov and cov["hybrid"]["legs"] > 0


def test_cli_structure_hybrid_reads_the_rule_file_and_records_it(tmp_path):
    """--structure hybrid --hybrid-rule FILE end to end through cli.main_pipeline; --structure/--hybrid-rule
    must come together (exit 2, nothing written); the rule's file hash lands in the manifest."""
    import hashlib
    import unittest.mock as mock
    import cli
    import perf_cache
    d, t = _world(tmp_path)
    rf = tmp_path / "rule.json"
    rf.write_text(json.dumps(PPD20))
    res = {}
    for name, extra in (("hyb", ["--structure", "hybrid", "--hybrid-rule", str(rf), "--hybrid-outside", "hs"]),
                        ("norule", ["--structure", "hybrid"]), ("norule2", ["--hybrid-rule", str(rf)]),
                        ("badfile", ["--structure", "hybrid", "--hybrid-rule", str(tmp_path / "nope.json")])):
        out = tmp_path / name
        out.mkdir()
        with mock.patch.object(perf_cache, "CachedPerf", lambda **kw: _fake_perf):
            res[name] = (cli.main_pipeline(["--demand", str(d), "--hubs", "ORD,DEN", "--t100", str(t), "--out", str(out),
                                            "--species", "none", "--p2p-rule", "adr0009"] + extra), out)
    assert res["hyb"][0] == 0
    h = json.loads((res["hyb"][1] / "manifest.json").read_text())["parameters"]["hybrid"]
    assert h["rule_sha256"] == hashlib.sha256(rf.read_bytes()).hexdigest() and h["outside"] == "hs"
    for k in ("norule", "norule2", "badfile"):
        assert res[k][0] == 2 and list(res[k][1].iterdir()) == []


def test_lf_floor_binds_on_the_hybrid_like_on_the_pure_networks(tmp_path):
    """T-100 load factor is 0.8; lf_floor 0.9 raises the effective LF, so SFO->BOS (800 pax, one b738 type,
    150 seats) needs 800 / (150 x 0.9) = 5.926 flights in the hybrid as in P2P (not 800 / 120 = 6.667).
    Catches a hybrid that skips the NW-57 floors."""
    rc, out = _run(tmp_path, ALWAYS_NONSTOP, lf_floor=0.9)
    assert rc == 0
    assert float(_rows(out, "hybrid")[("SFO", "BOS")]["flights"]) == pytest.approx(800.0 / (150.0 * 0.9), rel=1e-12)
    g = json.loads((out / "coverage.json").read_text())["lf_guard"]["hybrid"]
    assert g["segments_lf_floored"] > 0
