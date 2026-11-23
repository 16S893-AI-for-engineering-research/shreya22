"""
NW-36 tests: national scaling of the pipeline (performance + accounting).

Scientific contract (written before implementation)
---------------------------------------------------
1. hubs.make_hub_resolver(hubs, assign) returns a callable that gives EXACTLY
   the same answer as hubs.hub_of(node, hubs, assign) for every node, but
   normalises hubs/assign once (O(1) per node instead of O(len(assign))).
   Mistake caught: a speed-up that changes assignment semantics (case
   handling, hub identity, fallback to first hub, bad-assignment ValueError).
2. build_routes_hub_spoke scales linearly in |demand| even with a national-size
   assign map.  Mistake caught: re-introducing per-call O(|assign|) work.
3. scaling.split_by_coordinates partitions demand into kept + excluded with
   exact passenger conservation, and reports (never silently drops) the
   airports/ODs/passengers excluded.
4. scaling.drop_degenerate_segments removes only mix segments that
   network_perf would reject (load_factor NaN/<=0, seats_per_departure<=0),
   and reports them.
5. scaling.fleet_coverage counts demand airports with no T-100 passenger
   segment and the ODs/passengers touching them.
6. run_pipeline writes coverage.json whose numbers reconcile with the demand
   file: input = kept + excluded; and a degenerate T-100 segment no longer
   aborts the run.
7. openap_perf builds each aircraft's models once, with identical numbers.
"""
from __future__ import annotations

import csv
import json
import math
import pathlib
import random
import sys
import time

import pytest

_THIS_DIR = pathlib.Path(__file__).resolve().parent
_SRC_DIR = _THIS_DIR.parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from networks import ODDemand, build_routes_hub_spoke  # noqa: E402
import hubs as hubs_mod  # noqa: E402


# ---------------------------------------------------------------------------
# 1. hub resolver equivalence
# ---------------------------------------------------------------------------

def test_resolver_matches_hub_of_property() -> None:
    """
    Kind: property / differential against hub_of (the old, slow reference).
    Tolerance: exact string equality.
    Cannot catch: a bug present in both (hub_of itself has its own tests).
    """
    rng = random.Random(36)
    codes = [f"{a}{b}{c}" for a in "ABC" for b in "XYZ" for c in "PQR"]
    for _ in range(200):
        hubs = rng.sample(codes, rng.randint(1, 4))
        hub_cased = [h if rng.random() < .5 else h.lower() for h in hubs]
        assign = None
        if rng.random() < 0.7:
            assign = {}
            for n in rng.sample(codes, rng.randint(0, 15)):
                k = n if rng.random() < .5 else n.lower()
                assign[k] = rng.choice(hubs)
        resolver = hubs_mod.make_hub_resolver(hub_cased, assign)
        for node in codes + [c.lower() for c in codes[:5]]:
            assert resolver(node) == hubs_mod.hub_of(node, hub_cased, assign)


def test_resolver_bad_assignment_raises_like_hub_of() -> None:
    """Kind: negative. An assign value that is not a hub must raise ValueError at lookup."""
    r = hubs_mod.make_hub_resolver(["ORD", "DEN"], {"BOS": "LAX"})
    with pytest.raises(ValueError, match="not in hubs"):
        r("BOS")
    assert r("SFO") == "ORD"  # unassigned -> first hub (Rule 3)
    assert r("den") == "DEN"  # hub identity


def test_resolver_empty_hubs_raises() -> None:
    """Kind: negative."""
    with pytest.raises(ValueError):
        hubs_mod.make_hub_resolver([], None)


def test_hub_spoke_routing_scales_linearly_with_national_assign_map() -> None:
    """
    Kind: performance regression (generous bound, not a benchmark).
    Reason: with |assign| = 6000 airports and 30000 ODs the old per-call
    dict rebuild did ~3.6e8 string upper() calls (>> 20 s); linear routing is
    ~0.2 s.  Bound 5 s catches a regression to quadratic work without being
    flaky on a slow CI machine.
    Cannot catch: constant-factor slowdowns below 5 s.
    """
    rng = random.Random(1)
    airports = [f"A{i:04d}" for i in range(6000)]
    hubs = ["A0000", "A0001", "A0002"]
    assign = {a: rng.choice(hubs) for a in airports}
    demand = [ODDemand(rng.choice(airports), rng.choice(airports), 1.0) for _ in range(30000)]
    demand = [d for d in demand if d.origin != d.destination]
    t = time.perf_counter()
    # NW-54: single-hub 'min_detour' needs distances; synthetic airports have no
    # coordinates, so supply a cheap deterministic one (the cost under test is
    # the routing loop, not haversine).
    routes = build_routes_hub_spoke(demand, hubs=hubs, assign=assign,
                                    distance_fn=lambda a, b: float(hash((a, b)) % 1000))
    elapsed = time.perf_counter() - t
    assert len(routes) == len(demand)
    assert elapsed < 5.0, f"hub-spoke routing took {elapsed:.1f}s for 30000 ODs"


