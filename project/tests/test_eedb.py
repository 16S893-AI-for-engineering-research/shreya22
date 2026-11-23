"""
Tests for src/eedb.py (NW-40) — open emission-index source layer.

Scientific contract (each test names the mistake it should catch)
------------------------------------------------------------------
* EI sources are the ICAO Aircraft Engine Emissions Databank (EEDB v32B, EASA
  xlsx), measured nvPM EImass (system-loss corrected, `EImass_SL`) where the
  databank has it, else the FOA3 smoke-number method; sulfur EIs from an
  explicit fuel-sulfur assumption.  Expected values below are hand-read from
  the EEDB xlsx / hand-calculated, never computed with the function under test.
* Units: EEDB nvPM is **mg/kg fuel**; module-level EIs are **g/kg fuel**.
  A mg/g mix-up (x1000 error) must fail loudly.
"""
from __future__ import annotations

import math

import pytest

import eedb

# ── pinned from the EEDB v32B xlsx, nvPM sheet, UID 01P08CM105 (CFM56-5B4/3) ──
#   EImass_SL (mg/kg) T/O, C/O, App, Idle = 71.7, 50.5, 2.26, 1.18
#   gaseous sheet UID 2CM014 (CFM56-5B4): SN T/O, C/O, App, Idle = 10, 11.7, 0, 0
#   fuel flow (kg/s) T/O, C/O, App, Idle   = 1.142, 0.939, 0.316, 0.102 (nvPM sheet)


def test_extract_pins_cfm56_5b4_nvpm_in_mg_per_kg():
    """Example/golden, exact: values hand-read from the EEDB xlsx.
    Catches a column shift (EImass vs EImass_SL) or a unit rescale."""
    rec = eedb.load_engine_table()["CFM56-5B4"]
    assert rec.nvpm_ei_mg_per_kg == pytest.approx((71.7, 50.5, 2.26, 1.18), rel=1e-12)
    assert rec.sn == pytest.approx((10.0, 11.7, 0.0, 0.0), rel=1e-12)
    assert rec.nvpm_source == "EEDB-measured"


def test_mode_order_is_to_co_app_idl():
    """Structural: the tuple order every EI/SN/fuel-flow vector uses."""
    assert eedb.MODES == ("T/O", "C/O", "App", "Idle")
    assert eedb.ICAO_AFR == {"T/O": 106.0, "C/O": 83.0, "App": 51.0, "Idle": 45.0}


def test_engine_without_nvpm_row_falls_back_to_foa3_and_says_so():
    """Example: CFM56-5C3 (A343) has SN but no nvPM row in v32B.
    Catches silently reporting zero nvPM for old engines."""
    rec = eedb.load_engine_table()["CFM56-5C3"]
    assert rec.nvpm_source == "FOA3-from-SN"
    expected = tuple(eedb.foa3_nvpm_mg_per_kg(sn, afr)
                     for sn, afr in zip(rec.sn, eedb.ICAO_AFR.values()))
    assert rec.nvpm_ei_mg_per_kg == pytest.approx(expected, rel=1e-12)
    assert all(v > 0 for v in rec.nvpm_ei_mg_per_kg)


def test_foa3_hand_calculation():
    """Golden, rel 1e-9: FOA3 (Wayson et al. 2009 form)
        C_BC [mg/m3] = 0.6484 exp(0.0766 SN) / (1 + exp(-1.098 (SN - 3.064)))
        Q [m3/kg]    = 0.776 AFR + 0.877 ;  EI [mg/kg] = C_BC * Q
    Hand calc for SN=10, AFR=106:
        exp(0.766)=2.15174 ; 0.6484*2.15174 = 1.395176
        exp(-1.098*6.936)=exp(-7.615728)=4.9e-4 -> denominator 1.000490
        C_BC = 1.394493 ; Q = 82.256+0.877 = 83.133 ; EI = 115.9 mg/kg
    """
    got = eedb.foa3_nvpm_mg_per_kg(10.0, 106.0)
    c_bc = 0.6484 * math.exp(0.766) / (1 + math.exp(-1.098 * (10.0 - 3.064)))
    assert got == pytest.approx(c_bc * (0.776 * 106.0 + 0.877), rel=1e-9)
    assert 115.0 < got < 117.0   # independent order-of-magnitude pin from the hand calc


def test_foa3_rejects_bad_inputs():
    """Validation: negative / non-finite SN and non-positive AFR."""
    for sn, afr in [(-1.0, 50.0), (float("nan"), 50.0), (5.0, 0.0), (5.0, float("inf"))]:
        with pytest.raises(ValueError):
            eedb.foa3_nvpm_mg_per_kg(sn, afr)


def test_nvpm_interpolation_hits_modes_and_is_linear_between():
    """Property+golden: at each certified mode's fuel flow the EI equals the
    certified mode EI (converted mg/kg -> g/kg); halfway between two modes it is
    their mean.  Catches wrong mode ordering and the x1000 unit error."""
    rec = eedb.EngineRecord(
        name="T", uid="X", ff_kg_s=(1.0, 0.5, 0.2, 0.1),
        sn=(0, 0, 0, 0), nvpm_ei_mg_per_kg=(100.0, 60.0, 20.0, 10.0),
        nvpm_source="EEDB-measured",
    )
    f = eedb.nvpm_ei_g_per_kg
    assert f(rec, 1.0) == pytest.approx(0.100, rel=1e-12)
    assert f(rec, 0.5) == pytest.approx(0.060, rel=1e-12)
    assert f(rec, 0.2) == pytest.approx(0.020, rel=1e-12)
    assert f(rec, 0.1) == pytest.approx(0.010, rel=1e-12)
    assert f(rec, 0.35) == pytest.approx(0.5 * (0.060 + 0.020), rel=1e-12)
    # clamped outside the certified range (no extrapolation to negative / huge EI)
    assert f(rec, 0.0) == pytest.approx(0.010, rel=1e-12)
    assert f(rec, 5.0) == pytest.approx(0.100, rel=1e-12)


