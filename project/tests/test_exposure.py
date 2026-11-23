"""
NW-43 tests: exposure step (emissions x adjoint sensitivities -> delta
concentration -> population-weighted delta concentration).

Scientific contract (written before implementation)
---------------------------------------------------
Model (ASSUMPTION A1, to be confirmed by NW-41): the sensitivity array S is
the concentration response attributed to emission in the SAME cell, per unit
emitted mass, so  dC(i,j) = sum_levels sum_species S * E.  The population
weighted value is  sum(pop*dC)/sum(pop).  If NW-41 shows the adjoint cost
function is already population-weighted, population weighting here would be a
double count (ADR 0006) and this layer must be bypassed.

1. Linearity: scaling E by k scales dC and the pop-weighted value by k;
   superposition E1+E2 -> dC1+dC2; scaling S scales dC.  Mistake caught:
   hidden nonlinearity / accidental normalisation.
2. Zero in, zero out: E=0 gives dC=0 and pop-weighted 0 exactly.  S=0 too.
3. Units pinned by hand values: 1000 kg x 2e-3 ppbv/kg = 2 ppbv; the same
   emission given as 1e6 g gives the same; ng/m3-per-kg sensitivity converts
   to ug/m3 by 1e-3.  Mistake caught: a missing kg<->g or ng<->ug factor.
   O3 must be a mixing ratio, PM2.5 a mass concentration; ppbv<->ug/m3 is never
   converted silently (needs T, p, molar mass).
4. Population weighting by hand: dC=[[1,2],[3,4]], pop=[[10,0],[30,60]]
   -> (10+0+90+240)/100 = 3.4.  Uniform dC -> weighted mean equals dC for any
   pop.  Scaling pop by a constant leaves the weighted mean unchanged but
   scales the integrated exposure.  Zero total population is undefined
   -> error.
5. Regridding of population is conservative: total preserved when the target
   covers the source; uniform density stays uniform; hand-computed 1D overlap;
   area weights follow sin(lat) (a cell near the pole holds less area than
   its degree-width suggests).  Mistake caught: averaging counts instead of
   summing, or using degree width instead of sin-lat width.
6. Negative emission differences (hub minus point-to-point) are allowed and
   give negative dC; NaN/inf anywhere is rejected; shape mismatch, missing
   sensitivity for an emitted species, unknown units and unit-dimension
   mismatch are all explicit errors (no silent drops).
"""
from __future__ import annotations

import math
import pathlib
import sys

import numpy as np
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from exposure import (  # noqa: E402
    EmissionField,
    ExposureError,
    Sensitivity,
    apply_sensitivities,
)
from population import Grid, PopulationGrid, regrid_counts  # noqa: E402


def grid22() -> Grid:
    return Grid(lat_edges=np.array([30.0, 31.0, 32.0]), lon_edges=np.array([-100.0, -99.0, -98.0]))


POP22 = np.array([[10.0, 0.0], [30.0, 60.0]])


def popgrid22(counts=POP22) -> PopulationGrid:
    g = grid22()
    return PopulationGrid(counts=counts, lat_edges=g.lat_edges, lon_edges=g.lon_edges,
                          year=2019, source="synthetic")


def nox(values, units="kg") -> EmissionField:
    return EmissionField("NOx", np.asarray(values, dtype=float), units)


def s_o3(values, conc="ppbv", per="kg") -> Sensitivity:
    return Sensitivity("NOx", "O3", np.asarray(values, dtype=float), conc, per)


# ---------------------------------------------------------------- units
def test_units_hand_value_kg_ppbv():
    r = apply_sensitivities(grid22(), [nox([[1000.0, 0], [0, 0]])], [s_o3(np.full((2, 2), 2e-3))],
                            popgrid22())
    assert r.delta_conc["O3"][0, 0] == pytest.approx(2.0, rel=1e-12)
    assert r.units["O3"] == "ppbv"