def test_hub_spoke_routes_unchanged_after_speedup_golden() -> None:
    """
    Kind: golden. Hand-derived routes (hubs ORD,DEN; assign BOS->ORD, SFO->DEN).
    BOS->SFO : BOS,ORD,DEN,SFO ; BOS->ORD : BOS,ORD ; ORD->DEN : ORD,DEN ;
    SFO->BOS : SFO,DEN,ORD,BOS ; BOS->DTW (DTW unassigned -> first hub ORD) : BOS,ORD,DTW
    """
    d = [ODDemand("BOS", "SFO", 1), ODDemand("BOS", "ORD", 2), ODDemand("ORD", "DEN", 3),
         ODDemand("SFO", "BOS", 4), ODDemand("BOS", "DTW", 5)]
    r = build_routes_hub_spoke(d, hubs=["ORD", "DEN"], assign={"BOS": "ORD", "SFO": "DEN"},
                               hub_routing="two")  # NW-54: golden of the legacy two-hub rule
    assert [x.route for x in r] == [
        ("BOS", "ORD", "DEN", "SFO"), ("BOS", "ORD"), ("ORD", "DEN"),
        ("SFO", "DEN", "ORD", "BOS"), ("BOS", "ORD", "DTW")]


# ---------------------------------------------------------------------------
# 2. scaling module: coordinates / degenerate mix / fleet coverage
# ---------------------------------------------------------------------------

def test_split_by_coordinates_partitions_and_conserves() -> None:
    """
    Kind: property (conservation) + example.
    Hand values: coords known for A,B,C; X,Y unknown.
      A>B 10 (kept), A>X 5 (excl), X>Y 7 (excl), C>A 3 (kept), Y>B 1 (excl)
      kept=13, excluded=13, input=26; unknown airports {X,Y}; excluded ODs 3.
    Cannot catch: a miscount that is compensated elsewhere (identity checked).
    """
    from scaling import split_by_coordinates
    demand = [ODDemand("A", "B", 10.0), ODDemand("A", "X", 5.0), ODDemand("X", "Y", 7.0),
              ODDemand("C", "A", 3.0), ODDemand("Y", "B", 1.0)]
    coords = {"A": (0, 0), "B": (0, 1), "C": (0, 2)}
    kept, ex = split_by_coordinates(demand, coords)
    assert [(r.origin, r.destination) for r in kept] == [("A", "B"), ("C", "A")]
    assert ex["airports_without_coordinates"] == ["X", "Y"]
    assert ex["excluded_od_pairs"] == 3
    assert ex["excluded_passengers"] == 13.0
    assert ex["kept_od_pairs"] == 2 and ex["kept_passengers"] == 13.0
    assert ex["input_od_pairs"] == 5 and ex["input_passengers"] == 26.0
    # per-airport accounting: passengers touching each unknown airport
    assert ex["by_airport"] == {"X": {"od_pairs": 2, "passengers": 12.0},
                                "Y": {"od_pairs": 2, "passengers": 8.0}}


def test_split_by_coordinates_all_known_excludes_nothing() -> None:
    """Kind: limiting case. Nothing unknown -> identical list, zero exclusions."""
    from scaling import split_by_coordinates
    demand = [ODDemand("A", "B", 1.5)]
    kept, ex = split_by_coordinates(demand, {"A": (0, 0), "B": (1, 1)})
    assert kept == demand and ex["excluded_passengers"] == 0.0
    assert ex["airports_without_coordinates"] == []


def test_split_by_coordinates_property_random() -> None:
    """Kind: property. input == kept + excluded for random demand and random coord sets."""
    from scaling import split_by_coordinates
    rng = random.Random(7)
    for _ in range(100):
        airports = [f"P{i}" for i in range(12)]
        coords = {a: (0.0, float(i)) for i, a in enumerate(airports) if rng.random() < 0.7}
        demand = [ODDemand(rng.choice(airports), rng.choice(airports), float(rng.randint(1, 50)))
                  for _ in range(40)]
        kept, ex = split_by_coordinates(demand, coords)
        assert ex["kept_passengers"] + ex["excluded_passengers"] == ex["input_passengers"]
        assert ex["kept_od_pairs"] + ex["excluded_od_pairs"] == len(demand)
        assert all(r.origin in coords and r.destination in coords for r in kept)
        assert set(ex["airports_without_coordinates"]).isdisjoint(coords)


