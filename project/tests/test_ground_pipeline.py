"""
NW-55: ground (taxi/idle + APU) emissions as a separate GND phase in the pipeline outputs.

World: one OD BOS->ORD, 100 pax; T-100 10 deps, 150 seats/dep, LF 0.8 => flights = 100/(150*.8) = 5/6
in both structures (p2p_rule 'all'; hub ORD, direct route, one segment BOS->ORD each).
Fake ground (per movement): dep at BOS: fuel 60 (taxi 40 + APU 20), NOx 0.6;
                            arr at ORD: fuel 30 (taxi 10 + APU 20), NOx 0.3;
so per structure: GND fuel at BOS = 5/6*60 = 50, at ORD = 5/6*30 = 25, NOx 0.5 / 0.25.

Mistakes each test should catch
-------------------------------
  A. ground added into LTO/CCD/fuel_kg (flight numbers must be unchanged: AC 4),
  B. GND missing from segments.csv / segment_species.csv / totals / manifest,
  C. ground placed at the wrong airport (dep -> origin, arr -> destination),
  D. totals not additive (segments vs airports vs totals),
  E. legacy outputs changed when ground is off (default),
  F. parameters / provenance not recorded.
"""
from __future__ import annotations

import csv
import json
import math
import pathlib
import sys

import pytest

_SRC = pathlib.Path(__file__).resolve().parent.parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import flight_emissions as fe  # noqa: E402
import pipeline  # noqa: E402

NAMES = tuple(fe.SPECIES)                       # NOx HC CO nvPM SO2 SO4
FLIGHTS = 100.0 / (150.0 * 0.8)
_HDR = ("DEPARTURES_PERFORMED,SEATS,PASSENGERS,DISTANCE,AIR_TIME,UNIQUE_CARRIER,"
        "ORIGIN,DEST,AIRCRAFT_TYPE,AIRCRAFT_CONFIG,YEAR,MONTH\n")


def _perf(code, d):
    if code == "000":
        return None
    sp = {n: {"LTO": (i + 1) * 1.0, "CCD": (i + 1) * 2.0} for i, n in enumerate(NAMES)}
    return {"fuel_kg": 1000.0, "nox_kg": sp["NOx"]["LTO"] + sp["NOx"]["CCD"],
            "fuel_phase_kg": {"LTO": 100.0, "CCD": 900.0}, "species_kg": sp}


class FakeGround:
    species = NAMES

    def config(self):
        return {"params": {"fake": True}, "species": list(NAMES)}

    def taxi_minutes(self, airport, kind):
        return (10.0, "bts_otp") if airport == "BOS" else (7.0, "icao_default")

    def __call__(self, code, airport, kind):
        if code == "000":
            return None
        f, taxi, apu = (60.0, 40.0, 20.0) if kind == "dep" else (30.0, 10.0, 20.0)
        k = f / 100.0
        sp = {n: k * (i + 1) for i, n in enumerate(NAMES)}                  # NOx 0.6 / 0.3 ...
        tx = {n: 0.5 * k * (i + 1) for i, n in enumerate(NAMES)}
        ap = {n: 0.5 * k * (i + 1) for i, n in enumerate(NAMES)}
        return {"fuel_kg": f, "species_kg": sp,
                "taxi": {"fuel_kg": taxi, "species_kg": tx}, "apu": {"fuel_kg": apu, "species_kg": ap}}


def _run(tmp_path, name="out", **kw):
    d = tmp_path / "d.csv"
    d.write_text("origin,destination,passengers\nBOS,ORD,100.0\n")
    t = tmp_path / "t.csv"
    t.write_text(_HDR + "10.0,1500.0,1200.0,867.0,120.0,UA,BOS,ORD,614,1,2019,1\n"
                        "10.0,1500.0,1200.0,867.0,120.0,UA,ORD,BOS,614,1,2019,1\n")
    out = tmp_path / name
    out.mkdir()
    kw.setdefault("leg_mix", "t100")
    rc = pipeline.run_pipeline(str(d), ["ORD"], [str(t)], str(out), _perf, p2p_rule="all",
                               species=NAMES, **kw)
    return rc, out


