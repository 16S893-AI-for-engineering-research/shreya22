"""
NW-56: pipeline wiring of leg_mix (every routed leg gets an aircraft mix).

World (real coordinates; hub ORD only; every T-100 row is a b738, 150 seats, LF 0.8,
20 departures): flown segments  BOS->ORD (751 nm)  ORD->BOS  JFK->ORD (641)  ORD->ATL (527).
Demand (passengers per quarter), P2P rule 'observed' (so P2P = routes through ORD):
    BOS->JFK 1000   BOS-ORD-JFK : ORD->JFK (641 nm) is NOT flown.
                    Origin ORD flies ORD->ATL (527 nm) in the same band (500-750)
                    -> 'origin_band' b738.
    ATL->BOS  500   ATL-ORD-BOS : ATL->ORD is NOT flown and ATL flies nothing at all
                    -> 'fallback' (network-wide band 500-750: the b738 of ORD->ATL).
    ORD->HNL  200   ORD->HNL (~3680 nm, band >= 3500): no departures in that band anywhere
                    -> 'unpriced', listed, never silently zero.
Fake perf: fuel = 1000 + nm per flight, so a leg's fuel is hand-derivable.
Hand values: ORD->JFK carries 1000 pax -> 1000/(150*0.8) = 8.3333 flights at 1641.4 kg.
"""
from __future__ import annotations

import csv
import json
import pathlib
import sys

import pytest

_SRC = pathlib.Path(__file__).resolve().parent.parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import pipeline  # noqa: E402

_HDR = ("DEPARTURES_PERFORMED,SEATS,PASSENGERS,DISTANCE,AIR_TIME,UNIQUE_CARRIER,"
        "ORIGIN,DEST,AIRCRAFT_TYPE,AIRCRAFT_CONFIG,YEAR,MONTH\n")
_SEGS = [("BOS", "ORD"), ("ORD", "BOS"), ("JFK", "ORD"), ("ORD", "ATL")]
_DEMAND = [("BOS", "JFK", 1000.0), ("ATL", "BOS", 500.0), ("ORD", "HNL", 200.0)]


def _perf(code, nm):
    return {"fuel_kg": 1000.0 + nm, "nox_kg": 10.0}


def _run(tmp_path, name="o", **kw):
    d = tmp_path / "d.csv"
    d.write_text("origin,destination,passengers\n" + "".join(f"{o},{x},{p}\n" for o, x, p in _DEMAND))
    t = tmp_path / "t.csv"
    t.write_text(_HDR + "".join(f"20.0,3000,2400,1000.0,120.0,UA,{o},{x},614,1,2019,1\n" for o, x in _SEGS))
    out = tmp_path / name
    out.mkdir()
    kw.setdefault("p2p_rule", "observed")
    rc = pipeline.run_pipeline(str(d), ["ORD"], [str(t)], str(out), _perf, species=None, **kw)
    return rc, out


def _rows(out):
    with open(out / "segments.csv", newline="") as f:
        return {(r["structure"], r["origin"], r["dest"]): r for r in csv.DictReader(f)}


