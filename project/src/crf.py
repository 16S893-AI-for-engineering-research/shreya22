"""
Concentration-response functions (CRFs) for the health-burden stage (NW-44).

Independent of the adjoint: this module takes *concentration changes* (from
exposure.py / NW-43) plus population and baseline mortality, and returns
premature-mortality estimates with CRF-parameter uncertainty bounds.  It does
not read adjoint output and does not know about pipeline.py / cli.py.

ADR 0006: the adjoint is believed to deliver raw sensitivities, not a
health-weighted cost function, so the CRFs are applied here, once.  Callers
that already know their sensitivities were health-weighted must say so via
``sensitivity_is_health_weighted=True`` and the call is refused.

Sources (all re-read from open full text / SI; see docs/crf-sources.md)
-----------------------------------------------------------------------
* Turner MC et al. (2016) Long-term ozone exposure and mortality in a large
  prospective study. Am J Respir Crit Care Med 193(10):1134-1142,
  doi:10.1164/rccm.201508-1633OC (PMC4872664).  Table 2, respiratory
  mortality (ICD-10 J00-J98), HR per 10 ppb annual-mean daily-8-h-max (MDA8)
  O3, hierarchical Bayesian space-time model, multipollutant (PM2.5-adjusted):
  1.12 (95% CI 1.08-1.16).  Single-pollutant (Table E6, quoted in the text):
  1.14 (1.10-1.18).
* Burnett R et al. (2018) Global estimates of mortality associated with
  long-term exposure to outdoor fine particulate matter. PNAS 115(38):
  9592-9597, doi:10.1073/pnas.1803222115 (PMC6156628).  SI Appendix Table S2
  (data/crf/gemm_table_s2.csv):
      GEMM(z) = exp{theta * log(z/alpha + 1) / (1 + exp(-(z - mu)/nu))},
      z = max(0, PM2.5 - 2.4 ug/m3)   [natural log].

Uncertainty
-----------
Only *CRF parameter* uncertainty is represented:
* Turner: the published 95% CI of the HR, on the log scale.
* GEMM: the paper attributes all ensemble uncertainty to theta (Methods), so
  bounds use theta +/- 1.96*SE(theta) with the shape parameters fixed.  The
  95% multiplier 1.96 is our (normal-approximation) choice, not a published
  number; the published global CI comes from bootstrap.
Baseline-rate, exposure and population uncertainty are NOT included.
"low"/"central"/"high" outputs for different pollutants/cells use the same
bound jointly (perfect correlation), which is the widest, most conservative
reading and the right one for differences between structures (the same CRF
parameters apply to both).
"""
from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional

import numpy as np

BOUNDS = ("low", "central", "high")
GEMM_COUNTERFACTUAL_UGM3 = 2.4          # Burnett 2018: lowest cohort exposure
Z95 = 1.96                              # normal-approx 95% multiplier (our choice)
_GEMM_CSV = Path(__file__).resolve().parent.parent / "data" / "crf" / "gemm_table_s2.csv"


def _check_bound(bound: str) -> str:
    if bound not in ("low", "central", "high"):
        raise ValueError(f"bound must be one of {BOUNDS}, got {bound!r}")
    return bound


def _finite(x, name: str) -> np.ndarray:
    a = np.asarray(x, dtype=float)
    if not np.all(np.isfinite(a)):
        raise ValueError(f"{name} contains non-finite values")
    return a


# --------------------------------------------------------------------------
# Turner et al. 2016 -- log-linear ozone CRF
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class LogLinearCRF:
    """RR(dC) = HR ** (dC / per); HR bounds are the published 95% CI limits."""
    hr: float
    hr_low: float
    hr_high: float
    per: float
    unit: str
    outcome: str
    metric: str
    source: str

    def _hr(self, bound: str) -> float:
        return {"low": self.hr_low, "central": self.hr, "high": self.hr_high}[_check_bound(bound)]

    def beta(self, bound: str = "central") -> float:
        """Log-hazard per unit concentration (per ppb for ozone)."""
        return math.log(self._hr(bound)) / self.per

    def rr(self, delta, bound: str = "central"):
        """Relative risk for a concentration *increment* ``delta`` (same unit)."""
        d = _finite(delta, "delta")
        return np.exp(self.beta(bound) * d) if d.ndim else float(np.exp(self.beta(bound) * d))

    def rr_at(self, concentration, counterfactual: float, bound: str = "central"):
        """RR at an absolute concentration relative to a threshold/counterfactual."""
        c = _finite(concentration, "concentration")
        return self.rr(np.maximum(c - counterfactual, 0.0), bound)


