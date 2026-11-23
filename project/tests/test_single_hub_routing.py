"""
NW-54 (ADR 0010): one hub per itinerary, and the national 2019 carrier hub list.

Scientific contract (expected values are derived by hand below, never by
calling the function under test)
-------------------------------------------------------------------------
Single-hub mode (``hub_routing='single'``, the default):
  * O or D is a hub                 -> nonstop [O, D]  (no hub stop)
  * H(O) == H(D)                    -> [O, H, D]
  * H(O) != H(D), both spokes       -> [O, h, D] with h in {H(O), H(D)}
        h = argmin over those two of d(O,h)+d(h,D)  ('min_detour', default);
        exact ties go to the hub earlier in the hub list;
        'origin' / 'destination' force H(O) / H(D).
  * never more than ONE interior node.
Two-hub mode (``hub_routing='two'``) is the pre-NW-54 rule, kept for
sensitivity runs.

Geometry used for the worked examples (distance = |x_a - x_b|, a 1-D world):
    H1 at 0, H2 at 100; spokes at 10, 30, 40, 70, 90.
    nearest hub: 10->H1, 30->H1, 40->H1 (40<60), 70->H2, 90->H2.

Mistakes each test should catch
-------------------------------
  A. still chaining spoke-hubA-hubB-spoke in single mode,
  B. choosing the hub by origin only / by list order instead of by detour,
  C. direction asymmetry (O->D and D->O using different hubs),
  D. a hub endpoint still getting a hub stop,
  E. the invariant allowing 2 stops in single mode (wiring),
  F. the choice not recorded in manifest / MODEL.txt / totals,
  G. a hub list that is not sourced, has duplicates, or contains airports
     that are only large (not hubs).
"""
from __future__ import annotations

import json
import pathlib
import random
import subprocess
import sys
from collections import defaultdict

import pytest

_THIS_DIR = pathlib.Path(__file__).resolve().parent
_SRC_DIR = _THIS_DIR.parent / "src"
_REPO = _THIS_DIR.parent.parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from networks import ODDemand, build_routes_hub_spoke  # noqa: E402
from hubs import assign_hubs  # noqa: E402
from invariants import check_hub_spoke_routes  # noqa: E402

_X = {"H1": 0.0, "H2": 100.0, "A": 10.0, "B": 30.0, "C": 40.0, "D": 70.0, "E": 90.0}


def _d(a: str, b: str) -> float:
    return abs(_X[a] - _X[b])


def _route(o, d, hubs=("H1", "H2"), **kw):
    assign = assign_hubs(list(_X), hubs, _d)
    out = build_routes_hub_spoke(
        [ODDemand(o, d, 5.0)], hubs=list(hubs), assign=assign, distance_fn=_d, **kw
    )
    assert len(out) == 1
    return out[0].route


# ---------------------------------------------------------------------------
# Worked examples
# ---------------------------------------------------------------------------

def test_same_hub_spokes_connect_at_their_common_hub():
    # A(10) and B(30) are both nearest H1.
    assert _route("A", "B") == ("A", "H1", "B")


def test_different_hubs_connect_at_one_hub_not_two():
    # A->H1, D->H2.  Two-hub rule would give (A,H1,H2,D).  Detour via H1 =
    # 10+70 = 80; via H2 = 90+30 = 120  -> H1.
    assert _route("A", "D") == ("A", "H1", "D")


def test_min_detour_picks_destination_hub_when_shorter():
    # C(40)->H1, E(90)->H2.  Via H1: 40+90 = 130; via H2: 60+10 = 70 -> H2.
    # (An origin-only rule would wrongly give H1.)
    assert _route("C", "E") == ("C", "H2", "E")


def test_min_detour_is_symmetric_in_direction():
    # Reverse itineraries use the same hub.
    assert _route("E", "C") == ("E", "H2", "C")
    assert _route("D", "A") == ("D", "H1", "A")


def test_exact_tie_goes_to_first_hub_in_list():
    # B(30), D(70): via H1 = 30+70 = 100; via H2 = 70+30 = 100.  Tie.
    assert _route("B", "D", hubs=("H1", "H2")) == ("B", "H1", "D")
    assert _route("B", "D", hubs=("H2", "H1")) == ("B", "H2", "D")


