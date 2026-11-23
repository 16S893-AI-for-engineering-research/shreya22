"""
NW-44 tests: concentration-response functions (Turner et al. 2016 ozone, GEMM PM2.5).

Scientific contract (written before implementation)
---------------------------------------------------
Sources (re-read, see docs/crf-sources.md):
  Turner et al. 2016, AJRCCM 193(10):1134-1142, Table 2: respiratory mortality
  HR per 10 ppb annual-mean MDA8 O3, two-pollutant (PM2.5-adjusted) HR 1.12
  (95% CI 1.08-1.16); Table 3: HR per 7.1 ppb = 1.08 (1.05-1.11).
  Burnett et al. 2018, PNAS 115(38):9592-9597, SI Appendix Table S2:
  GEMM(z) = exp{theta*log(z/alpha+1)/(1+exp(-(z-mu)/nu))}, z = max(0, PM2.5-2.4),
  NCD+LRI >25 y with Chinese male cohort: theta=0.1430 (SE 0.01807), alpha=1.6,
  mu=15.5, nu=36.8.

Mistakes each group of tests is meant to catch
  1. Turner: treating HR-per-10-ppb as per-1-ppb; using HR as a linear slope;
     CI bounds swapped/not on log scale; a published-Table-3 inconsistency.
  2. GEMM: wrong log base (log10), nu/mu swapped, counterfactual not applied,
     SI table mis-transcribed (compared to hand-typed rows from the SI text),
     uncertainty applied to the wrong parameter.
  3. Burden: PAF written as 1-RR or RR-1, background concentration ignored
     for the nonlinear GEMM, rate in per-100k vs per-person, population
     double-count, mixing low bound of one structure with high of another.
  4. ADR 0006: a health-weighted sensitivity must be rejected, never silently
     multiplied by a CRF a second time.
Expected values below are hand arithmetic or published numbers, not outputs
of the functions under test.
"""
from __future__ import annotations

import math

import numpy as np
import pytest

import crf


# --------------------------------------------------------------------------
# 1. Turner et al. 2016 ozone
# --------------------------------------------------------------------------
def test_turner_published_constants():
    t = crf.TURNER_2016_RESP_TWO_POLLUTANT
    assert (t.hr, t.hr_low, t.hr_high) == (1.12, 1.08, 1.16)
    assert t.per == 10.0 and t.unit == "ppb"
    s = crf.TURNER_2016_RESP_SINGLE_POLLUTANT
    assert (s.hr, s.hr_low, s.hr_high) == (1.14, 1.10, 1.18)


def test_turner_rr_at_published_increment_is_published_hr():
    t = crf.TURNER_2016_RESP_TWO_POLLUTANT
    assert t.rr(10.0) == pytest.approx(1.12, rel=1e-12)
    assert t.rr(10.0, bound="low") == pytest.approx(1.08, rel=1e-12)
    assert t.rr(10.0, bound="high") == pytest.approx(1.16, rel=1e-12)


def test_turner_worked_value_table3_per_7p1_ppb():
    """Published worked value: Table 3 reports HR 1.08 (1.05-1.11) per 7.1 ppb
    from the same model as Table 2's 1.12 (1.08-1.16) per 10 ppb.  Both are
    rounded to 2 dp, so require the rescaled central value to lie in the
    rounding interval of the published one [1.075, 1.085) widened by the
    rounding of the 10-ppb input; likewise for the CI limits."""
    t = crf.TURNER_2016_RESP_TWO_POLLUTANT
    for bound, published in (("central", 1.08), ("low", 1.05), ("high", 1.11)):
        v = t.rr(7.1, bound=bound)
        # input rounding (+-0.005 on the 10 ppb HR) propagates as x0.71 power
        src = {"central": 1.12, "low": 1.08, "high": 1.16}[bound]
        lo = (src - 0.005) ** 0.71
        hi = (src + 0.005) ** 0.71
        assert lo <= v <= hi
        assert abs(v - published) <= 0.01 + 1e-12, (bound, v, published)


def test_turner_log_linear_scaling_and_zero():
    t = crf.TURNER_2016_RESP_TWO_POLLUTANT
    assert t.rr(0.0) == 1.0
    for dc in (0.5, 3.0, 7.0):
        assert t.rr(2 * dc) == pytest.approx(t.rr(dc) ** 2, rel=1e-12)
    # decrease in concentration -> RR below one, reciprocal of increase
    assert t.rr(-4.0) == pytest.approx(1.0 / t.rr(4.0), rel=1e-12)


