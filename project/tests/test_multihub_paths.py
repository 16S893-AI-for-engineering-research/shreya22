"""
NW-35: multi-hub hub-and-spoke routes must be simple paths with a stated
maximum number of hub stops.

Scientific contract
-------------------
The hub-and-spoke builder routes O -> H(O) -> H(D) -> D, so a legal route has
  * no repeated airport (a simple path),
  * every interior node a hub,
  * at most MAX_HUB_STOPS = 2 interior (hub) stops.
Expected values below are derived by hand from that rule, not by calling the
function under test.

Mistakes each group should catch
--------------------------------
  A. a validator that only looks at endpoints / only one hub / is a no-op,
  B. an off-by-one in the stop limit (rejects 2 stops, or accepts 3),
  C. the builder emitting a loop for some hub set / assignment (property),
  D. the check existing but never being called by pipeline.run_pipeline or
     cli.main (wiring).
"""
from __future__ import annotations

import pathlib
import random
import sys

import pytest

_THIS_DIR = pathlib.Path(__file__).resolve().parent
_SRC_DIR = _THIS_DIR.parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from networks import ODDemand, RouteFlow, build_routes_hub_spoke  # noqa: E402
import invariants  # noqa: E402
from invariants import (  # noqa: E402
    MAX_HUB_STOPS,
    check_hub_spoke_routes,
    check_max_hub_stops,
)

_FIXTURES = _THIS_DIR / "fixtures"
_HUBS = ["ORD", "DEN"]


def _rf(*route, pax=10.0):
    return RouteFlow(route[0], route[-1], tuple(route), pax)


# ---------------------------------------------------------------------------
# A/B. Rejection of hand-built bad multi-hub routes
# ---------------------------------------------------------------------------

def test_max_hub_stops_constant_is_two():
    """Example. The builder emits O->H(O)->H(D)->D: two stops is the stated max."""
    assert MAX_HUB_STOPS == 2


def test_rejects_spoke_hub_hub_same_spoke_loop():
    """
    Example (the NW-27 known limit): BOS -> ORD -> DEN -> BOS.
    Both interior nodes are hubs, so check_hub_intermediates passes, and it has
    exactly 2 stops, so the stop limit passes: ONLY the simple-path check
    rejects it (BOS repeated at positions 0 and 3).
    Cannot catch: a loop that is not endpoint-to-endpoint.
    """
    bad = _rf("BOS", "ORD", "DEN", "BOS")
    invariants.check_hub_intermediates([bad], _HUBS)  # passes alone
    check_max_hub_stops([bad])                        # passes alone
    with pytest.raises(ValueError, match="BOS"):
        check_hub_spoke_routes([bad], _HUBS)


def test_rejects_hub_a_hub_b_hub_a_loop():
    """
    Example: ORD -> DEN -> ORD (two-node-plus loop between hubs, destination
    equals origin).  ORD repeated at 0 and 2.
    """
    with pytest.raises(ValueError, match="ORD"):
        check_hub_spoke_routes([_rf("ORD", "DEN", "ORD")], _HUBS)


def test_rejects_interior_hub_repeated():
    """Example: BOS -> ORD -> DEN -> ORD -> SFO revisits hub ORD in the interior."""
    with pytest.raises(ValueError, match="ORD"):
        check_hub_spoke_routes([_rf("BOS", "ORD", "DEN", "ORD", "SFO")], _HUBS)


def test_rejects_three_hub_stops_even_if_distinct():
    """
    Example: BOS -> ORD -> DEN -> MSP -> SFO is a simple path through three
    distinct hubs; only the stop limit (3 > 2) can reject it.
    Cannot catch: off-by-one that allows 3 stops.
    """
    hubs = ["ORD", "DEN", "MSP"]
    bad = _rf("BOS", "ORD", "DEN", "MSP", "SFO")
    invariants.check_simple_path([bad])
    invariants.check_hub_intermediates([bad], hubs)
    with pytest.raises(ValueError, match="(?i)stops"):
        check_hub_spoke_routes([bad], hubs)


def test_accepts_exactly_two_hub_stops():
    """Example: BOS -> ORD -> DEN -> SFO has 2 stops = the limit, so it is legal."""
    assert check_hub_spoke_routes([_rf("BOS", "ORD", "DEN", "SFO")], _HUBS) is None


@pytest.mark.parametrize(
    "route",
    [("BOS", "SFO"), ("BOS", "ORD", "SFO"), ("ORD", "DEN"), ("ORD", "BOS")],
)
def test_accepts_zero_and_one_stop_routes(route):
    """Example: nonstop and one-stop routes are legal."""
    assert check_hub_spoke_routes([_rf(*route)], _HUBS) is None


def test_max_hub_stops_parameter_is_respected():
    """Metamorphic: tightening the limit to 1 rejects a 2-stop route that passes at 2."""
    r = _rf("BOS", "ORD", "DEN", "SFO")
    assert check_max_hub_stops([r], 2) is None
    with pytest.raises(ValueError):
        check_max_hub_stops([r], 1)
    assert check_max_hub_stops([_rf("BOS", "SFO")], 0) is None
    with pytest.raises(ValueError):
        check_max_hub_stops([_rf("BOS", "ORD", "SFO")], 0)


