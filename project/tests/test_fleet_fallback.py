"""
NW-37: treatment of aircraft codes that have no OpenAP model.

Scientific contract
-------------------
* Every BTS aircraft code that BTS_TO_OPENAP maps to None gets an explicit
  size-class fallback OpenAP model (FALLBACK_OPENAP).  BTS_TO_OPENAP itself is
  unchanged (NW-21 numbers, fuel_gap, t2_check and the trip tool depend on it).
* Every departure falls in exactly one class: exact | proxy | fallback |
  unmapped.  'unmapped' = no OpenAP model AND no fallback (or treatment
  'exclude'); those departures are excluded from fuel but always counted.
* Run outputs report the flight / fuel / NOx share of each class.

Expected values below are hand-derived (shown in each docstring), never taken
from the function under test.
"""
from __future__ import annotations

import csv
import json
import math
import pathlib
import random
import sys

import pytest

_THIS = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(_THIS.parent / "src"))

import fleet  # noqa: E402
from networks import RouteFlow  # noqa: E402
from network_perf import network_perf  # noqa: E402

_FIX = _THIS / "fixtures" / "bts" / "q1_2019_aircraft_types.csv"
CLASSES = ("exact", "proxy", "fallback", "unmapped")


def _national() -> dict[str, float]:
    with _FIX.open() as f:
        return {r["aircraft_type"]: float(r["departures"]) for r in csv.DictReader(f)}


# ═════════════════════════════════════════════════════════════════════════
# 1. fallback table
# ═════════════════════════════════════════════════════════════════════════

def test_fallback_table_covers_exactly_the_none_codes():
    """
    Kind: property (completeness / no extras).
    Tolerance: exact set equality.
    Catches: a code mapped to None in BTS_TO_OPENAP with no fallback entry
             (would silently drop its fuel), or a fallback for a code that is
             already exact/proxy (would never be used, misleading).
    Cannot catch: a bad physical choice of fallback model.
    """
    none_codes = {c for c, v in fleet.BTS_TO_OPENAP.items() if v is None}
    assert set(fleet.FALLBACK_OPENAP) == none_codes
    assert set(fleet.FALLBACK_NOTES) == none_codes


def test_fallback_models_exist_in_installed_openap():
    """
    Kind: property against the external library.
    Tolerance: exact.
    Catches: a typo'd or non-existent OpenAP code in the fallback table, which
             would only blow up mid-run at national scale.
    """
    from openap import prop
    available = set(prop.available_aircraft())
    bad = {c: m for c, m in fleet.FALLBACK_OPENAP.items() if m not in available}
    assert not bad, bad


def test_fallback_size_class_hand_examples():
    """
    Kind: example (hand-chosen size-class ladder).
    Reason: 717-200 ~110 seats/MTOW 55 t -> e190 (100 seats/50 t); MD-80 ~147
            seats/68 t JT8D -> b734 (68 t, early-generation, same class);
            MD-90 ~158 seats, V2500 (same engine as a320) -> a320;
            Cessna Caravan (9 seats) -> smallest model c550;
            ATR-72 (70 seats) -> e170 (72 seats); Saab 340 (33 seats) -> e145;
            Gulfstream G-V (large cabin) -> glf6.
    Cannot catch: whether the proxy is physically adequate (see MODEL.txt).
    """
    exp = {"608": "e190", "655": "b734", "656": "a320", "416": "c550",
           "442": "e170", "456": "e145", "667": "glf6"}
    for code, model in exp.items():
        assert fleet.FALLBACK_OPENAP[code] == model, code


# ═════════════════════════════════════════════════════════════════════════
# 2. classification
# ═════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("code,treatment,cls,model", [
    ("614", "size_class", "exact", "b738"),
    ("699", "size_class", "proxy", "a321"),
    ("608", "size_class", "fallback", "e190"),
    ("608", "exclude", "unmapped", None),
    ("614", "exclude", "exact", "b738"),
    ("699", "exclude", "proxy", "a321"),
    ("000", "size_class", "unmapped", None),   # code absent from every table
    ("000", "exclude", "unmapped", None),
])
def test_mapping_class_and_openap_code(code, treatment, cls, model):
    """
    Kind: example table.  Catches: wrong bucket, or class/model disagreement.
    """
    assert fleet.mapping_class(code, treatment) == cls
    assert fleet.openap_code(code, treatment) == model