def test_turner_beta_hand_value():
    # beta = ln(1.12)/10 = 0.0113329 per ppb  (hand: ln 1.12 = 0.1133287)
    assert crf.TURNER_2016_RESP_TWO_POLLUTANT.beta() == pytest.approx(0.01133287, rel=1e-6)


def test_turner_bounds_ordered_and_counterfactual():
    t = crf.TURNER_2016_RESP_TWO_POLLUTANT
    assert t.rr(5, bound="low") < t.rr(5) < t.rr(5, bound="high")
    # with a counterfactual of 35 ppb, 40 ppb acts like a 5 ppb increment
    assert t.rr_at(40.0, counterfactual=35.0) == pytest.approx(t.rr(5.0), rel=1e-12)
    assert t.rr_at(30.0, counterfactual=35.0) == 1.0


def test_turner_rejects_bad_input():
    t = crf.TURNER_2016_RESP_TWO_POLLUTANT
    with pytest.raises(ValueError):
        t.rr(float("nan"))
    with pytest.raises(ValueError):
        t.rr(1.0, bound="median")


# --------------------------------------------------------------------------
# 2. GEMM
# --------------------------------------------------------------------------
# Hand-typed from SI Appendix Table S2 text (not read back from the CSV).
SI_ROWS = {
    ("NCD+LRI", ">25"): (0.1430, 0.01807, 1.6, 15.5, 36.8),
    ("NCD+LRI", "62.5"): (0.1421, 0.01325, 1.6, 15.5, 36.8),
    ("NCD+LRI", "85"): (0.1141, 0.01071, 1.6, 15.5, 36.8),
    ("IHD", ">25"): (0.2969, 0.01787, 1.9, 12.0, 40.2),
    ("Stroke", ">25"): (0.2720, 0.07697, 6.2, 16.7, 23.7),
    ("COPD", ">25"): (0.2510, 0.06762, 6.5, 2.5, 32.0),
    ("Lung Cancer", ">25"): (0.2942, 0.06147, 6.2, 9.3, 29.8),
    ("LRI", ">25"): (0.4468, 0.11735, 6.4, 5.7, 8.4),
}


@pytest.mark.parametrize("key,vals", [(k, v) for k, v in SI_ROWS.items() if v])
def test_gemm_table_matches_si_text(key, vals):
    p = crf.gemm_params(*key)
    assert (p.theta, p.se_theta, p.alpha, p.mu, p.nu) == vals
    assert p.counterfactual == 2.4


def test_gemm_no_china_variant_and_missing_lri():
    p = crf.gemm_params("NCD+LRI", ">25", with_china_cohort=False)
    assert (p.theta, p.se_theta, p.alpha, p.mu, p.nu) == (0.1231, 0.01797, 1.5, 10.4, 25.9)
    with pytest.raises(ValueError):
        crf.gemm_params("LRI", ">25", with_china_cohort=False)  # NA in the SI
    with pytest.raises(KeyError):
        crf.gemm_params("NCD+LRI", "nonsense")


def test_gemm_hand_value_12p4():
    """PM2.5 = 12.4 -> z = 10.  By hand:
    theta*ln(z/alpha+1) = 0.1430*ln(7.25) = 0.1430*1.981001 = 0.283283
    weight = 1/(1+exp(-(10-15.5)/36.8)) = 1/(1+exp(0.149457)) = 1/2.161200 = 0.462706
    product = 0.131078 -> RR = exp(0.131078) = 1.14006"""
    p = crf.gemm_params("NCD+LRI", ">25")
    assert crf.gemm_rr(12.4, p) == pytest.approx(1.14006, abs=2e-5)


def test_gemm_hand_value_second_point_35():
    """PM2.5 = 35 -> z = 32.6: theta*ln(32.6/1.6+1)=0.1430*ln(21.375)=0.1430*3.062 ..
    ln(21.375)=3.061936; *0.1430 = 0.437868; weight=1/(1+exp(-(32.6-15.5)/36.8))
    = 1/(1+exp(-0.464674)) = 1/1.628270 = 0.614143; product 0.268919; RR=1.30855"""
    p = crf.gemm_params("NCD+LRI", ">25")
    assert crf.gemm_rr(35.0, p) == pytest.approx(1.30855, abs=3e-5)


