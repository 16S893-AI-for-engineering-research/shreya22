"""
NW-33 (ADR 0009): payload-range feasibility from OpenAP data.

Scientific contract
-------------------
An aircraft type can fly a stage R at payload P if, with reserve fuel V
(alternate leg + 45 min hold, 14 CFR 121.639 domestic) and trip fuel T(R, m)
(OpenAP per-flight fuel at mean mass m = OEW + P + V + T/2),
    OEW + P + T + V <= MTOW          (take-off weight)
    T + V           <= MFC           (fuel capacity)
    OEW + P + V     <= MLW           (landing weight, independent of R)
max_range_nm(P) is the largest feasible R; feasible(P, R) <=> R <= max_range(P).

Expected values are derived by hand on a synthetic aircraft whose fuel model is
bilinear, F(R, mf) = 10 * R * mf  (kg), so the table interpolation is exact:
    MTOW 100000, OEW 50000, MFC 40000, MLW 100000 kg.

Mistakes each test should catch
-------------------------------
  A. ignoring the mean-mass dependence (using MTOW or OEW fuel burn),
  B. ignoring the fuel-capacity (MFC) or landing-weight limit,
  C. reserves dropped or double counted,
  D. feasible() and max_range_nm() disagreeing (off-by-one at the boundary),
  E. range not decreasing with payload (sign error),
  F. table interpolation off (clamping, wrong axis),
  G. the shipped table inconsistent with the pipeline's own OpenAP fuel.
"""
from __future__ import annotations

import json
import pathlib
import random
import sys

import pytest

_THIS_DIR = pathlib.Path(__file__).resolve().parent
_SRC_DIR = _THIS_DIR.parent / "src"
_REPO = _THIS_DIR.parent.parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

import payload_range as pr  # noqa: E402

R_GRID = [0.0, 100.0, 1000.0, 2000.0, 9000.0]
MF_GRID = [0.4, 0.7, 1.0]


def _toy_table(mlw=100000.0, mfc=40000.0):
    fuel = [[10.0 * R * mf for mf in MF_GRID] for R in R_GRID]
    return {
        "R_nm": R_GRID, "mass_fraction": MF_GRID,
        "models": {"toy": {
            "mtow_kg": 100000.0, "oew_kg": 50000.0, "mfc_kg": mfc, "mlw_kg": mlw,
            "cruise_mach": 0.8, "fuel_kg": fuel}},
    }


def _model(mlw=100000.0, mfc=40000.0, **kw):
    params = dict(reserve_alternate_nm=0.0, reserve_hold_min=0.0, contingency_frac=0.0)
    params.update(kw)
    return pr.RangeModel(_toy_table(mlw, mfc), pr.RangeParams(**params))


# --------------------------- worked examples ----------------------------

def test_range_is_mtow_limited_with_mean_mass_fuel_burn():
    # P = 20000: trip = 100000-50000-20000 = 30000 kg.  Mean mass = 50000+20000+15000
    # = 85000 -> mf 0.85 -> burn 8.5 kg/nm -> R = 30000/8.5 = 3529.41 nm.
    # (Using MTOW burn 10 kg/nm would give 3000; using OEW+P burn 7 would give 4286.)
    assert _model().max_range_nm("toy", 20000.0) == pytest.approx(30000 / 8.5, rel=1e-4)


def test_range_is_fuel_capacity_limited_at_light_payload():
    # P = 5000: MTOW would allow 45000 kg of fuel but MFC is 40000.
    # Mean mass = 50000+5000+20000 = 75000 -> 7.5 kg/nm -> R = 40000/7.5 = 5333.33.
    assert _model().max_range_nm("toy", 5000.0) == pytest.approx(40000 / 7.5, rel=1e-4)


def test_landing_weight_limit_makes_heavy_payload_infeasible_at_any_range():
    # MLW 60000 < OEW + P = 70000.
    m = _model(mlw=60000.0)
    assert m.max_range_nm("toy", 20000.0) == 0.0
    assert not m.feasible("toy", 20000.0, 50.0)


def test_payload_beyond_mtow_is_infeasible():
    assert _model().max_range_nm("toy", 60000.0) == 0.0