def test_invalid_treatment_rejected():
    """Kind: negative.  Catches: a typo'd treatment silently acting as 'exclude'."""
    with pytest.raises(ValueError, match="treatment"):
        fleet.mapping_class("614", "bogus")
    with pytest.raises(ValueError, match="treatment"):
        fleet.openap_code("614", "bogus")


def test_class_and_model_always_consistent():
    """
    Kind: property over all known codes + an unknown one.
    Catches: a code whose class says it has a model but openap_code is None
             (or the converse) -- the exact silent-drop failure mode.
    """
    for treatment in fleet.UNMAPPED_TREATMENTS:
        for code in list(fleet.BTS_TO_OPENAP) + ["000"]:
            cls = fleet.mapping_class(code, treatment)
            assert cls in CLASSES
            assert (fleet.openap_code(code, treatment) is None) == (cls == "unmapped")


def test_national_q1_2019_class_shares_match_nw21_report():
    """
    Kind: golden against the NW-21 report quoted in the task
          (68% exact, 20% proxy, 12% unmapped of national departures).
    Tolerance: abs 0.005 (the task quotes whole percents).
    Also: under size_class the 12% moves to 'fallback' and 'unmapped' is 0
          (every national Q1 code has a fallback); under 'exclude' it stays
          unmapped.  Shares always sum to 1 (partition property).
    """
    nat = _national()
    total = sum(nat.values())
    for treatment, expect in {
        "size_class": {"exact": 0.68, "proxy": 0.20, "fallback": 0.12, "unmapped": 0.0},
        "exclude":    {"exact": 0.68, "proxy": 0.20, "fallback": 0.0, "unmapped": 0.12},
    }.items():
        got = dict.fromkeys(CLASSES, 0.0)
        for code, deps in nat.items():
            got[fleet.mapping_class(code, treatment)] += deps / total
        assert math.isclose(sum(got.values()), 1.0, abs_tol=1e-12)
        for cls in CLASSES:
            assert abs(got[cls] - expect[cls]) < 0.005, (treatment, cls, got)


# ═════════════════════════════════════════════════════════════════════════
# 3. network_perf by-class breakdown
# ═════════════════════════════════════════════════════════════════════════

_CODES_CLS = {"E": "exact", "P": "proxy", "F": "fallback", "U": "unmapped"}
_FUEL = {"E": 100.0, "P": 200.0, "F": 400.0}   # kg per flight; NOx = 0.1 * fuel


def _perf(code, dist):
    if code not in _FUEL:
        return None
    return {"fuel_kg": _FUEL[code], "nox_kg": 0.1 * _FUEL[code]}


def _classify(code):
    return _CODES_CLS[code]


def _mix(shares, seg=("A", "B"), spd=100.0, lf=0.5):
    return {seg: {"shares": shares, "seats_per_departure": spd,
                  "load_factor": lf, "_total_departures": 10.0}}


def test_by_class_hand_example():
    """
    Kind: example, hand-calculated.
    Segment A->B, 1000 pax, spd 100, LF 0.5 => flights = 1000/(100*0.5) = 20.
    Shares E .5, P .2, F .2, U .1.
      flights : E 10, P 4, F 4, U 2
      fuel    : E 10*100=1000, P 4*200=800, F 4*400=1600, U 0  -> 3400
      nox     : 10% of fuel
    Catches: wrong class bucket, share not multiplied by flights, unmapped
             flights being dropped instead of counted.
    """
    routes = [RouteFlow("A", "B", ("A", "B"), 1000.0)]
    r = network_perf(routes, _mix({"E": .5, "P": .2, "F": .2, "U": .1}),
                     _perf, lambda a, b: 100.0, classify=_classify)
    bc = r["by_class"]
    assert set(bc) == set(CLASSES)
    exp_fl = {"exact": 10, "proxy": 4, "fallback": 4, "unmapped": 2}
    exp_fu = {"exact": 1000, "proxy": 800, "fallback": 1600, "unmapped": 0}
    for c in CLASSES:
        assert bc[c]["flights"] == pytest.approx(exp_fl[c], rel=1e-12)
        assert bc[c]["fuel_kg"] == pytest.approx(exp_fu[c], rel=1e-12)
        assert bc[c]["nox_kg"] == pytest.approx(0.1 * exp_fu[c], rel=1e-12)
    assert r["total_fuel_kg"] == pytest.approx(3400.0, rel=1e-12)
    assert r["total_flights"] == pytest.approx(20.0, rel=1e-12)