def test_gemm_counterfactual_and_monotone():
    p = crf.gemm_params("NCD+LRI", ">25")
    for c in (0.0, 1.0, 2.4):
        assert crf.gemm_rr(c, p) == 1.0
    cs = np.linspace(2.4, 120, 400)
    rr = crf.gemm_rr(cs, p)
    assert np.all(np.diff(rr) > 0)
    assert np.all(rr[1:] > 1.0)


def test_gemm_bounds_scale_log_rr_by_theta_ratio():
    """Uncertainty is attributed entirely to theta (Methods), so
    ln RR_bound = ln RR * (theta +- 1.96 SE)/theta at every concentration."""
    p = crf.gemm_params("NCD+LRI", ">25")
    c = np.array([5.0, 12.4, 35.0, 80.0])
    base = np.log(crf.gemm_rr(c, p))
    for bound, sign in (("low", -1), ("high", +1)):
        ratio = (0.1430 + sign * 1.96 * 0.01807) / 0.1430
        assert np.log(crf.gemm_rr(c, p, bound=bound)) == pytest.approx(base * ratio, rel=1e-12)
    assert np.all(crf.gemm_rr(c, p, bound="low") < crf.gemm_rr(c, p))
    assert np.all(crf.gemm_rr(c, p) < crf.gemm_rr(c, p, bound="high"))


def test_gemm_rejects_bad_input():
    p = crf.gemm_params("NCD+LRI", ">25")
    with pytest.raises(ValueError):
        crf.gemm_rr(float("nan"), p)
    with pytest.raises(ValueError):
        crf.gemm_rr(-1.0, p)
    with pytest.raises(ValueError):
        crf.gemm_rr(10.0, p, bound="p50")


# --------------------------------------------------------------------------
# 3. Burden
# --------------------------------------------------------------------------
def test_paf():
    assert crf.paf(1.25) == pytest.approx(0.2, rel=1e-12)
    assert crf.paf(1.0) == 0.0
    with pytest.raises(ValueError):
        crf.paf(0.0)


def test_ozone_deaths_hand_value():
    """pop 1e6, resp. rate 5e-4 /person/yr, +1 ppb:
    1-exp(-ln1.12/10) = 1-1.12^-0.1 = 0.0112690 -> 1e6*5e-4*0.011269 = 5.6345"""
    d = crf.ozone_deaths(delta_ppb=1.0, population=1e6, baseline_rate=5e-4)
    assert d["central"] == pytest.approx(5.6345, rel=2e-4)
    assert d["low"] < d["central"] < d["high"]
    # low/high from 1.08/1.16 on the same increment
    assert d["low"] == pytest.approx(1e6 * 5e-4 * (1 - 1.08 ** -0.1), rel=1e-9)
    assert d["high"] == pytest.approx(1e6 * 5e-4 * (1 - 1.16 ** -0.1), rel=1e-9)


def test_ozone_deaths_zero_scaling_and_array():
    zero = crf.ozone_deaths(delta_ppb=np.zeros(4), population=np.full(4, 1e5), baseline_rate=4e-4)
    assert all(np.all(v == 0.0) for v in zero.values())
    one = crf.ozone_deaths(np.full(4, 0.2), np.full(4, 1e5), 4e-4)
    dbl_pop = crf.ozone_deaths(np.full(4, 0.2), np.full(4, 2e5), 4e-4)
    dbl_rate = crf.ozone_deaths(np.full(4, 0.2), np.full(4, 1e5), 8e-4)
    for k in one:
        assert dbl_pop[k] == pytest.approx(2 * one[k], rel=1e-12)
        assert dbl_rate[k] == pytest.approx(2 * one[k], rel=1e-12)


def test_pm_deaths_matches_marginal_derivative_for_small_increment():
    """Attributable deaths change = y0*P*d(1-1/RR)/dc*dc = y0*P*(dlnRR/dc)/RR*dc.
    dlnRR/dc analytic (independent of the function under test):
    theta*[ w/(z+alpha) + ln(z/alpha+1)*w*(1-w)/nu ], w = logistic((z-mu)/nu);
    RR evaluated directly from the SI formula."""
    theta, alpha, mu, nu = 0.1430, 1.6, 15.5, 36.8
    c_total, dc = 20.0, 1e-4
    z = c_total - 2.4
    w = 1.0 / (1.0 + math.exp(-(z - mu) / nu))
    rr = math.exp(theta * math.log(z / alpha + 1) * w)
    slope = theta * (w / (z + alpha) + math.log(z / alpha + 1) * w * (1 - w) / nu) / rr
    pop, rate = 1e6, 8e-3
    d = crf.pm25_deaths(delta_ugm3=dc, background_ugm3=c_total - dc, population=pop, baseline_rate=rate)
    assert d["central"] == pytest.approx(pop * rate * slope * dc, rel=2e-3)


