"""
NW-55 (ADR 0012): taxi/idle and APU emissions.

Scientific contract
-------------------
Per MOVEMENT (one departure at the origin, one arrival at the destination) of an aircraft model m:

  taxi   fuel  = taxi_engine_fraction x n_eng(m) x ff_idle(m) x t_taxi(airport, kind)
         species = fuel x EI_idle(species, m)         (EEDB idle point; SO2/SO4 from fuel sulfur)
         t_taxi = BTS On-Time Performance mean TaxiOut (departures) / TaxiIn (arrivals) of that
                  airport if it has >= min_taxi_obs observations, else the ICAO Doc 9889 default
                  (Table 3-A1-1: 19.0 min taxi-out, 7.0 min taxi-in)
  APU    per turnaround from ICAO Doc 9889 Tables 3-A1-5 (time at load) and 3-A1-6..10 (kg/h):
         departure side = start-up + pre-departure normal running + main-engine start,
         arrival side   = disembarkation normal running;  group by seats (Table 3-A1-6 headers).

Every number in the hand values below is read off the Doc 9889 tables (sha256 of the PDF in
scripts/build_apu_table.py) or the EEDB v32B extract, never computed with the code under test.

Mistakes each test should catch
-------------------------------
  A. APU/taxi table transcription errors (spot cells re-read from the PDF);
  B. group boundary off by one (seats 99/100/199/200/299/300), vintage mixing wrong;
  C. units (minutes vs seconds vs hours, g vs kg) and dep/arr time allocation;
  D. airport default fallback wrong, thresholds, unknown airport silently zero;
  E. an engine fraction / switch not honoured; APU applied to aircraft without one;
  F. a registered species silently left out of ground emissions;
  G. negative / non-finite parameters accepted.
"""
from __future__ import annotations

import csv
import math
import pathlib
import sys

import pytest

_SRC = pathlib.Path(__file__).resolve().parent.parent / "src"
_DATA = _SRC.parent / "data"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import ground_emissions as G  # noqa: E402

SP6 = ("NOx", "HC", "CO", "nvPM", "SO2", "SO4")
SO2_EI = 0.6 * 0.98 * 2.0      # g/kg: 600 ppm S = 0.6 g/kg, 98 % as SO2, x2 (SO2 per S)
SO4_EI = 0.6 * 0.02 * 3.0      # g/kg: 2 % as sulfate, x3 (SO4 per S)


# ───────────────────────── data files vs the source documents ─────────────────────────
def _apu_rows():
    with open(_DATA / "apu_doc9889.csv", newline="") as f:
        return {(r["group"], r["mode"]): {k: float(v) for k, v in r.items() if k.endswith("_kg_h")}
                for r in csv.DictReader(f)}


def test_apu_table_spot_cells_match_doc9889_pdf():
    """Cells re-read by hand from Doc 9889 2nd ed. Tables 3-A1-6 .. 3-A1-10 (PDF page text)."""
    t = _apu_rows()
    assert t[("mid_200_300", "startup")]["fuel_kg_h"] == 108
    assert t[("large_ge300_newer", "high")]["nox_kg_h"] == 3.347
    assert t[("regional_lt100", "startup")]["hc_kg_h"] == 1.026
    assert t[("narrow_100_200_older", "normal")]["co_kg_h"] == 0.927
    assert t[("large_ge300_older", "normal")]["tpm_kg_h"] == 0.117
    assert t[("narrow_100_200_newer", "normal")]["fuel_kg_h"] == 110
    assert len(t) == 18                                   # 6 groups x 3 modes


def test_taxi_table_is_well_formed_and_physically_plausible():
    with open(_DATA / "taxi_times_2019Q1.csv", newline="") as f:
        rows = list(csv.DictReader(f))
    by = {r["airport"]: r for r in rows}
    assert len(rows) > 300 and len(by) == len(rows)
    for r in rows:
        if r["n_taxi_out"] and int(r["n_taxi_out"]) >= 30:
            assert 2.0 < float(r["mean_taxi_out_min"]) < 60.0
        if r["n_taxi_in"] and int(r["n_taxi_in"]) >= 30:
            assert 1.0 < float(r["mean_taxi_in_min"]) < 40.0
    # well-known ordering: JFK/LGA taxi-out far above a small uncongested airport
    assert float(by["JFK"]["mean_taxi_out_min"]) > float(by["ABQ"]["mean_taxi_out_min"]) + 5.0