def test_units_emission_grams_equals_kilograms():
    a = apply_sensitivities(grid22(), [nox([[1000.0, 0], [0, 0]], "kg")],
                            [s_o3(np.full((2, 2), 2e-3))], popgrid22())
    b = apply_sensitivities(grid22(), [nox([[1e6, 0], [0, 0]], "g")],
                            [s_o3(np.full((2, 2), 2e-3))], popgrid22())
    assert b.delta_conc["O3"][0, 0] == pytest.approx(a.delta_conc["O3"][0, 0], rel=1e-12)


def test_units_sensitivity_per_tonne():
    # 1 kg emitted, S = 2 ppbv per tonne -> 2e-3 ppbv
    r = apply_sensitivities(grid22(), [nox([[1.0, 0], [0, 0]])],
                            [s_o3(np.full((2, 2), 2.0), per="t")], popgrid22())
    assert r.delta_conc["O3"][0, 0] == pytest.approx(2e-3, rel=1e-12)


def test_units_pm25_ng_to_ug():
    s = Sensitivity("NOx", "PM2.5", np.full((2, 2), 500.0), "ng/m3", "kg")
    r = apply_sensitivities(grid22(), [nox([[2.0, 0], [0, 0]])], [s], popgrid22())
    # 2 kg * 500 ng/m3/kg = 1000 ng/m3 = 1 ug/m3
    assert r.delta_conc["PM2.5"][0, 0] == pytest.approx(1.0, rel=1e-12)
    assert r.units["PM2.5"] == "ug/m3"


def test_o3_in_mass_concentration_rejected():
    s = Sensitivity("NOx", "O3", np.ones((2, 2)), "ug/m3", "kg")
    with pytest.raises(ExposureError, match="O3"):
        apply_sensitivities(grid22(), [nox(np.ones((2, 2)))], [s], popgrid22())


def test_pm25_in_mixing_ratio_rejected():
    s = Sensitivity("NOx", "PM2.5", np.ones((2, 2)), "ppbv", "kg")
    with pytest.raises(ExposureError, match="PM2.5"):
        apply_sensitivities(grid22(), [nox(np.ones((2, 2)))], [s], popgrid22())


def test_unknown_units_rejected():
    with pytest.raises(ExposureError, match="unit"):
        apply_sensitivities(grid22(), [nox(np.ones((2, 2)), "lbs")], [s_o3(np.ones((2, 2)))],
                            popgrid22())
    with pytest.raises(ExposureError, match="unit"):
        apply_sensitivities(grid22(), [nox(np.ones((2, 2)))],
                            [s_o3(np.ones((2, 2)), conc="furlongs")], popgrid22())


# ------------------------------------------------- linearity / zero / superposition
def _rand(seed, shape=(2, 2)):
    return np.random.default_rng(seed).uniform(0.0, 5.0, shape)


@pytest.mark.parametrize("seed,k", [(0, 2.0), (1, 0.5), (2, 7.25), (3, -3.0)])
def test_linearity_scaling_emissions(seed, k):
    E, S = _rand(seed), _rand(seed + 100)
    a = apply_sensitivities(grid22(), [nox(E)], [s_o3(S)], popgrid22())
    b = apply_sensitivities(grid22(), [nox(k * E)], [s_o3(S)], popgrid22())
    np.testing.assert_allclose(b.delta_conc["O3"], k * a.delta_conc["O3"], rtol=1e-12)
    assert b.pop_weighted["O3"] == pytest.approx(k * a.pop_weighted["O3"], rel=1e-12)


def test_doubling_emissions_doubles_response_explicit():
    E, S = np.array([[1.0, 2.0], [3.0, 4.0]]), np.array([[0.1, 0.2], [0.3, 0.4]])
    a = apply_sensitivities(grid22(), [nox(E)], [s_o3(S)], popgrid22())
    b = apply_sensitivities(grid22(), [nox(2 * E)], [s_o3(S)], popgrid22())
    assert b.pop_weighted["O3"] == pytest.approx(2 * a.pop_weighted["O3"], rel=1e-12)