def _mix_entry(lf, spd, deps=10.0):
    return {"shares": {"614": 1.0}, "seats_per_departure": spd, "load_factor": lf,
            "_total_departures": deps}


def test_drop_degenerate_segments_removes_exactly_what_network_perf_rejects() -> None:
    """
    Kind: differential against network_perf's own validation (the contract).
    A segment is degenerate iff network_perf raises ValueError on it: lf NaN,
    lf <= 0, spd <= 0.  Good segment and tiny-but-positive lf survive.
    """
    from scaling import drop_degenerate_segments
    from network_perf import network_perf
    from networks import RouteFlow
    mix = {("A", "B"): _mix_entry(0.8, 100.0), ("A", "C"): _mix_entry(0.0, 100.0),
           ("A", "D"): _mix_entry(float("nan"), 100.0), ("A", "E"): _mix_entry(0.5, 0.0),
           ("A", "F"): _mix_entry(1e-9, 100.0, deps=3.0)}
    clean, rep = drop_degenerate_segments(mix)
    assert set(clean) == {("A", "B"), ("A", "F")}
    assert rep["degenerate_segment_count"] == 3
    assert rep["degenerate_departures"] == 30.0
    assert sorted(map(tuple, rep["degenerate_segments"])) == [("A", "C"), ("A", "D"), ("A", "E")]
    perf = lambda c, d: {"fuel_kg": 1.0, "nox_kg": 1.0}
    dist = lambda a, b: 100.0
    for seg in mix:
        raised = False
        try:
            network_perf([RouteFlow(seg[0], seg[1], seg, 1.0)], {seg: mix[seg]}, perf, dist)
        except ValueError:
            raised = True
        assert raised == (seg not in clean), seg


def test_drop_degenerate_segments_does_not_mutate_input() -> None:
    """Kind: negative/purity."""
    from scaling import drop_degenerate_segments
    mix = {("A", "C"): _mix_entry(0.0, 100.0)}
    before = dict(mix)
    drop_degenerate_segments(mix)
    assert mix == before


def test_fleet_coverage_counts_airports_without_t100_segments() -> None:
    """
    Kind: example with hand values.
    mix has segments A>B, B>A only.  Demand: A>B 10, A>Z 4, Z>Q 6, B>A 2.
    Airports with no fleet data: Z, Q.  ODs touching: A>Z, Z>Q = 2, pax 10.
    """
    from scaling import fleet_coverage
    demand = [ODDemand("A", "B", 10.0), ODDemand("A", "Z", 4.0), ODDemand("Z", "Q", 6.0),
              ODDemand("B", "A", 2.0)]
    mix = {("A", "B"): _mix_entry(.8, 100.0), ("B", "A"): _mix_entry(.8, 100.0)}
    rep = fleet_coverage(demand, mix)
    assert rep["airports_without_fleet_data"] == ["Q", "Z"]
    assert rep["od_pairs_touching_no_fleet_airports"] == 2
    assert rep["passengers_touching_no_fleet_airports"] == 10.0
    assert rep["airports_with_fleet_data"] == 2


def test_leg_coverage_reports_passenger_leg_share_on_missing_segments() -> None:
    """
    Kind: example, hand values.  Routes: A>B (1 leg, pax 10, present),
    A>H>C (legs A>H,H>C, pax 6; H>C absent), so legs pax: 10 + 6 + 6 = 22,
    missing = 6 -> share 6/22.
    """
    from scaling import leg_coverage
    from networks import RouteFlow
    routes = [RouteFlow("A", "B", ("A", "B"), 10.0), RouteFlow("A", "C", ("A", "H", "C"), 6.0)]
    mix = {("A", "B"): _mix_entry(.8, 100.0), ("A", "H"): _mix_entry(.8, 100.0)}
    rep = leg_coverage(routes, mix)
    assert rep["passenger_legs_total"] == 22.0
    assert rep["passenger_legs_on_missing_segments"] == 6.0
    assert rep["missing_leg_share"] == pytest.approx(6.0 / 22.0, rel=1e-12)
    assert rep["segments_missing"] == 1 and rep["segments_total"] == 3


# ---------------------------------------------------------------------------
# 3. run_pipeline integration
# ---------------------------------------------------------------------------

_T100_HEADER = ("DEPARTURES_PERFORMED,SEATS,PASSENGERS,DISTANCE,AIR_TIME,"
                "UNIQUE_CARRIER,ORIGIN,DEST,AIRCRAFT_TYPE,AIRCRAFT_CONFIG,YEAR,MONTH\n")