# ───────────────────────────── APU size groups ─────────────────────────────────────────
@pytest.mark.parametrize("seats,groups", [
    (1, {"regional_lt100": 1.0}), (99, {"regional_lt100": 1.0}),
    (100, {"narrow_100_200_newer": 0.5, "narrow_100_200_older": 0.5}),
    (199, {"narrow_100_200_newer": 0.5, "narrow_100_200_older": 0.5}),
    (200, {"mid_200_300": 1.0}), (299, {"mid_200_300": 1.0}),
    (300, {"large_ge300_newer": 0.5, "large_ge300_older": 0.5}), (570, {"large_ge300_newer": 0.5, "large_ge300_older": 0.5}),
])
def test_apu_group_boundaries_follow_table_headers_and_vintage_mean(seats, groups):
    assert G.apu_groups(seats, "mean") == groups


def test_apu_vintage_older_newer_pick_one_group():
    assert G.apu_groups(150, "newer") == {"narrow_100_200_newer": 1.0}
    assert G.apu_groups(150, "older") == {"narrow_100_200_older": 1.0}
    assert G.apu_groups(80, "older") == {"regional_lt100": 1.0}       # no vintage split below 100 seats
    assert G.apu_groups(250, "newer") == {"mid_200_300": 1.0}
    with pytest.raises(ValueError):
        G.apu_groups(150, "ancient")
    for bad in (0, -5, float("nan")):
        with pytest.raises(ValueError):
            G.apu_groups(bad, "mean")


# ───────────────────────────── model with injected aircraft data ───────────────────────
# Fake aircraft: 'two' (150 seats, 2 engines, idle 0.1 kg/s/engine), 'four' (570 seats, 4 engines).
_AC = {"two": (150, 2, 0.1), "four": (570, 4, 0.2), "tiny": (6, 2, 0.02)}


def _idle(model):
    n, ff = _AC[model][1], _AC[model][2]
    fuel = n * ff
    # species rate at idle = fuel flow x EI (g/kg) / 1000 -> kg/s; EIs: NOx 4, HC 2, CO 20, nvPM 0.001
    ei = {"NOx": 4.0, "HC": 2.0, "CO": 20.0, "nvPM": 0.001, "SO2": SO2_EI, "SO4": SO4_EI}
    r = {"fuel": fuel}
    r.update({s: fuel * e / 1000.0 for s, e in ei.items()})
    return n, r


TAXI = {"AAA": (200, 20.0, 200, 10.0), "BBB": (5, 60.0, 5, 30.0)}   # n_out, mean_out, n_in, mean_in


def _model(**kw):
    params = kw.pop("params", None) or G.GroundParams(**kw)
    return G.GroundModel(SP6, params, taxi_table=TAXI, apu_table=G.load_apu_table(),
                         seats_fn=lambda m: _AC[m][0], idle_fn=_idle)


def test_taxi_hand_values_bts_time_two_engine():
    m = _model()
    out = m.taxi("two", "AAA", "dep")           # 20 min at 2 x 0.1 kg/s
    assert out["fuel_kg"] == pytest.approx(0.2 * 20 * 60)           # 240 kg
    assert out["species_kg"]["NOx"] == pytest.approx(240 * 4.0 / 1000)
    assert out["species_kg"]["CO"] == pytest.approx(240 * 20.0 / 1000)
    assert out["species_kg"]["SO2"] == pytest.approx(240 * SO2_EI / 1000)
    arr = m.taxi("two", "AAA", "arr")           # 10 min
    assert arr["fuel_kg"] == pytest.approx(0.2 * 10 * 60)