@pytest.mark.parametrize("seed", range(5))
def test_superposition(seed):
    E1, E2, S = _rand(seed), _rand(seed + 10), _rand(seed + 20)
    r1 = apply_sensitivities(grid22(), [nox(E1)], [s_o3(S)], popgrid22())
    r2 = apply_sensitivities(grid22(), [nox(E2)], [s_o3(S)], popgrid22())
    r12 = apply_sensitivities(grid22(), [nox(E1 + E2)], [s_o3(S)], popgrid22())
    np.testing.assert_allclose(r12.delta_conc["O3"], r1.delta_conc["O3"] + r2.delta_conc["O3"],
                               rtol=1e-12)
    assert r12.pop_weighted["O3"] == pytest.approx(r1.pop_weighted["O3"] + r2.pop_weighted["O3"],
                                                   rel=1e-12)


def test_scaling_sensitivity_scales_response():
    E, S = _rand(4), _rand(5)
    a = apply_sensitivities(grid22(), [nox(E)], [s_o3(S)], popgrid22())
    b = apply_sensitivities(grid22(), [nox(E)], [s_o3(3 * S)], popgrid22())
    assert b.pop_weighted["O3"] == pytest.approx(3 * a.pop_weighted["O3"], rel=1e-12)


def test_zero_emissions_zero_response():
    r = apply_sensitivities(grid22(), [nox(np.zeros((2, 2)))], [s_o3(_rand(6))], popgrid22())
    assert np.all(r.delta_conc["O3"] == 0.0)
    assert r.pop_weighted["O3"] == 0.0
    assert r.exposure["O3"] == 0.0


def test_zero_sensitivity_zero_response():
    r = apply_sensitivities(grid22(), [nox(_rand(7))], [s_o3(np.zeros((2, 2)))], popgrid22())
    assert r.pop_weighted["O3"] == 0.0


def test_negative_emission_difference_gives_negative_response():
    r = apply_sensitivities(grid22(), [nox(-np.ones((2, 2)))], [s_o3(np.ones((2, 2)))], popgrid22())
    assert r.pop_weighted["O3"] == pytest.approx(-1.0)


def test_two_species_sum_and_two_responses_separate():
    E_nox, E_sox = _rand(8), _rand(9)
    S_n_o3, S_n_pm, S_s_pm = _rand(11), _rand(12), _rand(13)
    sox = EmissionField("SOx", E_sox, "kg")
    sens = [s_o3(S_n_o3),
            Sensitivity("NOx", "PM2.5", S_n_pm, "ug/m3", "kg"),
            Sensitivity("SOx", "PM2.5", S_s_pm, "ug/m3", "kg")]
    r = apply_sensitivities(grid22(), [nox(E_nox), sox], sens, popgrid22())
    np.testing.assert_allclose(r.delta_conc["O3"], E_nox * S_n_o3, rtol=1e-12)
    np.testing.assert_allclose(r.delta_conc["PM2.5"], E_nox * S_n_pm + E_sox * S_s_pm, rtol=1e-12)
    assert set(r.delta_conc) == {"O3", "PM2.5"}
    np.testing.assert_allclose(r.by_species[("SOx", "PM2.5")], E_sox * S_s_pm, rtol=1e-12)


def test_altitude_levels_summed():
    E = np.stack([np.full((2, 2), 1.0), np.full((2, 2), 2.0)])      # (lev, lat, lon)
    S = np.stack([np.full((2, 2), 10.0), np.full((2, 2), 0.5)])
    r = apply_sensitivities(grid22(), [nox(E)], [s_o3(S)], popgrid22())
    np.testing.assert_allclose(r.delta_conc["O3"], np.full((2, 2), 1 * 10 + 2 * 0.5))


# ------------------------------------------------------------ population weighting
def test_popweight_hand_value():
    dc = np.array([[1.0, 2.0], [3.0, 4.0]])
    r = apply_sensitivities(grid22(), [nox(np.ones((2, 2)))], [s_o3(dc)], popgrid22())
    assert r.pop_weighted["O3"] == pytest.approx(3.4, rel=1e-12)
    assert r.exposure["O3"] == pytest.approx(340.0, rel=1e-12)       # person ppbv
    assert r.population_total == pytest.approx(100.0)