def test_by_class_partition_property_random():
    """
    Kind: property (conservation), 200 seeded random instances.
    Invariants: sum over classes of flights == total_flights; of fuel ==
    total_fuel_kg; of nox == total_nox_kg.  I.e. every flight lands in exactly
    one class -- nothing dropped without being counted.
    Catches: a class bucket being skipped for some branch (e.g. unmapped).
    """
    rng = random.Random(37)
    for _ in range(200):
        w = [rng.random() for _ in range(4)]
        s = sum(w)
        shares = {k: x / s for k, x in zip("EPFU", w)}
        pax = rng.uniform(1, 1e5)
        routes = [RouteFlow("A", "B", ("A", "B"), pax)]
        r = network_perf(routes, _mix(shares, spd=rng.uniform(5, 300), lf=rng.uniform(.3, .95)),
                         _perf, lambda a, b: rng.uniform(50, 3000), classify=_classify)
        bc = r["by_class"]
        assert sum(bc[c]["flights"] for c in CLASSES) == pytest.approx(r["total_flights"], rel=1e-12)
        assert sum(bc[c]["fuel_kg"] for c in CLASSES) == pytest.approx(r["total_fuel_kg"], rel=1e-12)
        assert sum(bc[c]["nox_kg"] for c in CLASSES) == pytest.approx(r["total_nox_kg"], rel=1e-12)


def test_by_class_metamorphic_doubling_demand_doubles_every_class():
    """Kind: metamorphic.  Catches: a class quantity not proportional to load."""
    mix = _mix({"E": .4, "P": .3, "F": .2, "U": .1})
    r1 = network_perf([RouteFlow("A", "B", ("A", "B"), 300.0)], mix, _perf, lambda a, b: 500.0, classify=_classify)
    r2 = network_perf([RouteFlow("A", "B", ("A", "B"), 600.0)], mix, _perf, lambda a, b: 500.0, classify=_classify)
    for c in CLASSES:
        for k in ("flights", "fuel_kg", "nox_kg"):
            assert r2["by_class"][c][k] == pytest.approx(2 * r1["by_class"][c][k], rel=1e-12)


def test_perf_none_is_counted_as_unmapped_whatever_classify_says():
    """
    Kind: negative / consistency.
    If perf has no numbers for a code the classifier called 'exact', the
    flights must still be counted -- under 'unmapped', not dropped and not
    credited with fuel.  Catches: a perf/table mismatch silently losing flights.
    """
    routes = [RouteFlow("A", "B", ("A", "B"), 1000.0)]
    r = network_perf(routes, _mix({"E": .5, "U": .5}), _perf, lambda a, b: 1.0,
                     classify=lambda c: "exact")
    assert r["by_class"]["unmapped"]["flights"] == pytest.approx(10.0)
    assert r["by_class"]["exact"]["flights"] == pytest.approx(10.0)
    assert r["by_class"]["unmapped"]["fuel_kg"] == 0.0


def test_perf_numbers_for_class_unmapped_raises():
    """
    Kind: negative.  perf produced fuel for a code classified 'unmapped' (e.g.
    caller used the size-class perf with treatment 'exclude'): refuse rather
    than mislabel fuel.  Catches: inconsistent treatment between layers.
    """
    routes = [RouteFlow("A", "B", ("A", "B"), 1000.0)]
    with pytest.raises(ValueError, match="unmapped"):
        network_perf(routes, _mix({"E": 1.0}), _perf, lambda a, b: 1.0,
                     classify=lambda c: "unmapped")


