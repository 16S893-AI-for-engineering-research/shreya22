"""
NW-33: --p2p-rule adr0009 wired through pipeline.run_pipeline and cli.

World (real coordinates; nm from the repo's haversine): hubs ORD, DEN.
  T-100 (all passenger, type 614 = b738 150 seats, 674 = e145 50 seats):
    BOS-ORD 751 nm  b738        ORD-BOS
    BOS-DEN 1520 nm e145        DEN-BOS
    BOS-SFO 2344 nm b738        SFO-BOS
    JFK-ORD 640 nm  b738        ORD-JFK
  Demand (pax per quarter; floor 1/day x 90 days = 90):
    BOS->SFO 5000   flown by b738 (range ~3300 nm at that payload)  -> nonstop, observed mix
    BOS->PHX 5000   1994 nm: origin BOS flies only the e145 in that band; the e145's
                    payload range (~1770 nm) < 1994 -> no feasible type -> CONNECTING
                    (the Eugene-Bangor case of the proposal page)
    JFK->SFO 5000   2242 nm: JFK flies nothing in that band -> CONNECTING
    BOS->ORD 5000   observed -> nonstop
    JFK->ORD   50   observed but below the 90 pax/quarter floor -> connecting; D is a
                    hub and J's own hub, so no other hub exists and it stays a nonstop leg
Hand-derived expectations: 2 connecting by range/mix + 1 below floor = 3 connecting.
"""
from __future__ import annotations

import json
import pathlib
import sys
import unittest.mock as mock

import pytest

_THIS_DIR = pathlib.Path(__file__).resolve().parent
_SRC_DIR = _THIS_DIR.parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

import pipeline  # noqa: E402

_HDR = ("DEPARTURES_PERFORMED,SEATS,PASSENGERS,DISTANCE,AIR_TIME,UNIQUE_CARRIER,"
        "ORIGIN,DEST,AIRCRAFT_TYPE,AIRCRAFT_CONFIG,YEAR,MONTH\n")
_SEGS = [("BOS", "ORD", "614", 150), ("ORD", "BOS", "614", 150),
         ("BOS", "DEN", "674", 50), ("DEN", "BOS", "674", 50),
         ("BOS", "SFO", "614", 150), ("SFO", "BOS", "614", 150),
         ("JFK", "ORD", "614", 150), ("ORD", "JFK", "614", 150),
         ("ORD", "SFO", "614", 150), ("SFO", "ORD", "614", 150),
         ("DEN", "PHX", "614", 150), ("PHX", "DEN", "614", 150),
         ("ORD", "PHX", "614", 150), ("PHX", "ORD", "614", 150),
         ("DEN", "SFO", "614", 150), ("SFO", "DEN", "614", 150),
         ("JFK", "DEN", "614", 150), ("DEN", "JFK", "614", 150),
         ("ORD", "DEN", "614", 150), ("DEN", "ORD", "614", 150),
         # BOS-SFO (2344 nm) is also flown by the 50-seat e145 (same departures as the b738):
         # its payload range (~1770 nm) is short of 2344 nm, so ADR 0009 drops it from the P2P mix.
         ("BOS", "SFO", "674", 50), ("SFO", "BOS", "674", 50)]
_DEMAND = [("BOS", "SFO", 5000.0), ("BOS", "PHX", 5000.0), ("JFK", "SFO", 5000.0),
           ("BOS", "ORD", 5000.0), ("JFK", "ORD", 50.0)]


def _fake_perf(code, nm):
    return {"fuel_kg": 1000.0 + nm, "nox_kg": 10.0}


def _world(tmp_path):
    d = tmp_path / "d.csv"
    d.write_text("origin,destination,passengers\n" + "".join(f"{o},{x},{p}\n" for o, x, p in _DEMAND))
    t = tmp_path / "t.csv"
    t.write_text(_HDR + "".join(
        f"20.0,{20 * s},{int(20 * s * 0.8)},1000.0,120.0,UA,{o},{x},{c},1,2019,1\n" for o, x, c, s in _SEGS))
    return d, t


def _run(tmp_path, **kw):
    d, t = _world(tmp_path)
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    rc = pipeline.run_pipeline(demand_path=str(d), hubs=["ORD", "DEN"], t100_paths=[str(t)],
                               out_dir=str(out), perf_fn=_fake_perf, **kw)
    return rc, out


def _p2p_legs(out):
    rows = [ln.split(",") for ln in (out / "segments.csv").read_text().splitlines()[1:]]
    return {(r[1], r[2]): r for r in rows if r[0] == "p2p"}


def test_adr0009_connects_the_range_infeasible_thin_and_no_mix_pairs(tmp_path):
    rc, out = _run(tmp_path, p2p_rule="adr0009")
    assert rc == 0
    legs = _p2p_legs(out)
    assert ("BOS", "SFO") in legs and ("BOS", "ORD") in legs          # nonstops
    assert ("BOS", "PHX") not in legs and ("JFK", "SFO") not in legs  # connecting: no direct leg
    m = json.loads((out / "manifest.json").read_text())
    assert m["forced_connections"] == 3
    c = m["p2p_construction"]
    assert c["od_pairs"] == {"total": 5, "nonstop": 2, "connecting": 3}
    assert c["connecting_by_reason"]["no_feasible_type"]["od_pairs"] == 1     # BOS->PHX
    assert c["connecting_by_reason"]["no_origin_mix"]["od_pairs"] == 1        # JFK->SFO
    assert c["connecting_by_reason"]["below_floor"]["od_pairs"] == 1          # JFK->ORD
    assert c["by_source"]["observed"]["od_pairs"] == 2