TURNER_2016_RESP_TWO_POLLUTANT = LogLinearCRF(
    hr=1.12, hr_low=1.08, hr_high=1.16, per=10.0, unit="ppb",
    outcome="respiratory mortality (ICD-10 J00-J98)",
    metric="annual-mean daily 8-h max O3 (HBM), PM2.5-adjusted model",
    source="Turner et al. 2016 AJRCCM 193:1134, Table 2",
)
TURNER_2016_RESP_SINGLE_POLLUTANT = LogLinearCRF(
    hr=1.14, hr_low=1.10, hr_high=1.18, per=10.0, unit="ppb",
    outcome="respiratory mortality (ICD-10 J00-J98)",
    metric="annual-mean daily 8-h max O3 (HBM), single-pollutant model",
    source="Turner et al. 2016 AJRCCM 193:1134, text (Table E6)",
)


# --------------------------------------------------------------------------
# GEMM (Burnett et al. 2018)
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class GemmParams:
    cause: str
    age_bin: str
    with_china_cohort: bool
    theta: float
    se_theta: float
    alpha: float
    mu: float
    nu: float
    counterfactual: float = GEMM_COUNTERFACTUAL_UGM3

    def theta_for(self, bound: str) -> float:
        b = _check_bound(bound)
        if b == "central":
            return self.theta
        return self.theta + (Z95 if b == "high" else -Z95) * self.se_theta


def _age_key(age_bin) -> str:
    if isinstance(age_bin, (int, float)):
        return f"{age_bin:g}"
    return str(age_bin)


def _load_gemm_table(path: Path = _GEMM_CSV) -> Dict[tuple, list]:
    table: Dict[tuple, list] = {}
    with open(path, newline="") as f:
        rows = csv.reader(line for line in f if not line.startswith("#"))
        header = next(rows)
        for r in rows:
            rec = dict(zip(header, r))
            table[(rec["cause"], rec["age_bin"])] = rec
    return table


def gemm_params(cause: str = "NCD+LRI", age_bin=">25",
                with_china_cohort: bool = True) -> GemmParams:
    """Look up SI Table S2.  ``age_bin`` is '>25' (all adults) or a 5-year-bin
    midpoint ('27.5', ..., '77.5', '85')."""
    table = _load_gemm_table()
    key = (cause, _age_key(age_bin))
    if key not in table:
        raise KeyError(f"no GEMM row for cause={cause!r}, age_bin={age_bin!r}")
    rec = table[key]
    pre = "with_china_" if with_china_cohort else "no_china_"
    if rec[pre + "theta"] == "":
        raise ValueError(f"GEMM {cause} has no parameters without the Chinese male cohort (NA in SI Table S2)")
    return GemmParams(cause=cause, age_bin=_age_key(age_bin), with_china_cohort=with_china_cohort,
                      theta=float(rec[pre + "theta"]), se_theta=float(rec[pre + "se_theta"]),
                      alpha=float(rec[pre + "alpha"]), mu=float(rec[pre + "mu"]),
                      nu=float(rec[pre + "nu"]))


def _gemm_transform(c, p: GemmParams) -> np.ndarray:
    """T(z) = log(z/alpha + 1) / (1 + exp(-(z-mu)/nu)), z = max(0, c - cf)."""
    c = _finite(c, "PM2.5 concentration")
    if np.any(c < 0):
        raise ValueError("PM2.5 concentration must be >= 0")
    z = np.maximum(c - p.counterfactual, 0.0)
    return np.log(z / p.alpha + 1.0) / (1.0 + np.exp(-(z - p.mu) / p.nu))


def gemm_rr(concentration, params: GemmParams, bound: str = "central"):
    """GEMM hazard ratio at PM2.5 ``concentration`` (ug/m3) vs. the 2.4 counterfactual."""
    theta = params.theta_for(bound)
    out = np.exp(theta * _gemm_transform(concentration, params))
    return float(out) if out.ndim == 0 else out