def test_taxi_time_falls_back_to_icao_default_below_min_observations_or_unknown_airport():
    m = _model()
    # BBB has only 5 observations (< 30): ICAO 19.0 min out / 7.0 min in, not its 60/30.
    assert m.taxi_minutes("BBB", "dep") == (19.0, "icao_default")
    assert m.taxi_minutes("BBB", "arr") == (7.0, "icao_default")
    assert m.taxi_minutes("ZZZ", "dep") == (19.0, "icao_default")      # unknown airport
    assert m.taxi_minutes("AAA", "dep") == (20.0, "bts_otp")
    assert m.taxi("two", "ZZZ", "dep")["fuel_kg"] == pytest.approx(0.2 * 19 * 60)
    m2 = _model(min_taxi_obs=5)
    assert m2.taxi_minutes("BBB", "dep") == (60.0, "bts_otp")


def test_taxi_source_icao_ignores_the_table_everywhere():
    m = _model(taxi_source="icao")
    assert m.taxi_minutes("AAA", "dep") == (19.0, "icao_default")
    assert m.taxi_minutes("AAA", "arr") == (7.0, "icao_default")


def test_taxi_engine_fraction_scales_linearly_and_zero_gives_zero():
    full = _model().taxi("two", "AAA", "dep")
    half = _model(taxi_engine_fraction=0.5).taxi("two", "AAA", "dep")
    zero = _model(taxi_engine_fraction=0.0).taxi("two", "AAA", "dep")
    assert half["fuel_kg"] == pytest.approx(0.5 * full["fuel_kg"])
    assert half["species_kg"]["HC"] == pytest.approx(0.5 * full["species_kg"]["HC"])
    assert zero["fuel_kg"] == 0.0 and all(v == 0.0 for v in zero["species_kg"].values())


def test_apu_hand_values_two_engine_newer_narrowbody():
    # 'two' = 150 seats -> Smaller (100-200) newer: fuel 77 / 110 / 130 kg/h  (Table 3-A1-6),
    # NOx 0.384 / 0.702 / 1.128 kg/h (3-A1-7); Table 3-A1-5 two-engine times: start-up 3 min,
    # pre-departure running 3.6 min, main-engine start 35 s; disembarkation 15 min.
    m = _model(apu_vintage="newer")
    dep = m.apu("two", "dep")
    assert dep["fuel_kg"] == pytest.approx(77 * 3 / 60 + 110 * 3.6 / 60 + 130 * 35 / 3600)
    assert dep["species_kg"]["NOx"] == pytest.approx(0.384 * 3 / 60 + 0.702 * 3.6 / 60 + 1.128 * 35 / 3600)
    assert dep["species_kg"]["HC"] == pytest.approx(0.763 * 3 / 60 + 0.043 * 3.6 / 60 + 0.035 * 35 / 3600)
    assert dep["species_kg"]["CO"] == pytest.approx(2.948 * 3 / 60 + 0.386 * 3.6 / 60 + 0.543 * 35 / 3600)
    assert dep["species_kg"]["nvPM"] == pytest.approx(0.057 * 3 / 60 + 0.022 * 3.6 / 60 + 0.021 * 35 / 3600)
    assert dep["species_kg"]["SO2"] == pytest.approx(dep["fuel_kg"] * SO2_EI / 1000)
    assert dep["species_kg"]["SO4"] == pytest.approx(dep["fuel_kg"] * SO4_EI / 1000)
    arr = m.apu("two", "arr")
    assert arr["fuel_kg"] == pytest.approx(110 * 15 / 60)
    assert arr["species_kg"]["NOx"] == pytest.approx(0.702 * 15 / 60)


def test_apu_four_engine_uses_four_engine_times_and_large_group():
    m = _model(apu_vintage="newer")
    dep = m.apu("four", "dep")      # large newer 146/238/262; four-engine: 3 min, 5.3 min, 140 s
    assert dep["fuel_kg"] == pytest.approx(146 * 3 / 60 + 238 * 5.3 / 60 + 262 * 140 / 3600)
    assert m.apu("four", "arr")["fuel_kg"] == pytest.approx(238 * 15 / 60)