def test_pm_deaths_depends_on_background_concentration():
    """GEMM is nonlinear: same increment at a higher background gives a
    different answer (and below the counterfactual part of the step is free)."""
    kw = dict(delta_ugm3=1.0, population=1e6, baseline_rate=8e-3)
    low_bg = crf.pm25_deaths(background_ugm3=3.0, **kw)["central"]
    mid_bg = crf.pm25_deaths(background_ugm3=12.0, **kw)["central"]
    assert low_bg != mid_bg
    # background fully below the counterfactual and increment too small to cross it
    zero = crf.pm25_deaths(background_ugm3=0.5, delta_ugm3=1.0, population=1e6, baseline_rate=8e-3)
    assert zero["central"] == 0.0


def test_pm_deaths_zero_and_negative_increment():
    z = crf.pm25_deaths(delta_ugm3=np.zeros(3), background_ugm3=np.full(3, 10.0),
                        population=np.full(3, 1e5), baseline_rate=8e-3)
    assert all(np.all(v == 0.0) for v in z.values())
    # a reduction in PM gives a negative burden (avoided deaths), not clipped
    neg = crf.pm25_deaths(-1.0, 10.0, 1e5, 8e-3)
    assert neg["central"] < 0


def test_pm_deaths_bounds_ordered():
    d = crf.pm25_deaths(0.3, 9.0, 1e6, 8e-3)
    assert 0 < d["low"] < d["central"] < d["high"]


def test_validation_of_burden_inputs():
    with pytest.raises(ValueError):
        crf.ozone_deaths(1.0, -5.0, 1e-3)               # negative population
    with pytest.raises(ValueError):
        crf.ozone_deaths(1.0, 1e5, 0.05 * 100)          # rate > 1 (per-100k mistake)
    with pytest.raises(ValueError):
        crf.ozone_deaths(float("nan"), 1e5, 1e-3)
    with pytest.raises(ValueError):
        crf.ozone_deaths(np.ones(3), np.ones(4) * 1e5, 1e-3)   # shape mismatch
    with pytest.raises(ValueError):
        crf.pm25_deaths(1.0, -3.0, 1e5, 1e-3)           # negative background


def test_per_100k_helper():
    assert crf.per_100k_to_rate(40.9) == pytest.approx(4.09e-4, rel=1e-12)


# --------------------------------------------------------------------------
# 4. ADR 0006 guard and per-structure helper
# --------------------------------------------------------------------------
def _structure(scale=1.0):
    pop = np.array([1e6, 2e5, 5e4])
    return dict(
        delta_o3_ppb=scale * np.array([0.10, 0.02, 0.01]),
        delta_pm25_ugm3=scale * np.array([0.05, 0.01, 0.002]),
        background_pm25_ugm3=np.array([10.0, 6.0, 4.0]),
        population=pop,
        resp_rate=np.array([6e-4, 5e-4, 4e-4]),
        nclri_rate=np.array([8e-3, 7e-3, 6e-3]),
    )


def test_structure_mortality_total_is_sum_of_parts_with_bounds():
    r = crf.structure_mortality(**_structure())
    for b in ("low", "central", "high"):
        assert r["total"][b] == pytest.approx(r["ozone"][b] + r["pm25"][b], rel=1e-12)
        assert r["ozone"][b] == pytest.approx(
            crf.ozone_deaths(_structure()["delta_o3_ppb"], _structure()["population"],
                             _structure()["resp_rate"])[b].sum(), rel=1e-12)
    assert r["total"]["low"] < r["total"]["central"] < r["total"]["high"]


def test_structure_mortality_rejects_health_weighted_input():
    with pytest.raises(ValueError, match="ADR 0006"):
        crf.structure_mortality(**_structure(), sensitivity_is_health_weighted=True)


def test_compare_structures_uses_same_bound_for_both():
    a = crf.structure_mortality(**_structure(1.0))
    b = crf.structure_mortality(**_structure(0.5))
    diff = crf.compare_structures(a, b)
    for bound in ("low", "central", "high"):
        assert diff["total"][bound] == pytest.approx(a["total"][bound] - b["total"][bound], rel=1e-12)
    # 'low' of the difference is NOT low(a) - high(b)
    assert diff["total"]["low"] != pytest.approx(a["total"]["low"] - b["total"]["high"])