# --------------------------------------------------------------------------
# Burden
# --------------------------------------------------------------------------
def paf(rr) -> np.ndarray:
    """Population attributable fraction 1 - 1/RR (Burnett SI: PAF = 1 - 1/RR)."""
    r = _finite(rr, "rr")
    if np.any(r <= 0):
        raise ValueError("relative risk must be > 0")
    out = 1.0 - 1.0 / r
    return float(out) if out.ndim == 0 else out


def per_100k_to_rate(rate_per_100k):
    """CDC WONDER/NCHS rates are per 100,000; the functions here take per-person."""
    return np.asarray(rate_per_100k, dtype=float) / 1e5 if np.ndim(rate_per_100k) else float(rate_per_100k) / 1e5


def _prep(population, baseline_rate, *fields):
    arrs = [_finite(x, n) for n, x in fields]
    pop = _finite(population, "population")
    rate = _finite(baseline_rate, "baseline_rate")
    if np.any(pop < 0):
        raise ValueError("population must be >= 0")
    if np.any(rate < 0) or np.any(rate > 1):
        raise ValueError("baseline_rate must be a per-person annual rate in [0, 1] "
                         "(did you pass a per-100,000 rate?)")
    try:
        np.broadcast_shapes(pop.shape, rate.shape, *[a.shape for a in arrs])
    except ValueError as e:
        raise ValueError(f"input shapes do not broadcast: {e}") from None
    return arrs, pop, rate


def ozone_deaths(delta_ppb, population, baseline_rate,
                 crf: LogLinearCRF = TURNER_2016_RESP_TWO_POLLUTANT) -> Dict[str, np.ndarray]:
    """Respiratory deaths attributable to an ozone *change* ``delta_ppb``.

    deaths = P * y0 * (1 - 1/RR(delta)); log-linear, so no background needed.
    Negative delta gives negative deaths (avoided).  No threshold is applied
    (Turner reports a suggestive 35 ppb threshold for respiratory mortality
    for year-round O3 only; we take the more conservative no-threshold form
    -- flagged in docs/crf-sources.md).
    """
    (d,), pop, rate = _prep(population, baseline_rate, ("delta_ppb", delta_ppb))
    return {b: pop * rate * (1.0 - 1.0 / crf.rr(d, b)) for b in BOUNDS}


def pm25_deaths(delta_ugm3, background_ugm3, population, baseline_rate,
                params: Optional[GemmParams] = None) -> Dict[str, np.ndarray]:
    """NCD+LRI deaths attributable to a PM2.5 *change* on top of a background.

    deaths = P * y0 * [ (1 - 1/RR(C0+dC)) - (1 - 1/RR(C0)) ]
           = P * y0 * (1/RR(C0) - 1/RR(C0+dC)).
    ``baseline_rate`` is the observed all-cause-adult NCD+LRI rate (it already
    contains the existing PM burden), as in Burnett et al. SI.  GEMM is
    nonlinear, so the background concentration matters.
    """
    p = params or gemm_params("NCD+LRI", ">25")
    (d, bg), pop, rate = _prep(population, baseline_rate,
                               ("delta_ugm3", delta_ugm3), ("background_ugm3", background_ugm3))
    if np.any(bg < 0):
        raise ValueError("background PM2.5 must be >= 0")
    if np.any(bg + d < 0):
        raise ValueError("background + delta PM2.5 must be >= 0")
    return {b: pop * rate * (1.0 / np.asarray(gemm_rr(bg, p, b)) - 1.0 / np.asarray(gemm_rr(bg + d, p, b)))
            for b in BOUNDS}


def _tot(d: Dict[str, np.ndarray]) -> Dict[str, float]:
    return {b: float(np.sum(v)) for b, v in d.items()}


def structure_mortality(delta_o3_ppb, delta_pm25_ugm3, background_pm25_ugm3, population,
                        resp_rate, nclri_rate, *, ozone_crf: LogLinearCRF = TURNER_2016_RESP_TWO_POLLUTANT,
                        gemm: Optional[GemmParams] = None,
                        sensitivity_is_health_weighted: bool = False) -> Dict[str, Dict[str, float]]:
    """Premature deaths for one network structure, summed over cells, with
    low/central/high from CRF parameter bounds.  ``population`` must be the
    exposed adult population matching the baseline rates' age range."""
    if sensitivity_is_health_weighted:
        raise ValueError("ADR 0006: refusing to apply a CRF to sensitivities that are already "
                         "health-weighted (would double-apply health weighting)")
    oz = _tot(ozone_deaths(delta_o3_ppb, population, resp_rate, ozone_crf))
    pm = _tot(pm25_deaths(delta_pm25_ugm3, background_pm25_ugm3, population, nclri_rate, gemm))
    return {"ozone": oz, "pm25": pm, "total": {b: oz[b] + pm[b] for b in BOUNDS}}