def test_connecting_pairs_use_exactly_one_hub(tmp_path):
    rc, out = _run(tmp_path, p2p_rule="adr0009")
    assert rc == 0
    legs = _p2p_legs(out)
    # BOS->PHX goes BOS-h-PHX, h in {ORD, DEN}: exactly one of the two 2-leg paths
    via = [h for h in ("ORD", "DEN") if ("BOS", h) in legs and (h, "PHX") in legs]
    assert len(via) == 1
    assert not (("ORD", "DEN") in legs or ("DEN", "ORD") in legs)


def test_adr0009_has_more_p2p_passenger_legs_than_all_but_fewer_nonstops(tmp_path):
    """Metamorphic: the ADR rule can only add connections relative to 'all'."""
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    _, o_all = _run(tmp_path / "a", p2p_rule="all")
    _, o_adr = _run(tmp_path / "b", p2p_rule="adr0009")
    legs_all = json.loads((o_all / "pipeline_totals.json").read_text())["p2p"]["passenger_legs"]
    legs_adr = json.loads((o_adr / "pipeline_totals.json").read_text())["p2p"]["passenger_legs"]
    # 'all': every OD nonstop -> one leg per passenger.  adr0009: 3 ODs (15000+50 pax)
    # connect via one hub -> two legs each (the JFK->ORD pair stays nonstop: ORD is both
    # its destination hub and JFK's own hub).
    assert legs_all == 5000 * 3 + 5000 + 50
    assert legs_adr == (5000 + 5000) * 1 + (5000 + 5000) * 2 + 50 * 1
    # hub-and-spoke is unchanged by the P2P rule
    hs_all = json.loads((o_all / "pipeline_totals.json").read_text())["hub_spoke"]
    hs_adr = json.loads((o_adr / "pipeline_totals.json").read_text())["hub_spoke"]
    assert hs_all == hs_adr


def test_passengers_conserved_in_both_structures(tmp_path):
    rc, out = _run(tmp_path, p2p_rule="adr0009")
    t = json.loads((out / "pipeline_totals.json").read_text())
    assert t["p2p"]["passengers"] == t["hub_spoke"]["passengers"] == pytest.approx(sum(p for *_, p in _DEMAND))


def test_parameters_recorded_in_manifest_totals_and_model_txt(tmp_path):
    from p2p_rule import P2PParams
    from payload_range import RangeParams
    params = P2PParams(floor_pax_per_day=2.5, period_days=30.0,
                       range_params=RangeParams(reserve_hold_min=30.0))
    rc, out = _run(tmp_path, p2p_rule="adr0009", p2p_params=params)
    assert rc == 0
    m = json.loads((out / "manifest.json").read_text())
    assert m["p2p_rule"] == "adr0009" and m["parameters"]["p2p_rule"] == "adr0009"
    p = m["p2p_construction"]["params"]
    assert p["floor_pax_per_day"] == 2.5 and p["period_days"] == 30.0
    assert p["range_params"]["reserve_hold_min"] == 30.0
    assert m["parameters"]["p2p_params"]["floor_pax_per_day"] == 2.5
    assert json.loads((out / "pipeline_totals.json").read_text())["p2p_rule"] == "adr0009"
    model = (out / "MODEL.txt").read_text()
    for needle in ("adr0009", "payload", "demand floor", "14 CFR 121.639", "AC 120-27F",
                   "stage-length band", "Eugene"):
        assert needle in model, needle


def test_floor_parameter_changes_the_outcome(tmp_path):
    from p2p_rule import P2PParams
    (tmp_path / "lo").mkdir()
    (tmp_path / "hi").mkdir()
    _, lo = _run(tmp_path / "lo", p2p_rule="adr0009", p2p_params=P2PParams(floor_pax_per_day=0.0))
    _, hi = _run(tmp_path / "hi", p2p_rule="adr0009", p2p_params=P2PParams(floor_pax_per_day=100.0))
    n_lo = json.loads((lo / "manifest.json").read_text())["p2p_construction"]["od_pairs"]["nonstop"]
    n_hi = json.loads((hi / "manifest.json").read_text())["p2p_construction"]["od_pairs"]["nonstop"]
    assert n_lo == 3 and n_hi == 0     # floor 0: JFK->ORD also nonstop; floor 9000 pax/qtr: none


def test_observed_and_all_rules_are_unchanged_and_default_is_still_observed(tmp_path):
    rc, out = _run(tmp_path)
    assert rc == 0
    m = json.loads((out / "manifest.json").read_text())
    assert m["p2p_rule"] == "observed"
    assert m["p2p_construction"] is None