def test_nvpm_ei_never_negative_over_sweep():
    """Property: EI >= 0 for any fuel flow (non-negativity)."""
    rec = eedb.load_engine_table()["CFM56-5B4"]
    for i in range(0, 300):
        assert eedb.nvpm_ei_g_per_kg(rec, i / 100.0) >= 0.0


def test_sulfur_eis_hand_calculation():
    """Golden, exact-ish: FSC 600 ppm = 0.6 g S/kg fuel, 2 % to S(VI).
        SO2 = 0.6*(1-0.02)*2   = 1.176 g/kg    (64/32 g SO2 per g S)
        SO4 = 0.6*0.02*3       = 0.036 g/kg    (96/32 g SO4 per g S)
    """
    s = eedb.sulfur_eis_g_per_kg(fuel_sulfur_ppm=600.0, s6_fraction=0.02)
    assert s["SO2"] == pytest.approx(1.176, rel=1e-12)
    assert s["SO4"] == pytest.approx(0.036, rel=1e-12)


def test_sulfur_mass_conservation_property():
    """Property: sulfur atoms are conserved: SO2/2 + SO4/3 == FSC[g/kg] for any
    fsc and any conversion fraction.  Catches wrong molar-mass ratios."""
    for fsc in (0.0, 50.0, 600.0, 3000.0):
        for eps in (0.0, 0.02, 0.5, 1.0):
            s = eedb.sulfur_eis_g_per_kg(fsc, eps)
            assert s["SO2"] / 2.0 + s["SO4"] / 3.0 == pytest.approx(fsc * 1e-3, abs=1e-12)


def test_sulfur_eps_zero_matches_openap_sox_constant():
    """Cross-source check: with no particulate conversion, SO2 equals OpenAP's
    Emission.sox constant (1.2 g/kg, Barrett et al. 2010) at 600 ppm."""
    from openap.emission import Emission
    em = Emission("a320", use_synonym=True)
    assert eedb.sulfur_eis_g_per_kg(600.0, 0.0)["SO2"] == pytest.approx(float(em.sox(1.0)), rel=1e-12)


@pytest.mark.parametrize("bad", [(-1.0, 0.02), (600.0, -0.1), (600.0, 1.1), (float("nan"), 0.02)])
def test_sulfur_rejects_bad_inputs(bad):
    with pytest.raises(ValueError):
        eedb.sulfur_eis_g_per_kg(*bad)


def test_extract_gaseous_columns_match_openap_engine_data_for_whole_fleet():
    """Cross-source parity (rel 1e-6): the EEDB extract and the engine table
    bundled with OpenAP (which feeds Emission.nox/co/hc) must agree for every
    engine behind fleet.BTS_TO_OPENAP.  Catches EEDB-version drift between the
    two sources, which would make NOx and nvPM inconsistent."""
    from openap import prop
    from fleet import BTS_TO_OPENAP
    table = eedb.load_engine_table()
    for ac in sorted({v for v in BTS_TO_OPENAP.values() if v}):
        name = prop.aircraft(ac, use_synonym=True)["engine"]["default"]
        rec = table[name]
        eng = prop.engine(name)
        ff = (eng["ff_to"], eng["ff_co"], eng["ff_app"], eng["ff_idl"])
        assert rec.uid == eng["uid"]
        assert rec.ff_kg_s == pytest.approx(ff, rel=1e-6), (ac, name)
        assert rec.nox_ei_g_per_kg == pytest.approx(
            (eng["ei_nox_to"], eng["ei_nox_co"], eng["ei_nox_app"], eng["ei_nox_idl"]), rel=1e-6), (ac, name)
        assert rec.hc_ei_g_per_kg == pytest.approx(
            (eng["ei_hc_to"], eng["ei_hc_co"], eng["ei_hc_app"], eng["ei_hc_idl"]), rel=1e-6), (ac, name)
        assert rec.co_ei_g_per_kg == pytest.approx(
            (eng["ei_co_to"], eng["ei_co_co"], eng["ei_co_app"], eng["ei_co_idl"]), rel=1e-6), (ac, name)


def test_every_fleet_engine_has_positive_nvpm_provenance():
    """Structural: every fleet engine resolves to measured or FOA3 nvPM; none silent."""
    from openap import prop
    from fleet import BTS_TO_OPENAP
    table = eedb.load_engine_table()
    for ac in sorted({v for v in BTS_TO_OPENAP.values() if v}):
        rec = table[prop.aircraft(ac, use_synonym=True)["engine"]["default"]]
        assert rec.nvpm_source in ("EEDB-measured", "FOA3-from-SN")
        assert len(rec.nvpm_ei_mg_per_kg) == 4
        assert all(math.isfinite(v) and v >= 0 for v in rec.nvpm_ei_mg_per_kg)