def _fake_perf(code, dist):
    return {"fuel_kg": 1000.0, "nox_kg": 10.0}


def _write(tmp_path, demand_rows, t100_rows):
    d = tmp_path / "demand.csv"
    d.write_text("origin,destination,passengers\n" + "".join(f"{o},{x},{p}\n" for o, x, p in demand_rows))
    t = tmp_path / "t100.csv"
    t.write_text(_T100_HEADER + "".join(t100_rows))
    out = tmp_path / "out"
    out.mkdir()
    return d, t, out


def _t(o, d, deps=10, seats=1500, pax=1200):
    return f"{deps}.0,{seats}.0,{pax}.0,867.0,120.0,UA,{o},{d},614,1,2019,1\n"


def test_pipeline_reports_excluded_airports_and_reconciles(tmp_path) -> None:
    """
    Kind: integration + reconciliation property.
    Demand includes ZZZ (no coordinates in project/data/airports.csv).
    Expected (hand): input 100+80+60+25+15 = 280, excluded 40 (2 ODs), kept 240.
    The excluded airport must be NAMED in coverage.json and the manifest, and
    totals' passengers (P2P) must equal the kept total, not the input.
    """
    import pipeline
    d, t, out = _write(
        tmp_path,
        [("BOS", "ORD", 100.0), ("ORD", "SFO", 80.0), ("BOS", "SFO", 60.0),
         ("BOS", "ZZZ", 25.0), ("ZZZ", "ORD", 15.0)],
        [_t("BOS", "ORD"), _t("ORD", "BOS"), _t("ORD", "SFO"), _t("SFO", "ORD"),
         _t("BOS", "SFO"), _t("SFO", "BOS")])
    rc = pipeline.run_pipeline(str(d), ["ORD"], [str(t)], str(out), _fake_perf, p2p_rule="all")
    assert rc == 0
    cov = json.loads((out / "coverage.json").read_text())
    ex = cov["coordinates"]
    assert ex["airports_without_coordinates"] == ["ZZZ"]
    assert ex["input_passengers"] == 280.0 and ex["excluded_passengers"] == 40.0
    assert ex["kept_passengers"] == 240.0 and ex["excluded_od_pairs"] == 2
    totals = json.loads((out / "pipeline_totals.json").read_text())
    assert totals["p2p"]["passengers"] == 240.0
    man = json.loads((out / "manifest.json").read_text())
    assert man["coverage"]["coordinates"]["airports_without_coordinates"] == ["ZZZ"]
    assert "coverage.json" in man["outputs"]
    import hashlib
    assert man["outputs"]["coverage.json"]["sha256"] == hashlib.sha256((out / "coverage.json").read_bytes()).hexdigest()


def test_pipeline_survives_degenerate_t100_segment_and_reports_it(tmp_path) -> None:
    """
    Kind: regression (national run aborted with 'load_factor = 0.0 <= 0').
    BOS>SFO exists in T-100 only with 0 passengers (ferry flights) => lf 0.
    Rule 'observed': that nonstop is not a usable observed service, so the OD
    is connected via ORD; the degenerate segment is reported by name.
    """
    import pipeline
    d, t, out = _write(
        tmp_path, [("BOS", "SFO", 60.0), ("BOS", "ORD", 100.0)],
        [_t("BOS", "ORD"), _t("ORD", "BOS"), _t("ORD", "SFO"), _t("SFO", "ORD"),
         _t("BOS", "SFO", pax=0)])
    rc = pipeline.run_pipeline(str(d), ["ORD"], [str(t)], str(out), _fake_perf, p2p_rule="observed")
    assert rc == 0
    cov = json.loads((out / "coverage.json").read_text())
    assert cov["degenerate_t100_segments"]["degenerate_segment_count"] == 1
    assert cov["degenerate_t100_segments"]["degenerate_segments"] == [["BOS", "SFO"]]
    man = json.loads((out / "manifest.json").read_text())
    assert man["forced_connections"] == 1   # BOS>SFO forced via the hub
    # conservation still holds on the kept demand
    totals = json.loads((out / "pipeline_totals.json").read_text())
    assert totals["p2p"]["passengers"] == 160.0  # OD passengers (not legs) are conserved