@pytest.mark.parametrize("o,d", [("H1", "D"), ("D", "H1"), ("H2", "A"), ("A", "H2")])
def test_hub_endpoint_flies_nonstop_with_no_hub_stop(o, d):
    # ADR 0010: 'none if O or D is a hub', even if the other end is a spoke of
    # a different hub (this is the hub-to-spoke leg the ADR anticipates).
    assert _route(o, d) == (o, d)


def test_hub_to_hub_is_nonstop():
    assert _route("H1", "H2") == ("H1", "H2")


def test_origin_and_destination_choices_force_that_hub():
    assert _route("C", "E", single_hub_choice="origin") == ("C", "H1", "E")
    assert _route("C", "E", single_hub_choice="destination") == ("C", "H2", "E")
    # when both ends share a hub the choice is irrelevant
    assert _route("A", "B", single_hub_choice="destination") == ("A", "H1", "B")


def test_two_hub_mode_still_chains_both_hubs():
    assert _route("A", "D", hub_routing="two") == ("A", "H1", "H2", "D")
    assert _route("H1", "D", hub_routing="two") == ("H1", "H2", "D")


def test_default_is_single_hub():
    default = build_routes_hub_spoke(
        [ODDemand("A", "D", 1.0)], hubs=["H1", "H2"],
        assign=assign_hubs(list(_X), ["H1", "H2"], _d), distance_fn=_d)
    assert default[0].route == ("A", "H1", "D")


@pytest.mark.parametrize("kw", [{"hub_routing": "three"}, {"single_hub_choice": "bigger"}])
def test_invalid_option_rejected(kw):
    with pytest.raises(ValueError):
        _route("A", "D", **kw)


# ---------------------------------------------------------------------------
# Properties over random geometries
# ---------------------------------------------------------------------------

def _random_world(seed):
    rng = random.Random(seed)
    n = rng.randint(6, 14)
    pts = {f"N{i}": (rng.uniform(-50, 50), rng.uniform(-50, 50)) for i in range(n)}
    hubs = rng.sample(sorted(pts), rng.randint(1, 4))

    def dist(a, b):
        (x1, y1), (x2, y2) = pts[a], pts[b]
        return ((x1 - x2) ** 2 + (y1 - y2) ** 2) ** 0.5

    demand = [ODDemand(a, b, rng.uniform(0.1, 50)) for a in pts for b in pts if a != b]
    return pts, hubs, dist, demand


@pytest.mark.parametrize("seed", range(40))
def test_property_single_hub_contract(seed):
    pts, hubs, dist, demand = _random_world(seed)
    assign = assign_hubs(list(pts), hubs, dist)
    routes = build_routes_hub_spoke(demand, hubs=hubs, assign=assign, distance_fn=dist)

    # conservation: one route per OD, passengers unchanged
    got = defaultdict(float)
    for r in routes:
        got[(r.origin, r.destination)] += r.passengers
    for rec in demand:
        assert got[(rec.origin, rec.destination)] == pytest.approx(rec.passengers, abs=1e-9)

    check_hub_spoke_routes(routes, hubs, max_hub_stops=1)  # simple, hub interiors, <=1 stop

    by_od = {(r.origin, r.destination): r.route for r in routes}
    hubset = set(hubs)
    for (o, d), route in by_od.items():
        interior = route[1:-1]
        assert len(interior) <= 1
        if o in hubset or d in hubset:
            assert interior == ()                      # D
        elif assign[o] == assign[d]:
            assert interior == (assign[o],)
        else:
            assert len(interior) == 1
            h = interior[0]
            assert h in (assign[o], assign[d])
            other = assign[d] if h == assign[o] else assign[o]
            # chosen detour is minimal among the two candidates
            assert dist(o, h) + dist(h, d) <= dist(o, other) + dist(other, d) + 1e-12
        # C: reverse itinerary uses the same hub
        rev = by_od[(d, o)]
        assert rev == tuple(reversed(route))


@pytest.mark.parametrize("seed", range(15))
def test_property_two_hub_mode_unchanged_from_pre_nw54_rule(seed):
    """Differential: 'two' reproduces the old O,H(O),H(D),D construction."""
    pts, hubs, dist, demand = _random_world(seed)
    assign = assign_hubs(list(pts), hubs, dist)
    routes = build_routes_hub_spoke(demand, hubs=hubs, assign=assign, hub_routing="two")
    for r in routes:
        o, d = r.origin, r.destination
        ho, hd = assign[o], assign[d]
        # old rule, written out per case (independent of networks.py):
        if ho == hd:
            if o == ho or d == ho:
                exp = (o, d)
            else:
                exp = (o, ho, d)
        else:
            exp = tuple(([o] if True else []) + ([ho] if o != ho else [])
                        + ([hd] if hd != d else []) + [d])
            if o == ho and d == hd:
                exp = (o, d)
        assert r.route == exp, (o, d, ho, hd)
        assert len(r.route) - 2 <= 2