def test_negative_max_hub_stops_rejected():
    """Negative: a negative limit is a caller error, not 'reject everything'."""
    with pytest.raises(ValueError, match="max_hub_stops"):
        check_max_hub_stops([_rf("A", "B")], -1)


def test_bad_record_after_good_ones_is_found_in_generator():
    """Example: a generator input is fully consumed; the later bad record is caught."""
    good = _rf("BOS", "ORD", "SFO")
    bad = _rf("BOS", "ORD", "DEN", "BOS")
    with pytest.raises(ValueError):
        check_hub_spoke_routes((r for r in [good, good, bad]), _HUBS)


def test_non_hub_interior_still_rejected_by_combined_check():
    """Example: the combined check retains the hub-intermediate guard."""
    with pytest.raises(ValueError, match="SFO"):
        check_hub_spoke_routes([_rf("BOS", "SFO", "DEN")], _HUBS)


# ---------------------------------------------------------------------------
# C. Property: real builder output passes for random hub sets and assignments
# ---------------------------------------------------------------------------

_POOL = ["BOS", "JFK", "ORD", "DEN", "SFO", "LAX", "ATL", "DFW", "MSP", "DTW",
         "SEA", "PHX", "MIA", "IAH"]


@pytest.mark.parametrize("seed", range(40))
def test_builder_output_satisfies_multihub_contract(seed):
    """
    Property (40 seeded random cases): for a random hub set (1-4 hubs), a random
    explicit assignment of non-hubs to hubs, and all ordered OD pairs of
    distinct airports, every route is simple, has hub interiors and at most
    MAX_HUB_STOPS stops.
    Cannot catch: loops only possible for self-demand (O == D), which is
    excluded here and tested separately.
    """
    rng = random.Random(seed)
    k = rng.randint(1, 4)
    hubs = rng.sample(_POOL, k)
    assign = {a: rng.choice(hubs) for a in _POOL if a not in hubs}
    demand = [ODDemand(o, d, 1.0) for o in _POOL for d in _POOL if o != d]
    routes = build_routes_hub_spoke(demand, hubs=hubs, assign=assign)
    assert len(routes) == len(demand)
    assert check_hub_spoke_routes(routes, hubs) is None
    assert max(len(r.route) - 2 for r in routes) <= MAX_HUB_STOPS


def test_builder_with_default_assignment_satisfies_contract():
    """Property: the assign=None fallback (everything to first hub) also passes."""
    hubs = ["ORD", "DEN", "MSP"]
    demand = [ODDemand(o, d, 1.0) for o in _POOL for d in _POOL if o != d]
    routes = build_routes_hub_spoke(demand, hubs=hubs)
    assert check_hub_spoke_routes(routes, hubs) is None


def test_two_hub_routes_actually_occur_in_property_domain():
    """
    Guard against a vacuous property: with two hubs and a split assignment the
    builder does produce spoke->hubA->hubB->spoke (2 stops), so the 2-stop
    branch is really exercised.  Expected route written by hand.
    """
    routes = build_routes_hub_spoke(
        [ODDemand("BOS", "SFO", 1.0)], hubs=["ORD", "DEN"],
        assign={"BOS": "ORD", "SFO": "DEN"}, hub_routing="two",  # NW-54: 'single' never chains
    )
    assert routes[0].route == ("BOS", "ORD", "DEN", "SFO")
    assert check_hub_spoke_routes(routes, ["ORD", "DEN"]) is None


def test_self_demand_through_a_hub_is_caught():
    """
    Documented edge: an O == D record (not expected in DB1B-derived demand) is
    routed O -> H(O) -> O by the builder; the combined check rejects it rather
    than letting a round trip into the totals.
    """
    routes = build_routes_hub_spoke([ODDemand("BOS", "BOS", 1.0)], hubs=["ORD"])
    assert routes[0].route == ("BOS", "ORD", "BOS")
    with pytest.raises(ValueError, match="BOS"):
        check_hub_spoke_routes(routes, ["ORD"])


# ---------------------------------------------------------------------------
# D. Wiring: pipeline.run_pipeline and cli.main must call the check
# ---------------------------------------------------------------------------

def _looping_builder(original):
    """Return a hub-spoke builder whose first route is BOS->ORD->DEN->BOS-style loop.

    Passengers and endpoints are preserved so that ONLY the multi-hub check can
    stop the run (not endpoint/non-negative/conservation checks).
    """
    def _build(demand, hubs, assign=None, **kw):
        routes = original(demand, hubs=hubs, assign=assign, **kw)
        r = routes[0]
        looped = RouteFlow(
            r.origin, r.destination,
            (r.origin, "ORD", "DEN", r.origin, r.destination), r.passengers,
        )
        # endpoints still match (route[0]==origin, route[-1]==destination)
        return [looped] + routes[1:]
    return _build