def test_reserve_fuel_reduces_range_by_the_hand_computed_amount():
    # Alternate 100 nm, no hold.  Reserve r = 10*100*mf_land, mf_land = (50000+20000+r)/100000
    # -> r = 700 + 0.01 r -> r = 707.0707 kg.  Trip = 100000-70000-r = 29292.93.
    # Mean mass = 70707.07 + 14646.46 = 85353.54 -> 8.5353 kg/nm -> R = 3431.9 nm.
    m = _model(reserve_alternate_nm=100.0)
    r = 700.0 / 0.99
    trip = 30000.0 - r
    mean = 70000.0 + r + trip / 2
    assert m.max_range_nm("toy", 20000.0) == pytest.approx(trip / (10.0 * mean / 100000.0), rel=1e-4)
    assert m.max_range_nm("toy", 20000.0) < _model().max_range_nm("toy", 20000.0)


def test_hold_reserve_uses_cruise_burn_rate_and_speed():
    # 45 min at Mach 0.8, a = 295.07 m/s -> V = 0.8*573.57 kt = 458.86 kt;
    # burn rate 10*mf kg/nm -> hold = 0.75 h * 458.86 kt * 10*mf_land kg/nm;
    # r = 3441.4*(70000+r)/100000 -> r = 2409.0/(1-0.034414) = 2494.8 kg.
    m = _model(reserve_hold_min=45.0)
    v = 0.8 * pr.SPEED_OF_SOUND_KT
    k = 0.75 * v * 10.0 / 100000.0
    r = k * 70000.0 / (1 - k)
    trip = 30000.0 - r
    mean = 70000.0 + r + trip / 2
    assert m.max_range_nm("toy", 20000.0) == pytest.approx(trip / (10.0 * mean / 100000.0), rel=2e-3)


def test_contingency_fraction_scales_reserve():
    base = _model(reserve_alternate_nm=100.0).max_range_nm("toy", 20000.0)
    more = _model(reserve_alternate_nm=100.0, contingency_frac=0.5).max_range_nm("toy", 20000.0)
    assert more < base


def test_passenger_payload_helper():
    # (174 lb passenger incl. carry-on + 30 lb checked bag) = 204 lb = 92.53 kg, AC 120-27F App. E
    assert pr.RangeParams().passenger_kg == pytest.approx(204 * 0.45359237, rel=1e-9)
    assert pr.payload_kg(150, 0.8, pr.RangeParams()) == pytest.approx(150 * 0.8 * 92.53, rel=1e-3)
    with pytest.raises(ValueError):
        pr.payload_kg(-1, 0.8, pr.RangeParams())
    with pytest.raises(ValueError):
        pr.payload_kg(100, float("nan"), pr.RangeParams())


# --------------------------- interpolation -----------------------------

def test_trip_fuel_interpolates_bilinearly_and_clamps_mass_fraction():
    m = _model()
    assert m.trip_fuel_kg("toy", 550.0, 0.85) == pytest.approx(10 * 550 * 0.85)   # exact for bilinear F
    assert m.trip_fuel_kg("toy", 550.0, 0.1) == pytest.approx(10 * 550 * 0.4)     # clamped at table min
    assert m.trip_fuel_kg("toy", 550.0, 1.5) == pytest.approx(10 * 550 * 1.0)     # clamped at table max
    assert m.trip_fuel_kg("toy", 0.0, 0.8) == 0.0


def test_range_beyond_table_is_infeasible_not_extrapolated():
    assert not _model().feasible("toy", 1000.0, 9001.0)
    with pytest.raises(ValueError):
        _model().trip_fuel_kg("toy", 9001.0, 0.8)