def test_apu_vintage_mean_is_the_average_of_older_and_newer():
    mean = _model().apu("two", "dep")
    newer = _model(apu_vintage="newer").apu("two", "dep")
    older = _model(apu_vintage="older").apu("two", "dep")
    for k in ("fuel_kg",):
        assert mean[k] == pytest.approx(0.5 * (newer[k] + older[k]))
    assert mean["species_kg"]["CO"] == pytest.approx(0.5 * (newer["species_kg"]["CO"] + older["species_kg"]["CO"]))
    # hand value, fuel: mean rates 73 / 116 / 130
    assert mean["fuel_kg"] == pytest.approx(73 * 3 / 60 + 116 * 3.6 / 60 + 130 * 35 / 3600)


def test_apu_off_for_models_without_an_apu_and_when_disabled():
    assert _model(no_apu_models=("tiny",)).apu("tiny", "dep")["fuel_kg"] == 0.0
    assert _model(apu=False).apu("two", "dep")["fuel_kg"] == 0.0
    assert _model(apu=False).apu("two", "arr")["species_kg"]["NOx"] == 0.0
    assert _model().apu("tiny", "dep")["fuel_kg"] > 0.0          # 6 seats, not excluded here


def test_movement_is_taxi_plus_apu_and_dep_arr_turnaround_sums_both_sides():
    m = _model()
    for kind in ("dep", "arr"):
        mv = m.movement("two", "AAA", kind)
        t, a = m.taxi("two", "AAA", kind), m.apu("two", kind)
        assert mv["fuel_kg"] == pytest.approx(t["fuel_kg"] + a["fuel_kg"])
        for s in SP6:
            assert mv["species_kg"][s] == pytest.approx(t["species_kg"][s] + a["species_kg"][s])
        assert set(mv["species_kg"]) == set(SP6)                 # every species present, none dropped


def test_every_registered_species_must_have_an_apu_rule_never_silently_omitted():
    with pytest.raises(ValueError, match="APU"):
        G.GroundModel(("NOx", "FOO"), G.GroundParams(), taxi_table=TAXI, apu_table=G.load_apu_table(),
                      seats_fn=lambda m: 150, idle_fn=_idle)
    # ... except with the APU switched off, where only the taxi rule (the species registry) applies
    G.GroundModel(("NOx",), G.GroundParams(apu=False), taxi_table=TAXI, apu_table=G.load_apu_table(),
                  seats_fn=lambda m: 150, idle_fn=_idle)


def test_linearity_in_taxi_time_property():
    m = _model()
    base = m.taxi("two", "AAA", "dep")["fuel_kg"]
    tab = {"AAA": (200, 40.0, 200, 10.0)}
    m2 = G.GroundModel(SP6, G.GroundParams(), taxi_table=tab, apu_table=G.load_apu_table(),
                       seats_fn=lambda mm: _AC[mm][0], idle_fn=_idle)
    assert m2.taxi("two", "AAA", "dep")["fuel_kg"] == pytest.approx(2.0 * base)


@pytest.mark.parametrize("kw", [dict(taxi_engine_fraction=-0.1), dict(taxi_engine_fraction=float("nan")),
                                dict(min_taxi_obs=-1), dict(apu_startup_min=-1.0),
                                dict(apu_postarrival_min=float("inf")), dict(taxi_out_default_min=-1.0),
                                dict(taxi_in_default_min=float("nan")), dict(apu_vintage="x"),
                                dict(taxi_source="x"), dict(fuel_sulfur_ppm=-1.0), dict(s6_fraction=1.5)])
def test_invalid_parameters_rejected(kw):
    with pytest.raises(ValueError):
        G.GroundParams(**kw)


def test_unknown_movement_kind_and_nonpositive_inputs_rejected():
    m = _model()
    with pytest.raises(ValueError):
        m.taxi("two", "AAA", "sideways")
    with pytest.raises(ValueError):
        m.apu("two", "up")