def _tiny3(tmp_path):
    d = tmp_path / "d.csv"
    d.write_text("origin,destination,passengers\nBOS,ORD,100.0\nORD,SFO,80.0\nBOS,SFO,60.0\n")
    t = tmp_path / "t.csv"
    t.write_text(
        "DEPARTURES_PERFORMED,SEATS,PASSENGERS,DISTANCE,AIR_TIME,"
        "UNIQUE_CARRIER,ORIGIN,DEST,AIRCRAFT_TYPE,AIRCRAFT_CONFIG,YEAR,MONTH\n"
        "10.0,1500.0,1200.0,867.0,120.0,UA,BOS,ORD,614,1,2019,1\n"
        "8.0,1200.0,960.0,1600.0,230.0,UA,ORD,SFO,614,1,2019,1\n"
        "5.0,750.0,600.0,2700.0,330.0,UA,BOS,SFO,614,1,2019,1\n"
    )
    return d, t


def test_pipeline_refuses_looped_multihub_route(tmp_path, capsys):
    """
    Wiring, negative: run_pipeline returns 3, writes nothing, and the stderr
    message is the simple-path violation (not some other check).
    Cannot catch: a check that is in invariants.py but never called.
    """
    import unittest.mock as mock
    import pipeline
    import networks

    d, t = _tiny3(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    looper = _looping_builder(networks.build_routes_hub_spoke)
    with mock.patch("pipeline.build_routes_hub_spoke", looper):
        rc = pipeline.run_pipeline(
            demand_path=str(d), hubs=["ORD", "DEN"], t100_paths=[str(t)],
            out_dir=str(out),
            perf_fn=lambda code, nm: {"fuel_kg": 1000.0, "nox_kg": 10.0},
            p2p_rule="all",
        )
    assert rc == 3
    assert list(out.iterdir()) == []
    assert "Simple-path violation" in capsys.readouterr().err


def test_pipeline_forced_p2p_connection_routes_are_checked(tmp_path, capsys):
    """
    Wiring, negative: under p2p_rule='observed', pairs without a nonstop in T-100
    are routed via hubs by _build_p2p_observed; those routes must be checked
    too.  We loop the builder that _build_p2p_observed uses.
    """
    import unittest.mock as mock
    import pipeline
    import networks

    d, t = _tiny3(tmp_path)
    # T-100 without BOS->SFO so that BOS->SFO is forced via a hub in the P2P network
    t.write_text(
        "DEPARTURES_PERFORMED,SEATS,PASSENGERS,DISTANCE,AIR_TIME,"
        "UNIQUE_CARRIER,ORIGIN,DEST,AIRCRAFT_TYPE,AIRCRAFT_CONFIG,YEAR,MONTH\n"
        "10.0,1500.0,1200.0,867.0,120.0,UA,BOS,ORD,614,1,2019,1\n"
        "8.0,1200.0,960.0,1600.0,230.0,UA,ORD,SFO,614,1,2019,1\n"
    )
    out = tmp_path / "out"
    out.mkdir()
    original = networks.build_routes_hub_spoke

    def _loop_single(demand, hubs, assign=None, **kw):
        routes = original(demand, hubs=hubs, assign=assign, **kw)
        return [
            RouteFlow(r.origin, r.destination,
                      (r.origin, "ORD", "DEN", r.origin, r.destination), r.passengers)
            for r in routes
        ]

    # Only the forced-connection calls (one OD record per call) are looped; the
    # real HS network call (the whole demand list) is left alone, so a failure
    # here can only come from checking the P2P routes.
    def _selective(demand, hubs, assign=None, **kw):
        demand = list(demand)
        if len(demand) == 1:
            return _loop_single(demand, hubs, assign, **kw)
        return original(demand, hubs=hubs, assign=assign, **kw)

    with mock.patch("pipeline.build_routes_hub_spoke", _selective):
        rc = pipeline.run_pipeline(
            demand_path=str(d), hubs=["ORD", "DEN"], t100_paths=[str(t)],
            out_dir=str(out),
            perf_fn=lambda code, nm: {"fuel_kg": 1000.0, "nox_kg": 10.0},
            p2p_rule="observed",
        )
    assert rc == 3
    assert list(out.iterdir()) == []
    assert "Simple-path violation" in capsys.readouterr().err


def test_cli_refuses_looped_multihub_route(tmp_path, capsys):
    """Wiring, negative: cli.main returns 3 with empty --out on a looped route."""
    import unittest.mock as mock
    import cli as cli_mod
    import networks

    d, _ = _tiny3(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    looper = _looping_builder(networks.build_routes_hub_spoke)
    with mock.patch("cli.build_routes_hub_spoke", looper):
        rc = cli_mod.main(["--demand", str(d), "--hubs", "ORD,DEN", "--out", str(out)])
    assert rc == 3
    assert list(out.iterdir()) == []
    assert "Simple-path violation" in capsys.readouterr().err