def test_pipeline_coverage_json_reports_fleet_and_leg_coverage(tmp_path) -> None:
    """
    Kind: integration. Airport LAX has coordinates but no T-100 rows here, so it
    is 'without fleet data' and the hub-spoke leg LAX>ORD is a missing segment.
    """
    import pipeline
    d, t, out = _write(
        tmp_path, [("LAX", "BOS", 50.0), ("BOS", "ORD", 100.0)],
        [_t("BOS", "ORD"), _t("ORD", "BOS")])
    rc = pipeline.run_pipeline(str(d), ["ORD"], [str(t)], str(out), _fake_perf, p2p_rule="all")
    assert rc == 0
    cov = json.loads((out / "coverage.json").read_text())
    assert cov["fleet"]["airports_without_fleet_data"] == ["LAX"]
    assert cov["fleet"]["passengers_touching_no_fleet_airports"] == 50.0
    # p2p: LAX>BOS missing (1 leg, 50) of 150 leg-pax; hub-spoke: LAX>ORD, ORD>BOS missing-or-not
    p = cov["legs"]["p2p"]
    assert p["passenger_legs_total"] == 150.0
    assert p["passenger_legs_on_missing_segments"] == 50.0
    h = cov["legs"]["hub_spoke"]
    assert h["passenger_legs_total"] == 50.0 * 2 + 100.0
    assert h["passenger_legs_on_missing_segments"] == 50.0  # LAX>ORD only (ORD>BOS exists)


def test_pipeline_coverage_is_deterministic(tmp_path) -> None:
    """Kind: determinism. coverage.json byte-identical across two runs."""
    import pipeline
    rows = [("BOS", "ORD", 100.0), ("BOS", "ZZZ", 3.0)]
    t100 = [_t("BOS", "ORD"), _t("ORD", "BOS")]
    blobs = []
    for i in range(2):
        sub = tmp_path / f"r{i}"
        sub.mkdir()
        d, t, out = _write(sub, rows, t100)
        assert pipeline.run_pipeline(str(d), ["ORD"], [str(t)], str(out), _fake_perf) == 0
        blobs.append((out / "coverage.json").read_bytes())
    assert blobs[0] == blobs[1]


def test_pipeline_refuses_when_hub_has_no_coordinates(tmp_path) -> None:
    """Kind: negative. A hub with no coordinates cannot be assigned: refuse (rc 2), write nothing."""
    import pipeline
    d, t, out = _write(tmp_path, [("BOS", "ORD", 10.0)], [_t("BOS", "ORD"), _t("ORD", "BOS")])
    rc = pipeline.run_pipeline(str(d), ["ZZZ"], [str(t)], str(out), _fake_perf)
    assert rc == 2
    assert list(out.iterdir()) == []


# ---------------------------------------------------------------------------
# 4. openap_perf: model construction is cached, numbers identical
# ---------------------------------------------------------------------------

# Golden values recorded from the pre-change implementation (NW-36 baseline run).
_GOLD = {
    ("a320", 500): (3530.167787614599, 55.648410781865664),
    ("a320", 800): (5258.650821866137, 77.86448605458622),
    ("b738", 1500): (9038.19165046263, 123.26285017186028),
    ("b773", 2500): (59655.508531735395, 1420.1832884802623),
    ("crj9", 200): (1342.0862407483773, 14.497667410784915),
}


@pytest.mark.parametrize("key", sorted(_GOLD))
def test_openap_perf_numbers_unchanged_by_caching(key) -> None:
    """
    Kind: golden/regression (values from the unmodified implementation, run twice
    to also exercise the cached path).  Tolerance: rel 1e-12 (same arithmetic).
    Cannot catch: a defect already present before the change.
    """
    from openap_perf import flight_fuel_nox
    fuel, nox = _GOLD[key]
    for _ in range(2):
        r = flight_fuel_nox(*key)
        assert r["fuel_kg"] == pytest.approx(fuel, rel=1e-12)
        assert r["nox_kg"] == pytest.approx(nox, rel=1e-12)


def test_openap_perf_builds_models_once_per_aircraft() -> None:
    """
    Kind: performance regression (behavioural, no wall-clock).
    After a warm-up call, further distances for the same aircraft must not
    construct FuelFlow / Emission / FlightGenerator again.
    Cannot catch: slow code that avoids those three constructors.
    """
    from unittest import mock
    import openap_perf as op
    op.flight_fuel_nox("a320", 400)
    with mock.patch.object(op, "FuelFlow", side_effect=AssertionError("FuelFlow rebuilt")), \
         mock.patch.object(op, "Emission", side_effect=AssertionError("Emission rebuilt")), \
         mock.patch.object(op, "FlightGenerator", side_effect=AssertionError("FlightGenerator rebuilt")):
        for d in (450, 900, 1300):
            op.flight_fuel_nox("a320", d)