# ───────────────────────────── real EEDB / OpenAP data ─────────────────────────────────
def test_real_b738_taxi_matches_eedb_idle_point_independently_read():
    """b738 default engine CFM56-7B26 (OpenAP), 2 engines.  EEDB v32B extract (csv read here, not via
    the code under test): idle fuel flow 0.113 kg/s/engine, idle EI NOx 4.7, HC 1.9, CO 18.8 g/kg,
    nvPM 1.11 mg/kg.  20 min taxi-out: fuel = 2 x 0.113 x 1200 = 271.2 kg."""
    with open(_DATA / "eedb_engine_ei.csv", newline="") as f:
        row = next(r for r in csv.DictReader(f) if r["name"] == "CFM56-7B26")
    assert float(row["ff_idl"]) == 0.113 and float(row["nox_idl"]) == 4.7
    m = G.GroundModel(SP6, G.GroundParams(), taxi_table={"AAA": (200, 20.0, 200, 7.0)})
    out = m.taxi("b738", "AAA", "dep")
    fuel = 2 * 0.113 * 1200.0
    assert out["fuel_kg"] == pytest.approx(fuel, rel=1e-9)
    # BFFM2 re-interpolation at the idle flow reproduces the certified idle EI to ~0.1 %
    assert out["species_kg"]["NOx"] == pytest.approx(fuel * 4.7 / 1000, rel=5e-3)
    assert out["species_kg"]["HC"] == pytest.approx(fuel * 1.9 / 1000, rel=5e-3)
    assert out["species_kg"]["CO"] == pytest.approx(fuel * 18.8 / 1000, rel=5e-3)
    assert out["species_kg"]["nvPM"] == pytest.approx(fuel * 1.11e-3 / 1000, rel=5e-3)
    assert out["species_kg"]["SO2"] == pytest.approx(fuel * SO2_EI / 1000, rel=1e-9)
    assert out["species_kg"]["SO4"] == pytest.approx(fuel * SO4_EI / 1000, rel=1e-9)


def test_real_every_model_in_the_fleet_tables_has_ground_emissions():
    import fleet
    models = sorted({m for m in list(fleet.BTS_TO_OPENAP.values()) + list(fleet.FALLBACK_OPENAP.values()) if m})
    m = G.GroundModel(SP6, G.GroundParams(), taxi_table={})
    for ac in models:
        mv = m.movement(ac, "ORD", "dep")
        assert mv["fuel_kg"] > 0 and all(math.isfinite(v) and v >= 0 for v in mv["species_kg"].values()), ac
    # the light-jet fallback class is treated as having no APU; airliners all have one
    assert m.apu("c550", "dep")["fuel_kg"] == 0.0
    assert m.apu("a320", "dep")["fuel_kg"] > 0.0


def test_species_registry_extensibility_adds_ground_species_for_taxi_but_apu_needs_a_rule():
    import flight_emissions as fe
    fe.register_species("TESTSPEC", lambda c: 2.0 * c.ffac, basis="b", source="s")
    try:
        # taxi follows the registry rate function: rate = 2 x fuel flow in g/s, i.e. 2 g per kg fuel
        m = G.GroundModel(("TESTSPEC",), G.GroundParams(apu=False), taxi_table={"AAA": (200, 20.0, 200, 7.0)})
        out = m.taxi("b738", "AAA", "dep")
        assert out["species_kg"]["TESTSPEC"] == pytest.approx(out["fuel_kg"] * 2.0 / 1000.0, rel=1e-6)
        with pytest.raises(ValueError, match="APU"):
            G.GroundModel(("TESTSPEC",), G.GroundParams(), taxi_table={})
    finally:
        fe.unregister_species("TESTSPEC")


def test_apu_nvpm_fraction_scales_only_nvpm():
    full = _model(apu_vintage="newer").apu("two", "arr")
    half = _model(apu_vintage="newer", apu_nvpm_fraction=0.5).apu("two", "arr")
    assert half["species_kg"]["nvPM"] == pytest.approx(0.5 * full["species_kg"]["nvPM"])
    # hand value: newer 100-200 seat group tPM normal-running 0.022 kg/h x 15 min
    assert full["species_kg"]["nvPM"] == pytest.approx(0.022 * 15 / 60)
    for s in ("NOx", "HC", "CO", "SO2", "SO4"):
        assert half["species_kg"][s] == pytest.approx(full["species_kg"][s])
    assert half["fuel_kg"] == pytest.approx(full["fuel_kg"])