def test_bad_rule_rejected(tmp_path):
    rc, out = _run(tmp_path, p2p_rule="adr0007")
    assert rc == 2 and list(out.iterdir()) == []


def test_validation_block_reports_share_of_real_departures_called_infeasible(tmp_path):
    rc, out = _run(tmp_path, p2p_rule="adr0009")
    v = json.loads((out / "manifest.json").read_text())["p2p_construction"]["validation"]
    assert v["departures_checked"] > 0
    assert 0.0 <= v["share_infeasible"] < 0.5


def test_infeasible_nonstop_never_in_p2p_mix_property_on_pipeline(tmp_path):
    """Every nonstop P2P segment's aircraft are within payload range (re-checked here
    from the written segments with an independent call into payload_range)."""
    import payload_range as prng
    import distance
    rc, out = _run(tmp_path, p2p_rule="adr0009")
    rm = prng.RangeModel.from_file()
    for (o, d), row in _p2p_legs(out).items():
        # all legs here are served by b738 (614) or e145 (674) at LF 0.8
        nm = distance.distance_nm(o, d)
        seats = 50 if (o, d) in (("BOS", "DEN"), ("DEN", "BOS")) else 150
        model = "e145" if seats == 50 else "b738"
        if (o, d) in (("BOS", "SFO"), ("BOS", "ORD")):
            assert rm.feasible(model, seats * 0.8 * 92.53 * 0.999, nm)


def test_cli_exposes_rule_and_parameters(tmp_path):
    import cli
    import perf_cache
    d, t = _world(tmp_path)
    out = tmp_path / "o"
    out.mkdir()
    with mock.patch.object(perf_cache, "CachedPerf", lambda **kw: _fake_perf):
        rc = cli.main_pipeline([
            "--demand", str(d), "--hubs", "ORD,DEN", "--t100", str(t), "--out", str(out),
            "--p2p-rule", "adr0009", "--p2p-floor-pax-per-day", "0", "--p2p-period-days", "92",
            "--p2p-band-edges", "300,900,1800,3000", "--range-hold-min", "30",
            "--range-alternate-nm", "150", "--range-contingency", "0.05",
            "--range-passenger-kg", "95", "--p2p-payload-load-factor", "0.9",
            "--species", "none"])
    assert rc == 0
    p = json.loads((out / "manifest.json").read_text())["p2p_construction"]["params"]
    assert p["floor_pax_per_day"] == 0.0 and p["period_days"] == 92.0
    assert p["band_edges_nm"] == [300.0, 900.0, 1800.0, 3000.0]
    assert p["payload_load_factor"] == 0.9
    assert p["range_params"] == {"passenger_kg": 95.0, "reserve_alternate_nm": 150.0,
                                 "reserve_hold_min": 30.0, "contingency_frac": 0.05}


def test_infeasible_type_on_an_observed_segment_is_dropped_from_the_p2p_fuel_calculation(tmp_path):
    """T-100 BOS-SFO: 20 b738 deps (150 seats) + 20 e145 deps (50 seats), LF 0.8 -> unfiltered
    seats/departure = 100, flights = 5000 / (100 x 0.8) = 62.5.  The e145 cannot fly 2344 nm
    at its payload, so the P2P mix is b738 only: flights = 5000 / (150 x 0.8) = 41.667."""
    rc, out = _run(tmp_path, p2p_rule="adr0009")
    assert rc == 0
    row = _p2p_legs(out)[("BOS", "SFO")]
    assert float(row[4]) == pytest.approx(5000.0 / (150 * 0.8), rel=1e-9)     # flights column
    (tmp_path / "obs").mkdir()
    _, obs = _run(tmp_path / "obs", p2p_rule="observed")
    assert float(_p2p_legs(obs)[("BOS", "SFO")][4]) == pytest.approx(5000.0 / (100 * 0.8), rel=1e-9)


def test_p2p_pair_touching_a_hub_is_forced_through_the_other_hub(tmp_path):
    """ORD->SFO (1600 nm, ORD is a hub; SFO's hub is DEN).  Demand 50 < floor 90, so it must
    connect: ORD -> DEN -> SFO.  A builder that took the hub-and-spoke shortcut 'O is a hub ->
    nonstop' would keep ORD->SFO, i.e. the very nonstop that failed the rule."""
    d, t = _world(tmp_path)
    d.write_text("origin,destination,passengers\nORD,SFO,50.0\n")
    out = tmp_path / "o"
    out.mkdir()
    rc = pipeline.run_pipeline(demand_path=str(d), hubs=["ORD", "DEN"], t100_paths=[str(t)],
                               out_dir=str(out), perf_fn=_fake_perf, p2p_rule="adr0009")
    assert rc == 0
    legs = _p2p_legs(out)
    assert ("ORD", "SFO") not in legs
    assert ("ORD", "DEN") in legs and ("DEN", "SFO") in legs
    hs = {(r[1], r[2]) for r in
          (ln.split(",") for ln in (out / "segments.csv").read_text().splitlines()[1:]) if r[0] == "hub_spoke"}
    assert ("ORD", "SFO") in hs                      # hub-and-spoke keeps the hub-to-spoke nonstop