def test_openap_perf_cached_results_independent_of_call_order() -> None:
    """
    Kind: metamorphic. A cached generator must not carry state between calls:
    f(d1) computed after f(d2) equals f(d1) computed first (fresh process state
    emulated by clearing the cache).
    """
    import openap_perf as op
    op.clear_model_cache()
    a1 = op.flight_fuel_nox("b738", 700)
    b1 = op.flight_fuel_nox("b738", 1900)
    op.clear_model_cache()
    b2 = op.flight_fuel_nox("b738", 1900)
    a2 = op.flight_fuel_nox("b738", 700)
    assert (a1["fuel_kg"], a1["nox_kg"]) == (a2["fuel_kg"], a2["nox_kg"])
    assert (b1["fuel_kg"], b1["nox_kg"]) == (b2["fuel_kg"], b2["nox_kg"])


# ---------------------------------------------------------------------------
# 5. perf_cache: parallel prefetch + persistent cache (numbers identical)
# ---------------------------------------------------------------------------

def _counting_eval():
    calls = []

    def ev(ac, dist):
        calls.append((ac, dist))
        return {"fuel_kg": ac.__hash__() % 1 + dist * 2.0, "nox_kg": dist * 0.5}
    return ev, calls


def test_cachedperf_rounds_distance_to_10nm_and_maps_codes() -> None:
    """
    Kind: example, hand values. 614 -> 'b738'; distances 503.9 and 504.9 both
    round (nearest 10 nm) to 500 and share ONE evaluation; 505.1 -> 510.
    Unmapped BTS code (value None in BTS_TO_OPENAP) returns None w/o evaluating.
    """
    from perf_cache import CachedPerf
    ev, calls = _counting_eval()
    cp = CachedPerf(evaluate=ev, code_map={"614": "b738", "479": None})
    a = cp("614", 503.9); b = cp("614", 504.9); c = cp("614", 505.1)
    assert a == b == {"fuel_kg": 1000.0, "nox_kg": 250.0}
    assert c == {"fuel_kg": 1020.0, "nox_kg": 255.0}
    assert calls == [("b738", 500.0), ("b738", 510.0)]
    assert cp("479", 500.0) is None
    assert cp("999", 500.0) is None  # absent from the map is also unmapped (as in cli)
    assert len(calls) == 2


def test_cachedperf_matches_original_cli_wrapper_semantics() -> None:
    """
    Kind: differential vs the pre-change inline wrapper in cli.main_pipeline
    (re-implemented here from its source: dict.get -> None; round(d/10)*10;
    cache keyed (openap, rounded)).
    """
    from perf_cache import CachedPerf
    codes = {"614": "b738", "612": "a320", "479": None}
    ev, _ = _counting_eval()

    def old(bts, d, cache={}):
        o = codes.get(bts)
        if o is None:
            return None
        r = round(d / 10.0) * 10.0
        if (o, r) not in cache:
            x = ev(o, r)
            cache[(o, r)] = {"fuel_kg": x["fuel_kg"], "nox_kg": x["nox_kg"]}
        return cache[(o, r)]
    cp = CachedPerf(evaluate=ev, code_map=codes)
    rng = random.Random(3)
    for _ in range(300):
        b = rng.choice(["614", "612", "479", "000"]); d = rng.uniform(1, 3000)
        assert cp(b, d) == old(b, d)


def test_prefetch_serial_and_parallel_give_identical_results_real_openap() -> None:
    """
    Kind: metamorphic (workers=1 vs workers=2) with real OpenAP.
    Reason: parallelism must not change any number; tolerance exact equality
    (same code, same inputs, pure function).
    """
    from perf_cache import CachedPerf
    pairs = [("614", 480.0), ("614", 1210.0), ("612", 300.0), ("612", 2020.0)]
    a = CachedPerf()
    a.prefetch(pairs, workers=1)
    b = CachedPerf()
    b.prefetch(pairs, workers=2)
    for code, d in pairs:
        assert a(code, d) == b(code, d)
    assert a.stats()["evaluated"] == b.stats()["evaluated"] == 4


def test_prefetch_populates_cache_so_calls_do_not_evaluate() -> None:
    """Kind: behavioural. After prefetch, __call__ must not call evaluate again."""
    from perf_cache import CachedPerf
    ev, calls = _counting_eval()
    cp = CachedPerf(evaluate=ev, code_map={"614": "b738"})
    cp.prefetch([("614", 500.0), ("614", 503.0), ("614", 800.0)], workers=1)
    n = len(calls)
    assert n == 2     # 500 and 503 share a key
    cp("614", 502.0); cp("614", 800.0)
    assert len(calls) == n