def test_compare_structures_can_be_negative():
    a = crf.structure_mortality(**_structure(0.5))
    b = crf.structure_mortality(**_structure(1.0))
    assert crf.compare_structures(a, b)["total"]["central"] < 0


# --------------------------------------------------------------------------
# 5. Population-weighted sum check (Progress diagram stage 8)
# --------------------------------------------------------------------------
def test_population_weighted_sum_check_passes_on_small_increments():
    s = _structure()
    res = crf.population_weighted_sum_check(
        delta_o3_ppb=s["delta_o3_ppb"], delta_pm25_ugm3=s["delta_pm25_ugm3"],
        background_pm25_ugm3=s["background_pm25_ugm3"], population=s["population"],
        resp_rate=s["resp_rate"], nclri_rate=s["nclri_rate"])
    assert res["passed"] is True
    assert res["ozone_rel_diff"] < 1e-3
    assert res["pm25_rel_diff"] < 1e-2
    assert res["population_total"] == pytest.approx(1.25e6)


def test_population_weighted_sum_check_detects_wrong_burden():
    s = _structure()
    with pytest.raises(AssertionError):
        crf.population_weighted_sum_check(
            delta_o3_ppb=s["delta_o3_ppb"], delta_pm25_ugm3=s["delta_pm25_ugm3"],
            background_pm25_ugm3=s["background_pm25_ugm3"], population=s["population"],
            resp_rate=s["resp_rate"], nclri_rate=s["nclri_rate"],
            burden={"ozone": 2.0, "pm25": 1.0}, raise_on_fail=True)
    res = crf.population_weighted_sum_check(
        delta_o3_ppb=s["delta_o3_ppb"], delta_pm25_ugm3=s["delta_pm25_ugm3"],
        background_pm25_ugm3=s["background_pm25_ugm3"], population=s["population"],
        resp_rate=s["resp_rate"], nclri_rate=s["nclri_rate"],
        burden={"ozone": 2.0, "pm25": 1.0})
    assert res["passed"] is False


def test_ozone_linearised_sum_identity_exact():
    """sum_i y0_i*beta*P_i*dC_i computed by hand on 2 cells:
    cell1 1e6*6e-4*0.10=60, cell2 2e5*5e-4*0.02=2 -> 62 * beta(0.01133287)=0.70264"""
    s = _structure()
    lin = crf.ozone_linearised_deaths(s["delta_o3_ppb"][:2], s["population"][:2], s["resp_rate"][:2])
    assert lin["central"] == pytest.approx(0.70264, rel=1e-4)


# --------------------------------------------------------------------------
# 6. Data files
# --------------------------------------------------------------------------
def test_gemm_table_shape_and_age_monotone():
    """42 data rows: NCD+LRI/IHD/Stroke x 13 (>25 + 11 five-year midpoints 27.5-77.5 + 85), COPD, Lung Cancer, LRI."""
    import csv
    from pathlib import Path
    p = Path(crf.__file__).resolve().parent.parent / "data" / "crf" / "gemm_table_s2.csv"
    rows = list(csv.DictReader(l for l in open(p) if not l.startswith("#")))
    assert len(rows) == 42
    for cause in ("NCD+LRI", "IHD", "Stroke"):
        assert sum(r["cause"] == cause for r in rows) == 13
    # NCD+LRI theta falls with age from 27.5 onward (SI: CV risk declines with age)
    th = [float(r["with_china_theta"]) for r in rows if r["cause"] == "NCD+LRI" and r["age_bin"] != ">25"]
    assert all(a > b for a, b in zip(th, th[1:]))


def test_baseline_mortality_snapshot_matches_cdc_api_output():
    """data/crf/nchs_leading_causes_us_2014_2017.json is the verbatim response of
    data.cdc.gov/resource/bi63-dtpu.json (see docs/crf-sources.md).  2017 CLRD
    row as returned by the API on 2026-11-23: 160201 deaths, AADR 40.9/100k."""
    import json
    from pathlib import Path
    p = Path(crf.__file__).resolve().parent.parent / "data" / "crf" / "nchs_leading_causes_us_2014_2017.json"
    rows = json.loads(p.read_text())
    r = next(x for x in rows if x["year"] == "2017" and x["cause_name"] == "CLRD")
    assert (int(r["deaths"]), float(r["aadr"])) == (160201, 40.9)
    assert crf.per_100k_to_rate(float(r["aadr"])) == pytest.approx(4.09e-4)