def test_unknown_model_and_bad_inputs_rejected():
    m = _model()
    with pytest.raises(KeyError):
        m.max_range_nm("nope", 1000.0)
    for bad in (-1.0, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            m.max_range_nm("toy", bad)
    with pytest.raises(ValueError):
        m.feasible("toy", 1000.0, -5.0)


# ------------------------------ properties ------------------------------

@pytest.mark.parametrize("seed", range(25))
def test_property_feasible_iff_within_max_range_and_monotone_in_payload(seed):
    rng = random.Random(seed)
    m = _model(reserve_alternate_nm=rng.choice([0.0, 100.0, 200.0]),
               reserve_hold_min=rng.choice([0.0, 30.0, 45.0]),
               mlw=rng.choice([100000.0, 85000.0]), mfc=rng.choice([40000.0, 20000.0]))
    prev = float("inf")
    for p in sorted(rng.uniform(0, 40000) for _ in range(8)):
        rmax = m.max_range_nm("toy", p)
        assert rmax <= prev + 1e-6                       # E: non-increasing in payload
        prev = rmax
        for d in (rmax * 0.999, rmax * 1.001 + 0.01):
            assert m.feasible("toy", p, d) == (d <= rmax + 1e-6) or abs(d - rmax) < 0.5   # D
        if rmax > 0:
            assert m.feasible("toy", p, rmax * 0.999)
            assert not m.feasible("toy", p, min(rmax * 1.01 + 1.0, 8999.0)) or rmax >= 8999.0 * 0.99


def test_property_more_reserve_never_increases_range():
    base = _model().max_range_nm("toy", 15000.0)
    for kw in ({"reserve_alternate_nm": 50.0}, {"reserve_hold_min": 20.0},
               {"reserve_alternate_nm": 200.0, "reserve_hold_min": 45.0, "contingency_frac": 0.05}):
        assert _model(**kw).max_range_nm("toy", 15000.0) <= base + 1e-9


# --------------------------- shipped OpenAP table -----------------------

_TABLE = _REPO / "data" / "payload-range" / "openap_fuel_grid.json"


@pytest.fixture(scope="module")
def real():
    if not _TABLE.exists():
        pytest.fail(f"{_TABLE} missing: run project/scripts/build_payload_range_table.py")
    return pr.RangeModel.from_file(_TABLE)


def test_table_covers_every_model_the_pipeline_can_use(real):
    import fleet
    need = {v for v in fleet.BTS_TO_OPENAP.values() if v} | set(fleet.FALLBACK_OPENAP.values())
    assert need <= set(real.models())


def test_real_ranges_are_plausible_against_published_aircraft_data(real):
    """Hand-picked public facts, not computed from the code under test.
    A320 with ~150 passengers flies ~3000 nm (Airbus: 6150 km); a regional jet with
    full load ~1500-2000 nm; a 777-200ER with 300 pax >5500 nm; payload-range falls
    with payload."""
    a320 = real.max_range_nm("a320", 150 * 0.8 * 92.5)
    assert 2200 < a320 < 3800
    e170 = real.max_range_nm("e170", 72 * 0.8 * 92.5)
    assert 1000 < e170 < 2300
    b772 = real.max_range_nm("b772", 300 * 0.8 * 92.5)
    assert 5000 < b772 < 8500
    assert real.max_range_nm("a320", 0.0) > a320 > real.max_range_nm("a320", 18000.0)


def test_light_jet_range_shorter_than_narrowbody(real):
    assert real.max_range_nm("c550", 4 * 92.5) < real.max_range_nm("a320", 100 * 92.5)


def test_every_model_range_nonincreasing_in_payload(real):
    for m in real.models():
        prev = float("inf")
        for p in (0, 500, 2000, 5000, 10000, 20000, 40000, 80000):
            r = real.max_range_nm(m, float(p))
            assert r <= prev + 1e-6, (m, p)
            prev = r


def test_interpolation_error_is_stated_and_small():
    doc = json.loads(_TABLE.read_text())
    v = doc["interpolation_validation"]
    assert v["max_relative_error_all_models"] < 0.05, v["max_relative_error_all_models"]
    assert v["median_of_model_median_errors"] < 0.01


def test_table_trip_fuel_reproduces_pipeline_openap_fuel_at_a_grid_point(real):
    """G: the table is the pipeline's own flight_fuel_nox, not a separate model."""
    import openap_perf
    for model, R, mf in (("a320", 1000, 0.75), ("e170", 500, 0.65)):
        direct = openap_perf.flight_fuel_nox(model, R, mf)["fuel_kg"]
        assert real.trip_fuel_kg(model, float(R), mf) == pytest.approx(direct, rel=1e-9)