# ---------------------------------------------------------------------------
# Invariant wiring
# ---------------------------------------------------------------------------

def test_invariant_rejects_two_stops_when_limit_is_one():
    from networks import RouteFlow
    bad = [RouteFlow("A", "D", ("A", "H1", "H2", "D"), 1.0)]
    check_hub_spoke_routes(bad, ["H1", "H2"])  # default limit 2: fine
    with pytest.raises(ValueError, match="Max-hub-stops"):
        check_hub_spoke_routes(bad, ["H1", "H2"], max_hub_stops=1)


# ---------------------------------------------------------------------------
# Pipeline / CLI wiring (real coordinates: BOS, JFK, ORD, SFO, DEN, PHX)
# ---------------------------------------------------------------------------

def _tiny_world(tmp_path):
    demand = tmp_path / "d.csv"
    pairs = [("BOS", "SFO"), ("SFO", "BOS"), ("BOS", "PHX"), ("PHX", "BOS"),
             ("JFK", "SFO"), ("SFO", "JFK"), ("ORD", "SFO"), ("BOS", "JFK")]
    demand.write_text("origin,destination,passengers\n"
                      + "".join(f"{o},{d},100.0\n" for o, d in pairs))
    hdr = ("DEPARTURES_PERFORMED,SEATS,PASSENGERS,DISTANCE,AIR_TIME,UNIQUE_CARRIER,"
           "ORIGIN,DEST,AIRCRAFT_TYPE,AIRCRAFT_CONFIG,YEAR,MONTH\n")
    segs = set()
    for a in ("BOS", "JFK", "ORD", "SFO", "DEN", "PHX"):
        for b in ("BOS", "JFK", "ORD", "SFO", "DEN", "PHX"):
            if a != b:
                segs.add((a, b))
    t = tmp_path / "t.csv"
    t.write_text(hdr + "".join(
        f"10.0,1500.0,1200.0,1000.0,120.0,UA,{a},{b},614,1,2019,1\n" for a, b in sorted(segs)))
    return demand, t


def _run(tmp_path, **kw):
    import pipeline
    demand, t = _tiny_world(tmp_path)
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    rc = pipeline.run_pipeline(
        demand_path=str(demand), hubs=["ORD", "DEN"], t100_paths=[str(t)],
        out_dir=str(out), perf_fn=lambda c, nm: {"fuel_kg": 1000.0, "nox_kg": 10.0},
        p2p_rule="all", **kw)
    return rc, out


def test_pipeline_defaults_to_single_hub_and_records_it(tmp_path):
    rc, out = _run(tmp_path)
    assert rc == 0
    m = json.loads((out / "manifest.json").read_text())
    assert m["hub_routing"] == "single"
    assert m["single_hub_choice"] == "min_detour"
    assert m["parameters"]["hub_routing"] == "single"
    assert m["parameters"]["single_hub_choice"] == "min_detour"
    tot = json.loads((out / "pipeline_totals.json").read_text())
    assert tot["hub_routing"] == "single"
    model = (out / "MODEL.txt").read_text()
    assert "hub_routing" in model and "single" in model and "min_detour" in model


def test_pipeline_single_mode_never_chains_two_hubs(tmp_path):
    """BOS->SFO: BOS->ORD, SFO->DEN.  Single: one of ORD/DEN only."""
    rc, out = _run(tmp_path)
    assert rc == 0
    rows = [ln.split(",") for ln in (out / "segments.csv").read_text().splitlines()[1:]]
    hs = {(r[1], r[2]) for r in rows if r[0] == "hub_spoke"}
    # two-hub chain would need the ORD->DEN leg; no itinerary here may use it
    assert ("ORD", "DEN") not in hs and ("DEN", "ORD") not in hs