def test_prefetch_failure_is_not_swallowed(tmp_path) -> None:
    """
    Kind: negative. If an evaluation raises, prefetch must not cache a value;
    the later direct call must raise the same error (never a silent zero).
    """
    from perf_cache import CachedPerf

    def ev(ac, d):
        raise ValueError("boom")
    cp = CachedPerf(evaluate=ev, code_map={"614": "b738"})
    cp.prefetch([("614", 500.0)], workers=1)
    with pytest.raises(ValueError, match="boom"):
        cp("614", 500.0)


def test_persistent_cache_roundtrip_exact_and_avoids_reevaluation(tmp_path) -> None:
    """
    Kind: serialization round trip. Floats must survive JSON exactly
    (repr round trip), and a second process-equivalent instance must serve all
    values from disk with zero evaluations.
    """
    from perf_cache import CachedPerf
    path = tmp_path / "cache.json"
    third = 1.0 / 3.0
    calls = []

    def ev(ac, d):
        calls.append((ac, d))
        return {"fuel_kg": d * third, "nox_kg": d * third / 7.0}
    cp = CachedPerf(evaluate=ev, code_map={"614": "b738"}, path=path, fingerprint="v1")
    x = cp("614", 777.0)
    cp.save()
    calls.clear()
    cp2 = CachedPerf(evaluate=ev, code_map={"614": "b738"}, path=path, fingerprint="v1")
    assert cp2("614", 777.0) == x
    assert calls == []


def test_persistent_cache_ignored_when_fingerprint_differs(tmp_path) -> None:
    """
    Kind: negative. A cache written under a different fingerprint (e.g. another
    openap version / mass fraction) must NOT be reused: stale physics is worse
    than a slow run.
    """
    from perf_cache import CachedPerf
    path = tmp_path / "cache.json"
    ev, calls = _counting_eval()
    cp = CachedPerf(evaluate=ev, code_map={"614": "b738"}, path=path, fingerprint="v1")
    cp("614", 500.0); cp.save()
    calls.clear()
    cp2 = CachedPerf(evaluate=ev, code_map={"614": "b738"}, path=path, fingerprint="v2")
    cp2("614", 500.0)
    assert calls == [("b738", 500.0)]


def test_persistent_cache_corrupt_file_is_ignored_not_trusted(tmp_path) -> None:
    """Kind: negative. A truncated cache file must be ignored (recompute), not crash or be half-used."""
    from perf_cache import CachedPerf
    path = tmp_path / "cache.json"
    path.write_text('{"fingerprint": "v1", "entries": {"b738|500.0": [1.0, ')
    ev, calls = _counting_eval()
    cp = CachedPerf(evaluate=ev, code_map={"614": "b738"}, path=path, fingerprint="v1")
    assert cp("614", 500.0) == {"fuel_kg": 1000.0, "nox_kg": 250.0}
    assert len(calls) == 1


def test_needed_perf_pairs_equals_pairs_network_perf_requests() -> None:
    """
    Kind: differential. needed_perf_pairs(routes, mix, dist) must be exactly the
    set of (bts_code, distance) pairs that network_perf will ask perf() for
    (recorded by a spy), so prefetch neither misses nor over-computes.
    """
    from scaling import needed_perf_pairs
    from network_perf import network_perf
    from networks import RouteFlow
    mix = {("A", "B"): {"shares": {"614": 0.6, "612": 0.4}, "seats_per_departure": 100.0,
                        "load_factor": .8, "_total_departures": 5.0},
           ("B", "C"): {"shares": {"614": 1.0}, "seats_per_departure": 100.0,
                        "load_factor": .8, "_total_departures": 5.0}}
    routes = [RouteFlow("A", "C", ("A", "B", "C"), 5.0), RouteFlow("A", "D", ("A", "D"), 1.0),
              RouteFlow("A", "B", ("A", "B"), 2.0)]
    dist = lambda a, b: {"AB": 111.0, "BC": 222.0}.get(a + b, 9.0)
    seen = set()

    def spy(code, d):
        seen.add((code, d))
        return {"fuel_kg": 1.0, "nox_kg": 1.0}
    network_perf(routes, mix, spy, dist, allow_missing=True)
    assert set(needed_perf_pairs(routes, mix, dist)) == seen == {
        ("614", 111.0), ("612", 111.0), ("614", 222.0)}