def compare_structures(a: Dict[str, Dict[str, float]], b: Dict[str, Dict[str, float]]) -> Dict[str, Dict[str, float]]:
    """a - b per component and per bound (same bound on both sides, since the
    same CRF parameters apply to both structures).  May be negative."""
    return {k: {bd: a[k][bd] - b[k][bd] for bd in BOUNDS} for k in a}


# --------------------------------------------------------------------------
# Population-weighted sum check
# --------------------------------------------------------------------------
def ozone_linearised_deaths(delta_ppb, population, resp_rate,
                            crf: LogLinearCRF = TURNER_2016_RESP_TWO_POLLUTANT) -> Dict[str, float]:
    """Small-increment aggregate  sum_i y0_i * beta * P_i * dC_i  (= beta * y0 *
    population-integrated exposure), computed independently of ozone_deaths."""
    (d,), pop, rate = _prep(population, resp_rate, ("delta_ppb", delta_ppb))
    return {b: float(np.sum(pop * rate * d) * crf.beta(b)) for b in BOUNDS}


def gemm_dlogrr(concentration, params: GemmParams, bound: str = "central"):
    """d ln RR / d c (analytic), zero below the counterfactual."""
    c = _finite(concentration, "PM2.5 concentration")
    z = np.maximum(c - params.counterfactual, 0.0)
    w = 1.0 / (1.0 + np.exp(-(z - params.mu) / params.nu))
    s = w / (z + params.alpha) + np.log(z / params.alpha + 1.0) * w * (1.0 - w) / params.nu
    return np.where(c > params.counterfactual, params.theta_for(bound) * s, 0.0)


def population_weighted_sum_check(delta_o3_ppb, delta_pm25_ugm3, background_pm25_ugm3, population,
                                  resp_rate, nclri_rate, *, burden: Optional[Dict[str, float]] = None,
                                  gemm: Optional[GemmParams] = None,
                                  ozone_rtol: float = 2e-3, pm25_rtol: float = 1e-2,
                                  raise_on_fail: bool = False) -> dict:
    """Check that the cell-by-cell central burden equals the population-weighted
    aggregate computed independently from the linearised CRF.

    ``burden`` (optional) is a {"ozone": deaths, "pm25": deaths} total reported
    by a caller to be checked; if omitted the module's own totals are checked.
    Valid only for small increments (linearisation); a failure for large
    increments is expected and not a bug.
    """
    p = gemm or gemm_params("NCD+LRI", ">25")
    pop = _finite(population, "population")
    if burden is None:
        r = structure_mortality(delta_o3_ppb, delta_pm25_ugm3, background_pm25_ugm3, pop,
                                resp_rate, nclri_rate, gemm=p)
        burden = {"ozone": r["ozone"]["central"], "pm25": r["pm25"]["central"]}
    lin_o3 = ozone_linearised_deaths(delta_o3_ppb, pop, resp_rate)["central"]
    (d, bg), pop_b, rate = _prep(pop, nclri_rate, ("d", delta_pm25_ugm3), ("bg", background_pm25_ugm3))
    slope = gemm_dlogrr(bg, p) / np.asarray(gemm_rr(bg, p))
    lin_pm = float(np.sum(pop_b * rate * slope * d))

    def rel(x, ref):
        return abs(x - ref) / abs(ref) if ref != 0 else abs(x)

    o_diff, p_diff = rel(burden["ozone"], lin_o3), rel(burden["pm25"], lin_pm)
    passed = bool(o_diff <= ozone_rtol and p_diff <= pm25_rtol)
    res = {"passed": passed, "ozone_rel_diff": o_diff, "pm25_rel_diff": p_diff,
           "ozone_linearised": lin_o3, "pm25_linearised": lin_pm,
           "population_total": float(np.sum(pop))}
    if raise_on_fail and not passed:
        raise AssertionError(f"population-weighted sum check failed: {res}")
    return res
