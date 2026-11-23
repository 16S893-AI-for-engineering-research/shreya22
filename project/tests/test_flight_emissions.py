"""
Tests for src/flight_emissions.py (NW-40): per-species, per-phase flight emissions.

Contract
--------
* Species: NOx, HC, CO, nvPM, SO2, SO4 (adjoint list pending, NW-41; the registry
  must make adding one a single register_species() call).
* Phases: LTO = rows at or below LTO_CEILING_FT (3000 ft, ICAO LTO ceiling, the
  trajectory starts at the surface so MSL == AGL); CCD = climb/cruise/descent
  above it.  Left-Riemann integration over the time step, as flight_fuel_nox does.
* Units: result masses are kg; EIs are g/kg fuel; rates g/s.  Hand-calculated
  expected values use no code under test.
"""
from __future__ import annotations

import math

import numpy as np
import pytest

import flight_emissions as fe
from openap_perf import flight_fuel_nox


# ── synthetic state: 6 rows, dt = 10 s, constant total fuel flow 1.0 kg/s ──────
#   alt (ft)  0  1000  2999  3000  3001  35000      (left-Riemann: row i covers t_i..t_i+1)
#   Intervals 0..4 are used (the last row only closes the final interval):
#   interval 0 (alt 0)    LTO ; 1 (1000) LTO ; 2 (2999) LTO ; 3 (3000) LTO (<=) ; 4 (3001) CCD
_T = np.array([0.0, 10.0, 20.0, 30.0, 40.0, 50.0])
_ALT = np.array([0.0, 1000.0, 2999.0, 3000.0, 3001.0, 35000.0])
_TAS = np.array([1.0, 150.0, 200.0, 220.0, 250.0, 450.0])
_FF = np.ones(6)  # kg/s


def test_phase_split_fuel_hand_calc_and_boundary_inclusive():
    """Golden, exact: fuel LTO = 4 intervals x 10 s x 1 kg/s = 40 kg; CCD = 10 kg.
    The row at exactly 3000 ft belongs to LTO ('<= ceiling').  Catches an
    off-by-one in the boundary or the ceiling being applied in metres."""
    out = fe.integrate_species("a320", _T, _TAS, _ALT, _FF, species=("SO2",))
    assert out["fuel_kg"]["LTO"] == pytest.approx(40.0, rel=1e-12)
    assert out["fuel_kg"]["CCD"] == pytest.approx(10.0, rel=1e-12)


def test_so2_so4_hand_calc_units_kg():
    """Golden, rel 1e-12: SO2 EI 1.176 g/kg, SO4 0.036 g/kg (600 ppm, 2 %).
    SO2_LTO = 40 kg x 1.176 g/kg / 1000 = 0.04704 kg ; CCD = 10 x 1.176/1000 = 0.01176 kg.
    Catches a missing /1000 (g->kg)."""
    out = fe.integrate_species("a320", _T, _TAS, _ALT, _FF, species=("SO2", "SO4"))
    assert out["species_kg"]["SO2"]["LTO"] == pytest.approx(0.04704, rel=1e-12)
    assert out["species_kg"]["SO2"]["CCD"] == pytest.approx(0.01176, rel=1e-12)
    assert out["species_kg"]["SO4"]["LTO"] == pytest.approx(40 * 0.036 / 1000, rel=1e-12)


def test_sulfur_scales_linearly_with_fuel_sulfur_assumption():
    """Metamorphic, rel 1e-12: doubling fuel-sulfur ppm doubles SO2+SO4 (at fixed s6),
    and leaves NOx/CO/HC/nvPM untouched."""
    a = fe.integrate_species("a320", _T, _TAS, _ALT, _FF, fuel_sulfur_ppm=300.0)
    b = fe.integrate_species("a320", _T, _TAS, _ALT, _FF, fuel_sulfur_ppm=600.0)
    for sp in ("SO2", "SO4"):
        for ph in ("LTO", "CCD"):
            assert b["species_kg"][sp][ph] == pytest.approx(2 * a["species_kg"][sp][ph], rel=1e-12)
    for sp in ("NOx", "HC", "CO", "nvPM"):
        assert b["species_kg"][sp] == a["species_kg"][sp]


def test_default_species_list_and_phase_keys():
    """Structural: default species and phase keys the downstream gridder will rely on."""
    assert fe.DEFAULT_SPECIES == ("NOx", "HC", "CO", "nvPM", "SO2", "SO4")
    assert fe.PHASES == ("LTO", "CCD")
    out = fe.integrate_species("a320", _T, _TAS, _ALT, _FF)
    assert set(out["species_kg"]) == set(fe.DEFAULT_SPECIES)
    for sp in fe.DEFAULT_SPECIES:
        assert set(out["species_kg"][sp]) == {"LTO", "CCD"}