def test_pipeline_two_hub_mode_kept_and_recorded(tmp_path):
    rc, out = _run(tmp_path, hub_routing="two")
    assert rc == 0
    rows = [ln.split(",") for ln in (out / "segments.csv").read_text().splitlines()[1:]]
    hs = {(r[1], r[2]) for r in rows if r[0] == "hub_spoke"}
    assert ("ORD", "DEN") in hs or ("DEN", "ORD") in hs
    assert json.loads((out / "manifest.json").read_text())["hub_routing"] == "two"


def test_single_mode_has_fewer_passenger_legs_than_two_mode(tmp_path):
    """Metamorphic: dropping a chained hub-hub leg cannot add legs."""
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    _, o1 = _run(tmp_path / "a")
    _, o2 = _run(tmp_path / "b", hub_routing="two")
    s = json.loads((o1 / "pipeline_totals.json").read_text())["hub_spoke"]["passenger_legs"]
    t = json.loads((o2 / "pipeline_totals.json").read_text())["hub_spoke"]["passenger_legs"]
    assert s < t


@pytest.mark.parametrize("kw", [{"hub_routing": "three"}, {"single_hub_choice": "bigger"}])
def test_pipeline_rejects_bad_options(tmp_path, kw):
    rc, out = _run(tmp_path, **kw)
    assert rc == 2
    assert list(out.iterdir()) == []


def test_cli_options_reach_pipeline(tmp_path):
    demand, t = _tiny_world(tmp_path)
    out = tmp_path / "o"
    out.mkdir()
    # the real OpenAP perf function is slow; patch it for an in-process call
    import unittest.mock as mock
    import cli
    import perf_cache
    fake = lambda c, nm: {"fuel_kg": 1000.0, "nox_kg": 10.0}
    with mock.patch.object(perf_cache, "CachedPerf", lambda **kw: fake):
        rc = cli.main_pipeline([
            "--demand", str(demand), "--hubs", "ORD,DEN", "--t100", str(t),
            "--out", str(out), "--p2p-rule", "all",
            "--hub-routing", "two", "--single-hub-choice", "origin",
            "--species", "none"])
    assert rc == 0
    m = json.loads((out / "manifest.json").read_text())
    assert m["hub_routing"] == "two" and m["single_hub_choice"] == "origin"


# ---------------------------------------------------------------------------
# National 2019 hub list (data + loader)
# ---------------------------------------------------------------------------

_HUB_DIR = _REPO / "data" / "national-hubs-2019"