def test_default_classify_labels_mapped_exact_and_none_unmapped():
    """
    Kind: backward compatibility.  Existing callers pass no classifier: result
    keeps its old keys and gains by_class with mapped->exact, None->unmapped.
    """
    routes = [RouteFlow("A", "B", ("A", "B"), 1000.0)]
    r = network_perf(routes, _mix({"E": .75, "U": .25}), _perf, lambda a, b: 1.0)
    assert r["by_class"]["exact"]["flights"] == pytest.approx(15.0)
    assert r["by_class"]["unmapped"]["flights"] == pytest.approx(5.0)
    assert r["unmapped_share"] == pytest.approx(0.25)


def test_missing_segment_passengers_reported():
    """
    Kind: example.  Segment absent from the mix (allow_missing) has its
    passenger load reported (not just its name), so its dropped flights are
    countable.  Hand value: 70 + 30 = 100 pax on B->C.
    """
    routes = [RouteFlow("A", "B", ("A", "B"), 10.0),
              RouteFlow("B", "C", ("B", "C"), 70.0),
              RouteFlow("B", "C", ("B", "C"), 30.0)]
    r = network_perf(routes, _mix({"E": 1.0}), _perf, lambda a, b: 1.0, allow_missing=True)
    assert r["missing_segment_passengers"] == pytest.approx(100.0)
    assert r["missing_segments"] == [("B", "C")]


# ═════════════════════════════════════════════════════════════════════════
# 4. pipeline outputs
# ═════════════════════════════════════════════════════════════════════════
# T-100 fixture (hand-built).  Region BOS/ORD/SFO.  Segment BOS->ORD carries
#   614 (b738, exact) 4 deps, 699 (a321, proxy) 2 deps, 608 (717, fallback) 3
#   deps, 000 (unknown code) 1 dep -> 10 deps.  Every other directed pair has
#   10 deps of 614 only.  seats 100/dep, LF = pax/seats = 0.5 everywhere
#   => passengers per flight = 50.
_HDR = ("DEPARTURES_PERFORMED,SEATS,PASSENGERS,DISTANCE,AIR_TIME,"
        "UNIQUE_CARRIER,ORIGIN,DEST,AIRCRAFT_TYPE,AIRCRAFT_CONFIG,YEAR,MONTH\n")


def _row(deps, o, d, code):
    return f"{deps},{deps * 100.0},{deps * 50.0},800.0,100.0,UA,{o},{d},{code},1,2019,1\n"


def _t100(tmp):
    p = tmp / "t100.csv"
    rows = [_row(4, "BOS", "ORD", "614"), _row(2, "BOS", "ORD", "699"),
            _row(3, "BOS", "ORD", "608"), _row(1, "BOS", "ORD", "000")]
    for o, d in [("ORD", "BOS"), ("ORD", "SFO"), ("SFO", "ORD"), ("BOS", "SFO"), ("SFO", "BOS")]:
        rows.append(_row(10, o, d, "614"))
    p.write_text(_HDR + "".join(rows), encoding="utf-8")
    return p


def _demand(tmp):
    p = tmp / "demand.csv"
    # one OD only: 500 pax BOS->ORD nonstop in both structures => 500/50 = 10 flights
    p.write_text("origin,destination,passengers\nBOS,ORD,500.0\n", encoding="utf-8")
    return p


_FUEL_BY_MODEL = {"b738": 1000.0, "a321": 2000.0, "e190": 600.0}


def _perf_for(treatment):
    def perf(code, dist):
        m = fleet.openap_code(code, treatment)
        if m is None:
            return None
        return {"fuel_kg": _FUEL_BY_MODEL[m], "nox_kg": 0.01 * _FUEL_BY_MODEL[m]}
    return perf


def _run(tmp, treatment, **kw):
    import pipeline
    out = tmp / f"out_{treatment}"
    out.mkdir()
    rc = pipeline.run_pipeline(str(_demand(tmp)), ["ORD"], [str(_t100(tmp))], str(out),
                               _perf_for(treatment), unmapped_treatment=treatment, **kw)
    assert rc == 0
    return out