def test_default_fills_unflown_legs_with_origin_band_then_fallback_and_lists_unpriced(tmp_path):
    rc, out = _run(tmp_path)
    assert rc == 0
    rows = _rows(out)
    jfk = rows[("hub_spoke", "ORD", "JFK")]
    assert jfk["mix_source"] == "origin_band"
    flights = 1000.0 / (150 * 0.8)
    assert float(jfk["flights"]) == pytest.approx(flights, rel=1e-12)
    assert float(jfk["fuel_kg"]) == pytest.approx(flights * (1000 + 641.4), rel=1e-3)
    atl = rows[("hub_spoke", "ATL", "ORD")]
    assert atl["mix_source"] == "fallback"
    assert float(atl["fuel_kg"]) == pytest.approx(500.0 / 120.0 * (1000 + 527.2), rel=1e-3)
    assert rows[("hub_spoke", "BOS", "ORD")]["mix_source"] == "t100"
    assert ("hub_spoke", "ORD", "HNL") not in rows        # unpriced leg is not a zero-fuel row
    cov = json.loads((out / "coverage.json").read_text())
    legs = cov["legs"]["hub_spoke"]
    assert legs["unpriced_segments"] == [["ORD", "HNL"]]
    # passenger-legs: BOS->ORD 1000 + ORD->JFK 1000 + ATL->ORD 500 + ORD->BOS 500 + ORD->HNL 200
    assert legs["by_mix_source"]["unpriced"]["passenger_legs"] == pytest.approx(200.0)
    assert legs["by_mix_source"]["t100"]["passenger_legs"] == pytest.approx(1000 + 500)
    assert legs["by_mix_source"]["origin_band"]["passenger_legs"] == pytest.approx(1000.0)
    assert legs["by_mix_source"]["fallback"]["passenger_legs"] == pytest.approx(500.0)
    assert legs["unpriced_leg_share"] == pytest.approx(200.0 / 3200.0)
    tot = json.loads((out / "pipeline_totals.json").read_text())["hub_spoke"]
    assert tot["missing_segment_passengers"] == pytest.approx(200.0)