def _rows(name):
    import csv
    with open(_HUB_DIR / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_hub_list_every_hub_has_carrier_source_and_coordinates():
    import distance
    rows = _rows("hubs_2019.csv")
    src = {r["source_id"] for r in _rows("sources.csv")}
    codes = [r["iata"] for r in rows]
    assert len(codes) == len(set(codes)) >= 20
    for r in rows:
        assert r["carriers"].strip(), r
        assert r["iata"] in distance.AIRPORT_COORDS, r
        ids = r["source_ids"].split(";")
        assert ids and all(i in src for i in ids), r
        assert len(r["carriers"].split(";")) == len(ids)  # one source per carrier claim


def test_hub_list_known_2019_hubs_in_and_large_non_hubs_out():
    codes = {r["iata"] for r in _rows("hubs_2019.csv")}
    # spot-check from the carriers' own FY2019 filings (hand-read, not derived)
    assert {"ATL", "DFW", "ORD", "DEN", "CLT", "SLC", "MSP", "DTW", "PHL", "EWR", "SEA"} <= codes
    # large airports that no carrier called a hub in 2019 (ADR 0010)
    assert not {"LAS", "MCO", "FLL", "BWI", "SAN", "TPA", "AUS", "BNA", "MDW"} & codes


def test_loader_returns_hub_list_in_file_order():
    import national_hubs
    got = national_hubs.load_national_hubs()
    assert got == [r["iata"] for r in _rows("hubs_2019.csv")]
    assert national_hubs.NATIONAL_HUBS_ALIAS == "national2019"


def test_loader_rejects_duplicate_or_blank_codes(tmp_path):
    import national_hubs
    p = tmp_path / "h.csv"
    p.write_text("iata,airport,carriers,source_tier,source_ids\nATL,x,Delta,primary,a\nATL,x,Delta,primary,a\n")
    with pytest.raises(ValueError, match="duplicate"):
        national_hubs.load_national_hubs(p)
    p.write_text("iata,airport,carriers,source_tier,source_ids\n,x,Delta,primary,a\n")
    with pytest.raises(ValueError, match="blank"):
        national_hubs.load_national_hubs(p)


def test_cli_accepts_national2019_alias(tmp_path):
    import national_hubs
    assert national_hubs.expand_hubs_arg("national2019") == national_hubs.load_national_hubs()
    assert national_hubs.expand_hubs_arg("ord, den") == ["ORD", "DEN"]


def test_pipeline_refuses_two_hub_chain_in_single_mode_but_allows_it_in_two_mode(tmp_path, capsys):
    """Wiring (mistake E): a builder bug that chains two hubs must be refused in
    single mode (limit 1) while the same routes are legal in two mode (limit 2)."""
    import unittest.mock as mock
    import networks
    import pipeline

    original = networks.build_routes_hub_spoke

    def chain(demand, hubs, assign=None, **kw):
        out = []
        for r in original(demand, hubs=hubs, assign=assign, **kw):
            if (r.origin, r.destination) == ("BOS", "SFO"):
                r = networks.RouteFlow("BOS", "SFO", ("BOS", "ORD", "DEN", "SFO"), r.passengers)
            out.append(r)
        return out

    with mock.patch("pipeline.build_routes_hub_spoke", chain):
        (tmp_path / "s").mkdir()
        rc1, out1 = _run(tmp_path / "s")
        err = capsys.readouterr().err
        (tmp_path / "t").mkdir()
        rc2, _ = _run(tmp_path / "t", hub_routing="two")
    assert rc1 == 3 and "Max-hub-stops" in err and list(out1.iterdir()) == []
    assert rc2 == 0


def test_pipeline_single_hub_choice_changes_the_routed_legs(tmp_path):
    """One OD, BOS->SFO, hubs ORD and DEN (nearest: BOS->ORD, SFO->DEN).
    Haversine on the airport coordinates (hand-checked with an independent
    formula): BOS-ORD 751 + ORD-SFO 1600 = 2351 nm; BOS-DEN 1520 + DEN-SFO 838
    = 2359 nm.  min_detour -> ORD; 'origin' -> ORD; 'destination' -> DEN."""
    import math

    def hav(a, b):
        R = 3440.065
        p1, p2 = math.radians(a[0]), math.radians(b[0])
        dl = math.radians(b[1] - a[1])
        c = math.sin(p1) * math.sin(p2) + math.cos(p1) * math.cos(p2) * math.cos(dl)
        return R * math.acos(c)

    xy = {"BOS": (42.3643, -71.0052), "ORD": (41.9786, -87.9072),
          "DEN": (39.8561, -104.6737), "SFO": (37.6188, -122.3750)}
    assert 2340 < hav(xy["BOS"], xy["ORD"]) + hav(xy["ORD"], xy["SFO"]) < 2360
    assert 2350 < hav(xy["BOS"], xy["DEN"]) + hav(xy["DEN"], xy["SFO"]) < 2370
    assert (hav(xy["BOS"], xy["ORD"]) + hav(xy["ORD"], xy["SFO"])
            < hav(xy["BOS"], xy["DEN"]) + hav(xy["DEN"], xy["SFO"]))

    legs = {}
    for choice in ("min_detour", "origin", "destination"):
        d = tmp_path / choice
        d.mkdir()
        demand, t = _tiny_world(d)
        demand.write_text("origin,destination,passengers\nBOS,SFO,100.0\n")
        import pipeline
        out = d / "out"
        out.mkdir()
        rc = pipeline.run_pipeline(
            demand_path=str(demand), hubs=["ORD", "DEN"], t100_paths=[str(t)],
            out_dir=str(out), perf_fn=lambda c, nm: {"fuel_kg": 1000.0, "nox_kg": 10.0},
            p2p_rule="all", single_hub_choice=choice)
        assert rc == 0
        rows = [ln.split(",") for ln in (out / "segments.csv").read_text().splitlines()[1:]]
        legs[choice] = {(r[1], r[2]) for r in rows if r[0] == "hub_spoke"}
    assert legs["origin"] == {("BOS", "ORD"), ("ORD", "SFO")}
    assert legs["destination"] == {("BOS", "DEN"), ("DEN", "SFO")}
    assert legs["min_detour"] == legs["origin"]


def test_manifest_parameters_record_the_options_actually_used(tmp_path):
    rc, out = _run(tmp_path, hub_routing="two", single_hub_choice="destination")
    assert rc == 0
    m = json.loads((out / "manifest.json").read_text())
    assert m["parameters"]["hub_routing"] == "two"
    assert m["parameters"]["single_hub_choice"] == "destination"


def test_p2p_connecting_itineraries_follow_the_same_hub_options(tmp_path):
    """Under p2p_rule='observed' a pair with no nonstop connects via hubs; it must
    use the same routing options as the hub-and-spoke network (one hub, chosen
    by single_hub_choice).  BOS->SFO has no T-100 nonstop here."""
    import pipeline
    demand = tmp_path / "d.csv"
    demand.write_text("origin,destination,passengers\nBOS,SFO,100.0\n")
    t = tmp_path / "t.csv"
    t.write_text(
        "DEPARTURES_PERFORMED,SEATS,PASSENGERS,DISTANCE,AIR_TIME,UNIQUE_CARRIER,"
        "ORIGIN,DEST,AIRCRAFT_TYPE,AIRCRAFT_CONFIG,YEAR,MONTH\n"
        + "".join(f"10.0,1500.0,1200.0,1000.0,120.0,UA,{a},{b},614,1,2019,1\n"
                  for a, b in [("BOS", "ORD"), ("ORD", "SFO"), ("BOS", "DEN"), ("DEN", "SFO")]))
    legs = {}
    for choice in ("origin", "destination"):
        out = tmp_path / choice
        out.mkdir()
        rc = pipeline.run_pipeline(
            demand_path=str(demand), hubs=["ORD", "DEN"], t100_paths=[str(t)],
            out_dir=str(out), perf_fn=lambda c, nm: {"fuel_kg": 1000.0, "nox_kg": 10.0},
            p2p_rule="observed", single_hub_choice=choice)
        assert rc == 0
        assert json.loads((out / "manifest.json").read_text())["forced_connections"] == 1
        rows = [ln.split(",") for ln in (out / "segments.csv").read_text().splitlines()[1:]]
        legs[choice] = {(r[1], r[2]) for r in rows if r[0] == "p2p"}
    assert legs["origin"] == {("BOS", "ORD"), ("ORD", "SFO")}
    assert legs["destination"] == {("BOS", "DEN"), ("DEN", "SFO")}


# ---------------------------------------------------------------------------
# NW-33: itineraries that MUST connect (P2P pairs that fail the range/demand rule)
# ---------------------------------------------------------------------------
# The ADR 0010 shortcut 'O or D is a hub -> nonstop' is right for the
# hub-and-spoke network but wrong for a P2P pair that is connecting BECAUSE the
# nonstop is infeasible.  require_hub_stop=True forces an interior hub when one
# can exist.  Geometry as above (H1 at 0, H2 at 100, spokes A10 B30 C40 D70 E90;
# a third hub H3 is added at x=55 for the hub-hub case).

_X["H3"] = 55.0


def _forced(o, d, hubs=("H1", "H2"), **kw):
    assign = assign_hubs(list(_X), hubs, _d)
    out = build_routes_hub_spoke(
        [ODDemand(o, d, 5.0)], hubs=list(hubs), assign=assign, distance_fn=_d,
        require_hub_stop=True, **kw)
    return out[0].route


def test_forced_stop_hub_origin_connects_at_destination_hub():
    # H1 -> D(70): D's hub is H2, so H1 -> H2 -> D rather than a nonstop H1 -> D.
    assert _forced("H1", "D") == ("H1", "H2", "D")


def test_forced_stop_hub_destination_connects_at_origin_hub():
    assert _forced("D", "H1") == ("D", "H2", "H1")


def test_forced_stop_hub_to_own_spoke_cannot_connect_and_stays_nonstop():
    # H1 -> A(10): A's hub is H1 itself; no other hub is on the A-side.
    assert _forced("H1", "A") == ("H1", "A")


def test_forced_stop_hub_to_hub_uses_best_third_hub():
    # H1(0) -> H2(100) with H3 at 55: only candidate is H3.
    assert _forced("H1", "H2", hubs=("H1", "H2", "H3")) == ("H1", "H3", "H2")


def test_forced_stop_hub_to_hub_with_no_third_hub_stays_nonstop():
    assert _forced("H1", "H2") == ("H1", "H2")


def test_forced_stop_does_not_change_spoke_to_spoke_routes():
    assert _forced("A", "D") == _route("A", "D") == ("A", "H1", "D")
    assert _forced("A", "B") == ("A", "H1", "B")


def test_forced_stop_default_is_off():
    assert _route("H1", "D") == ("H1", "D")