def test_pipeline_reports_class_shares_size_class(tmp_path):
    """
    Kind: example, hand-calculated.  Treatment size_class, p2p BOS->ORD only.
    Flights = 500 / 50 = 10 => by class: exact 4, proxy 2, fallback 3,
    unmapped 1 (10 deps; shares .4/.2/.3/.1).
    Fuel: exact 4*1000=4000; proxy 2*2000=4000; fallback 3*600=1800; unmapped 0
          -> total 9800.   Shares of fuel: 4000/9800, 4000/9800, 1800/9800, 0.
    NOx = 1% of fuel.
    Catches: fallback fuel missing from totals, wrong bucket, shares computed
             over the wrong denominator.
    """
    out = _run(tmp_path, "size_class")
    d = json.loads((out / "pipeline_totals.json").read_text())
    assert d["unmapped_treatment"] == "size_class"
    bc = d["p2p"]["by_class"]
    fl = {"exact": 4, "proxy": 2, "fallback": 3, "unmapped": 1}
    fu = {"exact": 4000, "proxy": 4000, "fallback": 1800, "unmapped": 0}
    for c in CLASSES:
        assert bc[c]["flights"] == pytest.approx(fl[c], rel=1e-12)
        assert bc[c]["fuel_kg"] == pytest.approx(fu[c], rel=1e-12)
        assert bc[c]["nox_kg"] == pytest.approx(0.01 * fu[c], rel=1e-12)
        assert bc[c]["flight_share"] == pytest.approx(fl[c] / 10, rel=1e-12)
        assert bc[c]["fuel_share"] == pytest.approx(fu[c] / 9800, rel=1e-12)
        assert bc[c]["nox_share"] == pytest.approx(fu[c] / 9800, rel=1e-12)
    assert d["p2p"]["fuel_kg"] == pytest.approx(9800.0, rel=1e-12)
    assert d["p2p"]["flights"] == pytest.approx(10.0, rel=1e-12)


def test_pipeline_exclude_treatment_is_lower_bound_and_still_counts_flights(tmp_path):
    """
    Kind: metamorphic (treatment switch) + conservation.
    exclude: the 3 fallback flights become 'unmapped' (4 unmapped total),
    fuel drops by exactly the fallback fuel 1800 -> 8000; total flights stay 10
    (nothing dropped).  Catches: fuel_exclude >= fuel_size_class, or flights
    changing with the treatment.
    """
    a = json.loads((_run(tmp_path, "size_class") / "pipeline_totals.json").read_text())
    b = json.loads((_run(tmp_path, "exclude") / "pipeline_totals.json").read_text())
    assert b["p2p"]["flights"] == pytest.approx(a["p2p"]["flights"], rel=1e-12)
    assert b["p2p"]["by_class"]["fallback"]["flights"] == 0.0
    assert b["p2p"]["by_class"]["unmapped"]["flights"] == pytest.approx(4.0, rel=1e-12)
    assert b["p2p"]["fuel_kg"] == pytest.approx(8000.0, rel=1e-12)
    assert a["p2p"]["fuel_kg"] - b["p2p"]["fuel_kg"] == pytest.approx(1800.0, rel=1e-12)


def test_pipeline_class_flights_sum_to_total_both_structures(tmp_path):
    """Kind: conservation.  No departure dropped without being counted."""
    d = json.loads((_run(tmp_path, "size_class") / "pipeline_totals.json").read_text())
    for s in ("p2p", "hub_spoke"):
        bc = d[s]["by_class"]
        assert sum(bc[c]["flights"] for c in CLASSES) == pytest.approx(d[s]["flights"], rel=1e-12)
        assert sum(bc[c]["fuel_kg"] for c in CLASSES) == pytest.approx(d[s]["fuel_kg"], rel=1e-12)
        assert sum(bc[c]["nox_kg"] for c in CLASSES) == pytest.approx(d[s]["nox_kg"], rel=1e-12)
        assert sum(bc[c]["flight_share"] for c in CLASSES) == pytest.approx(1.0, rel=1e-12)