def _rows(path):
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def test_default_is_legacy_no_ground_files_or_columns(tmp_path):
    (tmp_path / "a").mkdir()
    rc, out = _run(tmp_path)
    assert rc == 0
    assert not (out / "airport_ground.csv").exists()
    assert not any("gnd" in c.lower() for c in (out / "segments.csv").read_text().splitlines()[0].split(","))
    tot = json.loads((out / "pipeline_totals.json").read_text())
    assert "ground" not in tot["p2p"] and "ground" not in tot
    assert "ground" not in json.loads((out / "manifest.json").read_text())


def test_flight_numbers_identical_with_ground_on_and_off_ac4(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    _, off = _run(tmp_path / "a")
    _, on = _run(tmp_path / "b", ground=FakeGround())
    t_off = json.loads((off / "pipeline_totals.json").read_text())
    t_on = json.loads((on / "pipeline_totals.json").read_text())
    for s in ("p2p", "hub_spoke"):
        for k, v in t_off[s].items():
            assert t_on[s][k] == v, (s, k)             # every pre-existing total unchanged
    off_seg, on_seg = _rows(off / "segments.csv"), _rows(on / "segments.csv")
    assert len(off_seg) == len(on_seg)
    for a, b in zip(off_seg, on_seg):
        for k, v in a.items():
            assert b[k] == v, k
    assert (off / "segment_species.csv").read_text() == \
        "".join(l for l in (on / "segment_species.csv").read_text().splitlines(True)
                if ",GND," not in l)


def test_segments_csv_has_gnd_columns_last_and_hand_values(tmp_path):
    rc, out = _run(tmp_path, ground=FakeGround())
    assert rc == 0
    hdr = (out / "segments.csv").read_text().splitlines()[0].split(",")
    gcols = ["fuel_gnd_kg"] + [f"{n}_gnd_kg" for n in NAMES]
    assert hdr[-len(gcols):] == gcols
    for r in _rows(out / "segments.csv"):
        assert math.isclose(float(r["fuel_gnd_kg"]), FLIGHTS * (60.0 + 30.0), rel_tol=1e-12)
        assert math.isclose(float(r["NOx_gnd_kg"]), FLIGHTS * (0.6 + 0.3), rel_tol=1e-12)
        assert math.isclose(float(r["SO4_gnd_kg"]), FLIGHTS * 6 * (0.6 + 0.3), rel_tol=1e-12)


def test_segment_species_long_format_has_gnd_phase_at_origin_and_destination(tmp_path):
    rc, out = _run(tmp_path, ground=FakeGround())
    rows = [r for r in _rows(out / "segment_species.csv") if r["phase"] == "GND"]
    assert rows and {r["phase"] for r in _rows(out / "segment_species.csv")} == {"LTO", "CCD", "GND"}
    p2p_nox = [r for r in rows if r["structure"] == "p2p" and r["species"] == "NOx"]
    assert len(p2p_nox) == 1 and math.isclose(float(p2p_nox[0]["kg"]), FLIGHTS * 0.9, rel_tol=1e-12)


def test_airport_ground_csv_places_departure_side_at_origin_and_arrival_side_at_destination(tmp_path):
    rc, out = _run(tmp_path, ground=FakeGround())
    rows = _rows(out / "airport_ground.csv")
    by = {(r["structure"], r["airport"]): r for r in rows}
    for s in ("p2p", "hub_spoke"):
        bos, ord_ = by[(s, "BOS")], by[(s, "ORD")]
        assert math.isclose(float(bos["fuel_kg"]), FLIGHTS * 60.0, rel_tol=1e-12)      # departures at BOS
        assert math.isclose(float(ord_["fuel_kg"]), FLIGHTS * 30.0, rel_tol=1e-12)     # arrivals at ORD
        assert math.isclose(float(bos["departures"]), FLIGHTS, rel_tol=1e-12) and float(bos["arrivals"]) == 0.0
        assert math.isclose(float(ord_["arrivals"]), FLIGHTS, rel_tol=1e-12) and float(ord_["departures"]) == 0.0
        assert math.isclose(float(bos["NOx_kg"]), FLIGHTS * 0.6, rel_tol=1e-12)
        assert math.isclose(float(bos["taxi_fuel_kg"]), FLIGHTS * 40.0, rel_tol=1e-12)
        assert math.isclose(float(bos["apu_fuel_kg"]), FLIGHTS * 20.0, rel_tol=1e-12)
        assert bos["taxi_source_dep"] == "bts_otp" and ord_["taxi_source_arr"] == "icao_default"


def test_totals_json_and_csv_report_ground_separately_and_additively_ac4(tmp_path):
    rc, out = _run(tmp_path, ground=FakeGround())
    tot = json.loads((out / "pipeline_totals.json").read_text())
    for s in ("p2p", "hub_spoke"):
        g = tot[s]["ground"]
        assert math.isclose(g["fuel_kg"], FLIGHTS * 90.0, rel_tol=1e-12)
        assert math.isclose(g["species_kg"]["NOx"], FLIGHTS * 0.9, rel_tol=1e-12)
        assert math.isclose(g["taxi"]["fuel_kg"] + g["apu"]["fuel_kg"], g["fuel_kg"], rel_tol=1e-12)
        # flight totals are NOT mixed with ground: total fuel is still LTO + CCD only
        assert math.isclose(tot[s]["fuel_kg"], FLIGHTS * 1000.0, rel_tol=1e-12)
        assert math.isclose(tot[s]["fuel_phase_kg"]["LTO"] + tot[s]["fuel_phase_kg"]["CCD"], tot[s]["fuel_kg"],
                            rel_tol=1e-12)
        # all-in = flight + ground, reported explicitly
        assert math.isclose(tot[s]["all_in"]["fuel_kg"], tot[s]["fuel_kg"] + g["fuel_kg"], rel_tol=1e-12)
        assert math.isclose(tot[s]["all_in"]["species_kg"]["NOx"],
                            sum(tot[s]["species_kg"]["NOx"].values()) + g["species_kg"]["NOx"], rel_tol=1e-12)
    csv_rows = _rows(out / "pipeline_totals.csv")
    m = {(r["structure"], r["metric"]): r for r in csv_rows}
    assert math.isclose(float(m[("p2p", "fuel_gnd_kg")]["value"]), FLIGHTS * 90.0, rel_tol=1e-12)
    assert ("p2p", "NOx_gnd_kg") in m and ("hub_spoke", "SO4_gnd_kg") in m
    assert m[("p2p", "fuel_gnd_kg")]["hub_over_p2p_ratio"] == repr(1.0)


def test_additivity_segments_airports_totals_all_equal(tmp_path):
    rc, out = _run(tmp_path, ground=FakeGround())
    tot = json.loads((out / "pipeline_totals.json").read_text())
    for s in ("p2p", "hub_spoke"):
        seg = math.fsum(float(r["fuel_gnd_kg"]) for r in _rows(out / "segments.csv") if r["structure"] == s)
        apt = math.fsum(float(r["fuel_kg"]) for r in _rows(out / "airport_ground.csv") if r["structure"] == s)
        assert math.isclose(seg, tot[s]["ground"]["fuel_kg"], rel_tol=1e-12)
        assert math.isclose(apt, tot[s]["ground"]["fuel_kg"], rel_tol=1e-12)
        for n in NAMES:
            a = math.fsum(float(r[f"{n}_gnd_kg"]) for r in _rows(out / "segments.csv") if r["structure"] == s)
            b = math.fsum(float(r[f"{n}_kg"]) for r in _rows(out / "airport_ground.csv") if r["structure"] == s)
            assert math.isclose(a, tot[s]["ground"]["species_kg"][n], rel_tol=1e-12)
            assert math.isclose(b, tot[s]["ground"]["species_kg"][n], rel_tol=1e-12)


def test_manifest_and_model_txt_record_ground_parameters_and_sources(tmp_path):
    rc, out = _run(tmp_path, ground=FakeGround())
    man = json.loads((out / "manifest.json").read_text())
    assert man["ground"]["params"] == {"fake": True}
    assert "airport_ground.csv" in man["outputs"]
    assert man["species"]["phases"]["GND"]
    assert "taxi" in man["species"]["phases"]["GND"].lower() and "apu" in man["species"]["phases"]["GND"].lower()
    assert not any("no taxi" in l.lower() for l in man["species"]["limitations"])
    txt = (out / "MODEL.txt").read_text()
    for needle in ("GND", "taxi", "APU", "Doc 9889", "On-Time Performance", "NW-55", "idle"):
        assert needle in txt, needle
    assert "No taxi/idle/APU phase is modelled" not in txt


def test_ground_without_species_run_is_refused_with_nothing_written(tmp_path):
    d = tmp_path / "d.csv"
    d.write_text("origin,destination,passengers\nBOS,ORD,100.0\n")
    t = tmp_path / "t.csv"
    t.write_text(_HDR + "10.0,1500.0,1200.0,867.0,120.0,UA,BOS,ORD,614,1,2019,1\n")
    out = tmp_path / "o"
    out.mkdir()
    rc = pipeline.run_pipeline(str(d), ["ORD"], [str(t)], str(out),
                               lambda c, x: {"fuel_kg": 1.0, "nox_kg": 1.0}, p2p_rule="all", ground=FakeGround())
    assert rc == 2 and list(out.iterdir()) == []


def test_unmapped_aircraft_get_no_ground_like_they_get_no_fuel(tmp_path):
    d = tmp_path / "d.csv"
    d.write_text("origin,destination,passengers\nBOS,ORD,100.0\n")
    t = tmp_path / "t.csv"
    t.write_text(_HDR + "10.0,1500.0,1200.0,867.0,120.0,UA,BOS,ORD,000,1,2019,1\n"
                        "10.0,1500.0,1200.0,867.0,120.0,UA,BOS,ORD,614,1,2019,1\n")
    out = tmp_path / "o"
    out.mkdir()
    rc = pipeline.run_pipeline(str(d), ["ORD"], [str(t)], str(out), _perf, p2p_rule="all", species=NAMES,
                               leg_mix="t100", ground=FakeGround())
    assert rc == 0
    tot = json.loads((out / "pipeline_totals.json").read_text())["p2p"]
    # 50 % of departures are unmapped: flights 5/6, half of them carry fuel and ground
    assert math.isclose(tot["ground"]["fuel_kg"], FLIGHTS * 0.5 * 90.0, rel_tol=1e-12)
    assert math.isclose(tot["fuel_kg"], FLIGHTS * 0.5 * 1000.0, rel_tol=1e-12)


# ───────────────────────────── CLI ─────────────────────────────────────────────────────
def _cli(monkeypatch, tmp_path, *args):
    import cli
    got = {}
    monkeypatch.setattr(pipeline, "run_pipeline", lambda **kw: got.update(kw) or 0)
    rc = cli.main_pipeline(["--demand", "d.csv", "--hubs", "ORD", "--t100", "t.csv", "--out", str(tmp_path)]
                           + list(args))
    return rc, got


def test_cli_ground_auto_is_on_for_species_runs_and_off_for_species_none(monkeypatch, tmp_path):
    rc, got = _cli(monkeypatch, tmp_path)
    assert rc == 0 and got["ground"] is not None
    assert tuple(got["ground"].species) == tuple(fe.SPECIES)
    assert got["ground"].params.apu is True and got["ground"].params.taxi_source == "bts"
    rc, got = _cli(monkeypatch, tmp_path, "--species", "none")
    assert rc == 0 and got["ground"] is None


def test_cli_ground_flags_reach_the_model(monkeypatch, tmp_path):
    rc, got = _cli(monkeypatch, tmp_path, "--species", "NOx,HC", "--taxi-source", "icao", "--taxi-min-obs", "5",
                   "--taxi-engine-fraction", "0.5", "--apu", "off", "--apu-vintage", "newer",
                   "--unmapped-treatment", "exclude")
    p = got["ground"].params
    assert (p.taxi_source, p.min_taxi_obs, p.taxi_engine_fraction, p.apu, p.apu_vintage) == \
        ("icao", 5, 0.5, False, "newer")
    assert tuple(got["ground"].species) == ("NOx", "HC") and got["ground"].treatment == "exclude"


def test_cli_ground_off_and_on_without_species(monkeypatch, tmp_path, capsys):
    rc, got = _cli(monkeypatch, tmp_path, "--ground", "off")
    assert rc == 0 and got["ground"] is None
    rc, got = _cli(monkeypatch, tmp_path, "--ground", "on", "--species", "none")
    assert rc == 2 and "species run" in capsys.readouterr().err


def test_cli_bad_ground_parameter_exits_2(monkeypatch, tmp_path, capsys):
    rc, got = _cli(monkeypatch, tmp_path, "--taxi-engine-fraction", "1.5")
    assert rc == 2 and "taxi_engine_fraction" in capsys.readouterr().err


def test_ground_perf_resolves_bts_codes_like_flight_perf_and_returns_none_for_unmapped():
    import ground_emissions as G
    gp = G.GroundPerf(("NOx", "HC", "CO", "nvPM", "SO2", "SO4"), treatment="size_class")
    assert gp("614", "ORD", "dep")["fuel_kg"] > 0               # 614 -> b738
    assert gp("614", "ORD", "dep") is gp("614", "ORD", "dep")   # memoised
    assert gp("999", "ORD", "dep") is None                       # code absent from every table
    ex = G.GroundPerf(("NOx",), treatment="exclude")
    assert ex("010", "ORD", "dep") is None                       # fallback-only code under 'exclude'
    assert G.GroundPerf(("NOx",), treatment="size_class")("010", "ORD", "dep") is not None


def test_cli_species_without_an_apu_rule_is_refused_not_silently_dropped(monkeypatch, tmp_path, capsys):
    fe.register_species("TESTSPEC", lambda c: c.ffac, basis="b", source="s")
    try:
        rc, got = _cli(monkeypatch, tmp_path)
        err = capsys.readouterr().err
        assert rc == 2 and "APU" in err and "TESTSPEC" in err
        rc, got = _cli(monkeypatch, tmp_path, "--apu", "off")           # taxi only: registry rate function applies
        assert rc == 0 and "TESTSPEC" in got["ground"].species
    finally:
        fe.unregister_species("TESTSPEC")


def test_non_additive_ground_is_refused_with_exit_3_nothing_written(tmp_path):
    """A ground function whose totals disagree with the per-segment sums (a bug in a custom
    callable's bookkeeping) cannot slip through: segments, airports and totals must agree."""
    import network_perf as npf
    real = npf.network_perf

    def tampered(*a, **k):
        r = real(*a, **k)
        if "total_ground" in r:
            r["total_ground"]["fuel_kg"] *= 1.01
        return r
    import unittest.mock as mock
    with mock.patch.object(pipeline, "network_perf", tampered):
        rc, out = _run(tmp_path, ground=FakeGround())
    assert rc == 3 and list(out.iterdir()) == []