def test_t100_mode_is_legacy_no_new_column_and_filled_minus_legacy_is_the_filled_legs(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    _, leg = _run(tmp_path / "a", leg_mix="t100")
    _, fil = _run(tmp_path / "b")
    hdr = (leg / "segments.csv").read_text().splitlines()[0]
    assert hdr == "structure,origin,dest,passengers,flights,fuel_kg,nox_kg,unmapped_share"
    r_leg, r_fil = _rows(leg), _rows(fil)
    for k, r in r_leg.items():                     # legacy legs are identical in the filled run
        assert r_fil[k]["fuel_kg"] == r["fuel_kg"] and r_fil[k]["flights"] == r["flights"]
    extra = sum(float(r["fuel_kg"]) for k, r in r_fil.items() if k not in r_leg)
    t_leg = json.loads((leg / "pipeline_totals.json").read_text())
    t_fil = json.loads((fil / "pipeline_totals.json").read_text())
    for s in ("p2p", "hub_spoke"):
        assert t_fil[s]["fuel_kg"] >= t_leg[s]["fuel_kg"]
    assert (t_fil["hub_spoke"]["fuel_kg"] - t_leg["hub_spoke"]["fuel_kg"]) == pytest.approx(
        sum(float(r["fuel_kg"]) for k, r in r_fil.items() if k[0] == "hub_spoke" and k not in r_leg), rel=1e-12)
    assert extra > 0.0
    assert t_fil["hub_spoke"]["passengers"] == t_leg["hub_spoke"]["passengers"] == 1700.0


def test_filling_never_changes_passengers_or_routes(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    _, a = _run(tmp_path / "a", leg_mix="t100")
    _, b = _run(tmp_path / "b")
    for s in ("p2p", "hub_spoke"):
        ta = json.loads((a / "pipeline_totals.json").read_text())[s]
        tb = json.loads((b / "pipeline_totals.json").read_text())[s]
        assert ta["passengers"] == tb["passengers"] and ta["passenger_legs"] == tb["passenger_legs"]


def test_adr0009_p2p_nonstop_on_unflown_segment_is_labelled_origin_band(tmp_path):
    from p2p_rule import P2PParams
    d = tmp_path / "d.csv"
    d.write_text("origin,destination,passengers\nBOS,ATL,300\nATL,BOS,500\n")
    t = tmp_path / "t.csv"
    t.write_text(_HDR + "".join(f"20.0,3000,2400,1000.0,120.0,UA,{o},{x},614,1,2019,1\n" for o, x in _SEGS))
    out = tmp_path / "o"
    out.mkdir()
    rc = pipeline.run_pipeline(str(d), ["ORD"], [str(t)], str(out), _perf, species=None,
                               p2p_rule="adr0009", p2p_params=P2PParams(floor_pax_per_day=0.0))
    assert rc == 0
    rows = _rows(out)
    # BOS->ATL (~800 nm, band 750-1000): BOS flies BOS->ORD (751) there -> nonstop 'origin_band'.
    assert rows[("p2p", "BOS", "ATL")]["mix_source"] == "origin_band"
    assert rows[("hub_spoke", "BOS", "ORD")]["mix_source"] == "t100"
    # ATL->BOS: ATL flies nothing -> no origin mix -> connecting via ORD; its ATL->ORD leg is
    # not flown and is filled from the network band pool.
    assert ("p2p", "ATL", "BOS") not in rows
    assert rows[("p2p", "ATL", "ORD")]["mix_source"] == "fallback"


def test_bad_leg_mix_value_rejected(tmp_path):
    rc, out = _run(tmp_path, leg_mix="nope")
    assert rc == 2 and list(out.iterdir()) == []


def test_cli_exposes_leg_mix_and_default_is_fill(tmp_path):
    import unittest.mock as mock
    import cli
    import perf_cache
    d = tmp_path / "d.csv"
    d.write_text("origin,destination,passengers\n" + "".join(f"{o},{x},{p}\n" for o, x, p in _DEMAND))
    t = tmp_path / "t.csv"
    t.write_text(_HDR + "".join(f"20.0,3000,2400,1000.0,120.0,UA,{o},{x},614,1,2019,1\n" for o, x in _SEGS))
    modes = {}
    for mode in ("default", "t100"):
        out = tmp_path / mode
        out.mkdir()
        extra = [] if mode == "default" else ["--leg-mix", "t100"]
        with mock.patch.object(perf_cache, "CachedPerf", lambda **kw: _perf):
            rc = cli.main_pipeline(["--demand", str(d), "--hubs", "ORD", "--t100", str(t),
                                    "--out", str(out), "--species", "none"] + extra)
        assert rc == 0
        modes[mode] = json.loads((out / "manifest.json").read_text())
    assert modes["default"]["parameters"]["leg_mix"] == "fill"
    assert "leg_mix" not in modes["t100"]["parameters"]


def test_exclude_fallback_leaves_the_network_band_leg_unpriced_and_listed(tmp_path):
    # ATL flies nothing, so ATL->ORD was priced from the network band pool ('fallback').  With
    # leg_mix_fallback='exclude' it is unpriced (like ORD->HNL), listed, and its passengers stay in the totals.
    rc, out = _run(tmp_path, leg_mix_fallback="exclude")
    assert rc == 0
    rows = _rows(out)
    assert ("hub_spoke", "ATL", "ORD") not in rows
    assert rows[("hub_spoke", "ORD", "JFK")]["mix_source"] == "origin_band"      # origin tier untouched
    legs = json.loads((out / "coverage.json").read_text())["legs"]["hub_spoke"]
    assert sorted(legs["unpriced_segments"]) == [["ATL", "ORD"], ["ORD", "HNL"]]
    assert legs["by_mix_source"]["unpriced"]["passenger_legs"] == pytest.approx(700.0)
    assert legs["by_mix_source"]["fallback"]["passenger_legs"] == pytest.approx(0.0)
    tot = json.loads((out / "pipeline_totals.json").read_text())["hub_spoke"]
    assert tot["passengers"] == 1700.0 and tot["missing_segment_passengers"] == pytest.approx(700.0)


def test_default_fallback_is_network_and_bad_value_rejected(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    _, a = _run(tmp_path / "a")
    _, b = _run(tmp_path / "b", leg_mix_fallback="network")
    assert (a / "segments.csv").read_bytes() == (b / "segments.csv").read_bytes()
    rc, _ = _run(tmp_path, name="c", leg_mix_fallback="nope")
    assert rc == 2