def test_popweight_uniform_response_equals_value():
    for pop in (POP22, np.array([[1.0, 1, 1], [1, 1, 1]])[:, :2] * 7):
        r = apply_sensitivities(grid22(), [nox(np.ones((2, 2)))], [s_o3(np.full((2, 2), 0.37))],
                                popgrid22(pop))
        assert r.pop_weighted["O3"] == pytest.approx(0.37, rel=1e-12)


def test_popweight_invariant_to_pop_scale_but_exposure_scales():
    S = _rand(14)
    a = apply_sensitivities(grid22(), [nox(np.ones((2, 2)))], [s_o3(S)], popgrid22(POP22))
    b = apply_sensitivities(grid22(), [nox(np.ones((2, 2)))], [s_o3(S)], popgrid22(5 * POP22))
    assert b.pop_weighted["O3"] == pytest.approx(a.pop_weighted["O3"], rel=1e-12)
    assert b.exposure["O3"] == pytest.approx(5 * a.exposure["O3"], rel=1e-12)


def test_zero_population_rejected():
    with pytest.raises(ExposureError, match="population"):
        apply_sensitivities(grid22(), [nox(np.ones((2, 2)))], [s_o3(np.ones((2, 2)))],
                            popgrid22(np.zeros((2, 2))))


def test_negative_population_rejected():
    with pytest.raises(ExposureError, match="population"):
        apply_sensitivities(grid22(), [nox(np.ones((2, 2)))], [s_o3(np.ones((2, 2)))],
                            popgrid22(np.array([[1.0, -1.0], [1, 1]])))


def test_population_on_finer_grid_is_regridded_and_conserved():
    # fine grid 4x4 (0.5 deg) over the same box; counts sum 160 -> same answer as coarse sums
    fine = np.arange(16, dtype=float).reshape(4, 4)
    pg = PopulationGrid(counts=fine, lat_edges=np.array([30, 30.5, 31, 31.5, 32.0]),
                        lon_edges=np.array([-100, -99.5, -99, -98.5, -98.0]), year=2019,
                        source="synthetic")
    r = apply_sensitivities(grid22(), [nox(np.ones((2, 2)))], [s_o3(np.ones((2, 2)))], pg)
    assert r.population_total == pytest.approx(fine.sum(), rel=1e-12)


# -------------------------------------------------------------- input validation
@pytest.mark.parametrize("bad", [np.nan, np.inf, -np.inf])
def test_nonfinite_rejected_everywhere(bad):
    ok = np.ones((2, 2))
    badarr = ok.copy()
    badarr[0, 1] = bad
    with pytest.raises(ExposureError, match="finite"):
        apply_sensitivities(grid22(), [nox(badarr)], [s_o3(ok)], popgrid22())
    with pytest.raises(ExposureError, match="finite"):
        apply_sensitivities(grid22(), [nox(ok)], [s_o3(badarr)], popgrid22())
    with pytest.raises(ExposureError):
        apply_sensitivities(grid22(), [nox(ok)], [s_o3(ok)], popgrid22(badarr))


def test_shape_mismatch_rejected():
    with pytest.raises(ExposureError, match="shape"):
        apply_sensitivities(grid22(), [nox(np.ones((3, 2)))], [s_o3(np.ones((3, 2)))], popgrid22())
    with pytest.raises(ExposureError, match="shape"):
        apply_sensitivities(grid22(), [nox(np.ones((2, 2)))], [s_o3(np.ones((1, 2, 2)).repeat(2, 0))],
                            popgrid22())


def test_emitted_species_without_sensitivity_rejected():
    with pytest.raises(ExposureError, match="SOx"):
        apply_sensitivities(grid22(), [nox(np.ones((2, 2))), EmissionField("SOx", np.ones((2, 2)), "kg")],
                            [s_o3(np.ones((2, 2)))], popgrid22())


def test_duplicate_species_rejected():
    with pytest.raises(ExposureError, match="duplicate"):
        apply_sensitivities(grid22(), [nox(np.ones((2, 2))), nox(np.ones((2, 2)))],
                            [s_o3(np.ones((2, 2)))], popgrid22())


def test_unknown_response_rejected():
    s = Sensitivity("NOx", "CO2", np.ones((2, 2)), "ppbv", "kg")
    with pytest.raises(ExposureError, match="response"):
        apply_sensitivities(grid22(), [nox(np.ones((2, 2)))], [s], popgrid22())