def test_all_masses_finite_nonnegative():
    """Property: no negative or non-finite species mass."""
    out = fe.integrate_species("a320", _T, _TAS, _ALT, _FF)
    for sp, ph in out["species_kg"].items():
        for v in ph.values():
            assert math.isfinite(v) and v >= 0.0, (sp, ph)


def test_nvpm_between_certified_extremes():
    """Independent bound, exact inequality: for CFM56-5B4 the nvPM EI is a
    clamped interpolation of the four certified EIs (1.18..71.7 mg/kg, read from
    the EEDB xlsx), so total nvPM is within [1.18e-6, 71.7e-6] x total fuel (kg/kg).
    Catches mg vs g (x1000) and wrong flow correction blowing EI out of range."""
    out = fe.integrate_species("a320", _T, _TAS, _ALT, _FF, species=("nvPM",))
    fuel = out["fuel_kg"]["LTO"] + out["fuel_kg"]["CCD"]
    nv = out["species_kg"]["nvPM"]["LTO"] + out["species_kg"]["nvPM"]["CCD"]
    assert 1.18e-6 * fuel <= nv <= 71.7e-6 * fuel


def test_unknown_species_rejected_not_silent():
    with pytest.raises(ValueError, match="unknown species"):
        fe.integrate_species("a320", _T, _TAS, _ALT, _FF, species=("NH3",))


def test_register_species_is_the_only_step_to_add_one():
    """Extensibility (NW-41 may add species): one register_species call adds a
    species with hand-calculable result; unregister restores the registry."""
    fe.register_species("TESTSPEC", lambda ctx: 2.0 * ctx.ffac, basis="test", source="test")
    try:
        out = fe.integrate_species("a320", _T, _TAS, _ALT, _FF, species=("TESTSPEC",))
        # rate = 2 g per kg fuel -> LTO 40 kg fuel -> 80 g = 0.08 kg
        assert out["species_kg"]["TESTSPEC"]["LTO"] == pytest.approx(0.08, rel=1e-12)
    finally:
        fe.unregister_species("TESTSPEC")
    assert "TESTSPEC" not in fe.SPECIES


def test_shape_mismatch_rejected():
    with pytest.raises(ValueError):
        fe.integrate_species("a320", _T[:-1], _TAS, _ALT, _FF)


def test_parity_with_flight_fuel_nox_totals():
    """Parity, rel 1e-9: LTO+CCD fuel and NOx must equal flight_fuel_nox's totals
    (same trajectory, same left-Riemann sum).  Guards the duplicated integration
    against drift; also pins that the NOx unit is kg."""
    for ac, d in (("a320", 500.0), ("b738", 1500.0), ("e170", 250.0)):
        ref = flight_fuel_nox(ac, d)
        got = fe.flight_species(ac, d)
        fuel = got["fuel_kg"]["LTO"] + got["fuel_kg"]["CCD"]
        nox = got["species_kg"]["NOx"]["LTO"] + got["species_kg"]["NOx"]["CCD"]
        assert fuel == pytest.approx(ref["fuel_kg"], rel=1e-9), (ac, d)
        assert nox == pytest.approx(ref["nox_kg"], rel=1e-9), (ac, d)


def test_lto_share_plausible_and_ccd_grows_with_distance():
    """Property: LTO emissions barely depend on stage length (same climb/descent
    below 3000 ft) while CCD grows with it.  Tolerance: LTO within 5 %."""
    short = fe.flight_species("a320", 300.0)
    long_ = fe.flight_species("a320", 1500.0)
    assert long_["fuel_kg"]["CCD"] > 2.0 * short["fuel_kg"]["CCD"]
    assert long_["fuel_kg"]["LTO"] == pytest.approx(short["fuel_kg"]["LTO"], rel=0.05)
    for sp in fe.DEFAULT_SPECIES:
        assert long_["species_kg"][sp]["LTO"] == pytest.approx(short["species_kg"][sp]["LTO"], rel=0.05), sp


def test_every_fleet_aircraft_resolves_an_engine_record():
    """Structural: all aircraft in BTS_TO_OPENAP integrate without a missing-engine error."""
    from fleet import BTS_TO_OPENAP
    for ac in sorted({v for v in BTS_TO_OPENAP.values() if v}):
        fe.engine_record_for(ac)


def test_species_basis_documented_for_every_registered_species():
    """Structural: each species carries a mass-basis string and a source string."""
    for name, sp in fe.SPECIES.items():
        assert sp.basis and sp.source, name