def test_pipeline_calls_prefetch_hook_when_perf_fn_has_one(tmp_path) -> None:
    """
    Kind: integration. run_pipeline hands the perf function every pair it will
    need (both structures) before network_perf, if the perf function has a
    ``prefetch`` attribute; results are unchanged vs a plain function.
    """
    import pipeline
    d, t, out = _write(tmp_path, [("BOS", "SFO", 60.0), ("BOS", "ORD", 100.0)],
                       [_t("BOS", "ORD"), _t("ORD", "BOS"), _t("ORD", "SFO"), _t("SFO", "ORD")])
    got = []

    def plain(c, dist):
        return _fake_perf(c, dist)

    def hooked(c, dist):
        return _fake_perf(c, dist)
    hooked.prefetch = lambda pairs: got.append(sorted(pairs))
    assert pipeline.run_pipeline(str(d), ["ORD"], [str(t)], str(out), hooked, p2p_rule="observed") == 0
    out2 = tmp_path / "out2"; out2.mkdir()
    assert pipeline.run_pipeline(str(d), ["ORD"], [str(t)], str(out2), plain, p2p_rule="observed") == 0
    assert len(got) == 1 and len(got[0]) >= 2
    assert (out / "segments.csv").read_bytes() == (out2 / "segments.csv").read_bytes()
    assert (out / "pipeline_totals.json").read_bytes() == (out2 / "pipeline_totals.json").read_bytes()


# ---------------------------------------------------------------------------
# 6. National run budget (real cached data; skipped when the cache is absent)
# ---------------------------------------------------------------------------

_ROOT = _THIS_DIR.parent.parent
_CACHE = _ROOT / "data" / "bts-cache"
_NATIONAL_DEMAND = _CACHE / "demand_national_2019Q1.csv"
_T100S = [_CACHE / f"t100_2019_0{i}.csv" for i in (1, 2, 3)]
_NATIONAL_PLACEHOLDER_HUBS = "ATL,ORD,DFW,DEN,CLT,LAX,PHX,IAH,SEA,EWR"

#: Stated budget for the national Q1-2019 pipeline stage EXCLUDING OpenAP
#: (fake perf), on the 10-core / 16 GB development laptop: <= 120 s wall and
#: <= 1 GiB peak RSS.  Measured at the time of writing: ~3.5 s / ~0.3 GiB.
_BUDGET_SECONDS = 120.0
_BUDGET_RSS_BYTES = 1 << 30


@pytest.mark.skipif(not (_NATIONAL_DEMAND.exists() and all(p.exists() for p in _T100S)),
                    reason="national demand CSV / T-100 not in data/bts-cache "
                           "(generate: python -m db1b --region ALL ...)")
def test_national_pipeline_within_budget_and_invariants(tmp_path) -> None:
    """
    Kind: integration / performance budget / invariant suite on real data.
    Runs the full pipeline (fake perf, so OpenAP time is excluded and the test
    is deterministic) in a subprocess and checks (a) rc 0, (b) wall time and
    peak RSS under the stated budget, (c) scripts/check_national_run.py passes
    (endpoints, nonnegativity, simple paths, hub intermediates, per-OD
    conservation 1e-9, coverage reconciliation).
    Cannot catch: OpenAP evaluation time (measured separately in the task notes)
    or a budget regression smaller than the (generous) bound.
    """
    import resource
    import subprocess

    out = tmp_path / "nat"
    out.mkdir()
    driver = (
        "import sys; sys.path.insert(0, %r)\n"
        "import pipeline\n"
        "def perf(c, d):\n"
        "    return None if c == '000' else {'fuel_kg': d * 10.0, 'nox_kg': d * 0.1}\n"
        "sys.exit(pipeline.run_pipeline(%r, %r.split(','), %r, %r, perf))\n"
    ) % (str(_SRC_DIR), str(_NATIONAL_DEMAND), _NATIONAL_PLACEHOLDER_HUBS,
         [str(p) for p in _T100S], str(out))
    before = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    t0 = time.perf_counter()
    r = subprocess.run([sys.executable, "-c", driver], capture_output=True, text=True)
    wall = time.perf_counter() - t0
    assert r.returncode == 0, r.stderr[-2000:]
    peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    peak_bytes = peak if sys.platform == "darwin" else peak * 1024
    assert wall < _BUDGET_SECONDS, f"national run took {wall:.0f}s > {_BUDGET_SECONDS}s"
    assert peak_bytes < _BUDGET_RSS_BYTES, f"peak RSS {peak_bytes/2**20:.0f} MiB > 1 GiB"

    chk = subprocess.run(
        [sys.executable, str(_THIS_DIR.parent / "scripts" / "check_national_run.py"),
         "--demand", str(_NATIONAL_DEMAND), "--hubs", _NATIONAL_PLACEHOLDER_HUBS,
         "--out", str(out)], capture_output=True, text=True)
    assert chk.returncode == 0, chk.stdout[-3000:] + chk.stderr[-1000:]
    assert "ALL CHECKS PASSED" in chk.stdout