# ------------------------------------------------------------- regridding
def test_regrid_conserves_total_when_target_covers_source():
    rng = np.random.default_rng(0)
    counts = rng.uniform(0, 100, (7, 9))
    src_lat = np.linspace(30, 37, 8)
    src_lon = np.linspace(-100, -91, 10)
    dst_lat = np.array([29.0, 31.3, 33.0, 38.0])          # misaligned, covers
    dst_lon = np.array([-101.0, -97.7, -93.1, -90.0])
    out = regrid_counts(counts, src_lat, src_lon, dst_lat, dst_lon)
    assert out.shape == (3, 3)
    assert out.sum() == pytest.approx(counts.sum(), rel=1e-12)


def test_regrid_identity():
    counts = np.arange(6, dtype=float).reshape(2, 3)
    lat, lon = np.array([0.0, 1, 2]), np.array([0.0, 1, 2, 3])
    np.testing.assert_allclose(regrid_counts(counts, lat, lon, lat, lon), counts, atol=1e-12)


def test_regrid_hand_overlap_longitude_only():
    # one source row of 2 cells [0,1],[1,2] with counts 10, 20.  Target cells [0,0.5],[0.5,1.5],[1.5,2]
    # -> 5, 5+10, 10  (counts split in proportion to longitude overlap)
    counts = np.array([[10.0, 20.0]])
    out = regrid_counts(counts, np.array([0.0, 1.0]), np.array([0.0, 1.0, 2.0]),
                        np.array([0.0, 1.0]), np.array([0.0, 0.5, 1.5, 2.0]))
    np.testing.assert_allclose(out, [[5.0, 15.0, 10.0]], rtol=1e-12)


def test_regrid_uses_sine_latitude_area_weights():
    # one source cell 0-90 deg lat holds area proportional to sin90-sin0 = 1.
    # Splitting at 30 deg: sin30 = 0.5 -> half the area (and hence half the people) lies below 30.
    counts = np.array([[100.0]])
    out = regrid_counts(counts, np.array([0.0, 90.0]), np.array([0.0, 1.0]),
                        np.array([0.0, 30.0, 90.0]), np.array([0.0, 1.0]))
    np.testing.assert_allclose(out, [[50.0], [50.0]], rtol=1e-12)    # NOT 33.3/66.7 by degrees


def test_regrid_partial_cover_drops_outside_people():
    counts = np.array([[10.0, 20.0]])
    out = regrid_counts(counts, np.array([0.0, 1.0]), np.array([0.0, 1.0, 2.0]),
                        np.array([0.0, 1.0]), np.array([0.0, 1.0]))
    np.testing.assert_allclose(out, [[10.0]])


def test_regrid_uniform_density_stays_uniform():
    # uniform people per unit sin-lat x lon -> target counts proportional to target area
    src_lat = np.array([0.0, 20, 40, 60])
    src_lon = np.array([0.0, 10, 20])
    area = lambda la, lo: np.outer(np.diff(np.sin(np.radians(la))), np.diff(lo))   # noqa: E731
    counts = 1000.0 * area(src_lat, src_lon)
    dst_lat, dst_lon = np.array([0.0, 7, 33, 60]), np.array([0.0, 4, 20])
    out = regrid_counts(counts, src_lat, src_lon, dst_lat, dst_lon)
    np.testing.assert_allclose(out, 1000.0 * area(dst_lat, dst_lon), rtol=1e-12)


def test_regrid_rejects_bad_inputs():
    lat, lon = np.array([0.0, 1]), np.array([0.0, 1])
    with pytest.raises(ValueError):
        regrid_counts(np.array([[np.nan]]), lat, lon, lat, lon)
    with pytest.raises(ValueError):
        regrid_counts(np.array([[1.0, 2.0]]), lat, lon, lat, lon)          # shape vs edges
    with pytest.raises(ValueError):
        regrid_counts(np.array([[1.0]]), np.array([1.0, 0.0]), lon, lat, lon)  # non-monotone