def test_pipeline_class_rows_in_csv_and_fleet_mapping_file(tmp_path):
    """
    Kind: example.  The CSV carries fuel_share_<class>; fleet_mapping.csv lists
    every code in the region mix with its class, OpenAP model and T-100
    departures.  The region is the demand airports + hubs = {BOS, ORD}, so the
    mix holds BOS->ORD (614:4, 699:2, 608:3, 000:1) and ORD->BOS (614:10):
    hand value 614 -> 14 departures.
    """
    out = _run(tmp_path, "size_class")
    rows = {(r["structure"], r["metric"]): r
            for r in csv.DictReader((out / "pipeline_totals.csv").open())}
    assert float(rows[("p2p", "fuel_share_fallback")]["value"]) == pytest.approx(1800 / 9800, rel=1e-12)
    fm = {r["bts_code"]: r for r in csv.DictReader((out / "fleet_mapping.csv").open())}
    assert fm["608"]["class"] == "fallback" and fm["608"]["openap"] == "e190"
    assert fm["699"]["class"] == "proxy" and fm["699"]["openap"] == "a321"
    assert fm["000"]["class"] == "unmapped" and fm["000"]["openap"] == ""
    assert float(fm["614"]["t100_departures"]) == pytest.approx(14.0)
    assert float(fm["608"]["t100_departures"]) == pytest.approx(3.0)
    man = json.loads((out / "manifest.json").read_text())
    assert man["unmapped_treatment"] == "size_class"
    assert "fleet_mapping.csv" in man["outputs"]
    assert man["unmapped_codes"] == ["000"]
    assert man["fallback_codes"] == ["608"]


def test_pipeline_reports_missing_segment_passengers(tmp_path):
    """
    Kind: example.  Demand SFO->BOS 120 pax but T-100 lacks SFO->BOS: those
    120 passengers' flights cannot be computed; they must be *reported*
    (missing_segment_passengers=120 in the totals), not silently dropped.
    """
    import pipeline
    t = tmp_path / "t.csv"
    t.write_text(_HDR + _row(10, "BOS", "ORD", "614") + _row(10, "ORD", "BOS", "614")
                 + _row(10, "ORD", "SFO", "614") + _row(10, "SFO", "ORD", "614"), encoding="utf-8")
    dm = tmp_path / "d.csv"
    dm.write_text("origin,destination,passengers\nSFO,BOS,120.0\n", encoding="utf-8")
    out = tmp_path / "o"; out.mkdir()
    rc = pipeline.run_pipeline(str(dm), ["ORD"], [str(t)], str(out), _perf_for("size_class"),
                               p2p_rule="all")
    assert rc == 0
    d = json.loads((out / "pipeline_totals.json").read_text())
    assert d["p2p"]["missing_segment_passengers"] == pytest.approx(120.0)
    assert d["p2p"]["missing_segment_count"] == 1
    # hub route SFO->ORD->BOS uses only observed segments
    assert d["hub_spoke"]["missing_segment_passengers"] == 0.0


def test_pipeline_rejects_bad_treatment(tmp_path):
    """Kind: negative.  Bad treatment: non-zero exit, nothing written."""
    import pipeline
    out = tmp_path / "o"; out.mkdir()
    rc = pipeline.run_pipeline(str(_demand(tmp_path)), ["ORD"], [str(_t100(tmp_path))], str(out),
                               _perf_for("size_class"), unmapped_treatment="bogus")
    assert rc != 0 and list(out.iterdir()) == []


def test_model_txt_documents_fallback(tmp_path):
    """Kind: documentation check.  MODEL.txt states the treatment, its bias
    direction and the fact that it is a flagged, ADR-less modelling choice."""
    t = (_run(tmp_path, "size_class") / "MODEL.txt").read_text()
    for needle in ("size_class", "fallback", "MODELLING CHOICE", "over-estimate", "exclude"):
        assert needle in t, needle
    assert "are excluded from fuel sums" not in t   # stale statement removed
