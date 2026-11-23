"""
NW-60: calibration of the frequency-vs-gauge relationship from T-100 segments (gauge_fit.py).

Scientific contract
-------------------
Input  one row per directional T-100 segment: origin, dest, band, deps (departures), seats
       (total seats), pax (total passengers) over a period of ``days`` days.
Model  within each (origin, stage-length band) group,
           ln(seats per departure) = a_(origin,band) + beta_band * ln(pax per day) + e
           ln(load factor)         = c_(origin,band) + gamma_band * ln(pax per day) + e
       estimated by weighted least squares on within-group deviations (weights = departures).
       beta is the gauge (seats) elasticity, gamma the load-factor elasticity, and
       1 - beta - gamma the frequency elasticity because pax = deps x seats/dep x LF.
       Standard errors: bootstrap over origins (clusters).

Expected values come from a known data-generating process (a power law with origin effects)
or a hand calculation, never from the function under test.

Mistakes each test should catch
-------------------------------
  A. origin effects not removed (pooled OLS): slope biased when big origins fly bigger
     aircraft AND carry more traffic,
  B. weights not departures / LF and seats mixed up,
  C. thin bands given their own noisy slope, or a band with no data silently given one,
  D. elasticities outside beta, gamma >= 0, beta + gamma <= 1 leaking into the parameters,
  E. LF range not the departure-weighted percentile,
  F. non-deterministic bootstrap, bootstrap that ignores clustering,
  G. skill statistic that is not zero for a null response.
"""
from __future__ import annotations

import math
import pathlib
import sys

import numpy as np
import pandas as pd
import pytest

_SRC = pathlib.Path(__file__).resolve().parent.parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import gauge_fit as gf  # noqa: E402

DAYS = 90.0
EDGES = (250.0, 500.0, 750.0)         # bands 0..3


def _seg(origin, dest, q_day, spd, lf, deps, band=1):
    """A segment with pax/day = q_day, seats per departure = spd, load factor = lf."""
    seats = spd * deps
    return dict(origin=origin, dest=dest, band=band, deps=deps, seats=seats, pax=q_day * DAYS)


def _power_law(beta, gamma, n_origins, per_origin, seed, band=1, origin_shift=1.0, noise=0.0, tag=""):
    """spd = exp(3.5 + 0.8 e + beta x), LF = 0.5 exp(gamma (x - 5)) (< 1 for gamma <= 0.2);
    x = ln(pax/day) ~ N(5 + shift e, 1)."""
    rng = np.random.default_rng(seed)
    rows = []
    for o in range(n_origins):
        e = rng.normal(0.0, 0.5)
        for k in range(per_origin):
            x = rng.normal(5.0 + origin_shift * e, 1.0)
            spd = math.exp(3.5 + 0.8 * e + beta * x + rng.normal(0, noise))
            lf = 0.5 * math.exp(gamma * (x - 5.0))
            pax = math.exp(x) * DAYS
            seats = pax / lf
            rows.append(dict(origin=f"{tag}O{o}", dest=f"{tag}D{o}_{k}", band=band,
                             deps=seats / spd, seats=seats, pax=pax))
    return pd.DataFrame(rows)


def test_recovers_known_elasticities_exactly_with_correlated_origin_effects():
    df = _power_law(0.3, 0.05, 60, 6, seed=5)
    fit = gf.fit_band(df, days=DAYS, n_boot=0)
    assert fit["seats_elasticity"] == pytest.approx(0.3, abs=1e-9)
    assert fit["lf_elasticity"] == pytest.approx(0.05, abs=1e-9)
    assert fit["seats_within_r2"] == pytest.approx(1.0, abs=1e-9)
    assert fit["lf_within_r2"] == pytest.approx(1.0, abs=1e-9)
    assert fit["freq_elasticity"] == pytest.approx(1.0 - 0.3 - 0.05, abs=1e-9)


def test_pooled_ols_is_biased_by_origin_effects_but_the_within_estimator_is_not():
    """Mistake A.  The origin effect raises seats and traffic together (shift 1.5, loading 1.0)."""
    df = _power_law(0.3, 0.0, 80, 6, seed=11, origin_shift=1.5)
    x = np.log(df.pax / DAYS)
    y = np.log(df.seats / df.deps)
    pooled = np.polyfit(x, y, 1)[0]
    assert pooled > 0.45                                  # the bias the within estimator must avoid
    fit = gf.fit_band(df, days=DAYS, n_boot=0)
    assert fit["seats_elasticity"] == pytest.approx(0.3, abs=1e-9)


def test_weights_are_departures_hand_value_two_origins():
    """Origin O1: pax/day 100 and 400, seats/dep 50 and 100, deps 10 and 30.
    Origin O2: pax/day 10 and 40, seats/dep 40 and 40 (flat), deps 1 and 1.
    Weighted within-origin deviations, with L = ln 2 (so ln 4 = 2L):
      O1: wbar 40.  x-deviations: -0.75 ln4, +0.25 ln4.  y-deviations: -0.75 L, +0.25 L.
          Sxy = 10*0.75*0.75 + 30*0.25*0.25 = 7.5 (in units ln4 x L);  Sxx = 7.5 (ln4)^2.
      O2: x deviations -0.5 ln4, +0.5 ln4 ; y deviations 0:  Sxy = 0 ; Sxx = 0.5 (ln4)^2.
    beta = 7.5 L ln4 / (8 (ln4)^2) = 7.5 L / (8 x 2 L) = 0.46875.
    Unweighted (all weights 1) would instead give a different number (checked below)."""
    rows = [_seg("O1", "a", 100, 50, .8, 10), _seg("O1", "b", 400, 100, .8, 30),
            _seg("O2", "c", 10, 40, .8, 1), _seg("O2", "d", 40, 40, .8, 1)]
    df = pd.DataFrame(rows)
    fit = gf.fit_band(df, days=DAYS, n_boot=0)
    assert fit["seats_elasticity"] == pytest.approx(0.46875, abs=1e-12)
    # Same seats/departure and traffic, equal departures everywhere: O1 deviations are -+0.5 ln4
    # (x) and -+0.5 L (y): Sxy = 0.5 ln4 L, Sxx = 0.5 (ln4)^2; O2: Sxy = 0, Sxx = 0.5 (ln4)^2
    # -> beta = 0.5 ln4 L / (1.0 (ln4)^2) = 0.25.
    eq = df.assign(seats=df.seats / df.deps * 5.0, deps=5.0)
    assert gf.fit_band(eq, days=DAYS, n_boot=0)["seats_elasticity"] == pytest.approx(0.25, abs=1e-12)


def test_lf_and_seats_elasticities_are_not_swapped():
    """Mistake B.  Seats flat in traffic (beta 0), LF rising (gamma 0.2)."""
    df = _power_law(0.0, 0.2, 40, 5, seed=9)
    fit = gf.fit_band(df, days=DAYS, n_boot=0)
    assert fit["seats_elasticity"] == pytest.approx(0.0, abs=1e-9)
    assert fit["lf_elasticity"] == pytest.approx(0.2, abs=1e-9)


def test_bootstrap_se_is_deterministic_positive_and_covers_the_truth():
    df = _power_law(0.3, 0.05, 50, 5, seed=1, noise=0.2)
    a = gf.fit_band(df, days=DAYS, n_boot=80, seed=1)
    b = gf.fit_band(df, days=DAYS, n_boot=80, seed=1)
    assert a == b
    assert a["seats_se"] > 0.0 and a["lf_se"] >= 0.0
    assert abs(a["seats_elasticity"] - 0.3) < 4 * a["seats_se"]
    assert gf.fit_band(df, days=DAYS, n_boot=0)["seats_se"] is None


def test_singleton_origins_do_not_contribute_and_counts_are_reported():
    rows = []
    for o, xs in (("A", (3.0, 4.0)), ("B", (3.5, 4.5))):
        for i, x in enumerate(xs):
            rows.append(dict(origin=o, dest=f"{o}{i}", band=1, deps=50.0, seats=50 * math.exp(3 + 0.2 * x),
                             pax=math.exp(x) * DAYS))
    rows.append(dict(origin="Z", dest="Z0", band=1, deps=10.0, seats=1000.0, pax=800.0))   # singleton
    fit = gf.fit_band(pd.DataFrame(rows), days=DAYS, n_boot=0)
    assert fit["n_segments"] == 4 and fit["n_origins"] == 2
    assert fit["seats_elasticity"] == pytest.approx(0.2, abs=1e-9)


def test_thin_bands_are_merged_into_the_band_below_and_never_get_their_own_slope():
    """Mistake C.  Bands 0 and 1 are well populated (true beta 0.4 / 0.2); band 2 has 3 usable
    segments; band 3 none.  With min_segments=20 the groups are [0], [1,2,3]: bands 2 and 3 use the
    pooled fit of bands 1..3, which for an exact power law with the same beta is exactly 0.2."""
    df = pd.concat([_power_law(0.4, 0.0, 30, 4, 21, band=0, tag="a"),
                    _power_law(0.2, 0.0, 30, 4, 22, band=1, tag="b"),
                    _power_law(0.2, 0.0, 1, 3, 23, band=2, tag="c")], ignore_index=True)
    out = gf.fit_all_bands(df, EDGES, days=DAYS, min_segments=20, n_boot=0)
    b = out["bands"]
    assert [x["band"] for x in b] == [0, 1, 2, 3]
    assert b[0]["seats_elasticity"] == pytest.approx(0.4, abs=1e-9) and b[0]["merged_with"] == [0]
    for k in (1, 2, 3):
        assert b[k]["seats_elasticity"] == pytest.approx(0.2, abs=1e-9)
        assert b[k]["merged_with"] == [1, 2, 3]
    p = out["params"]
    assert p["seats_elasticity"] == pytest.approx([0.4, 0.2, 0.2, 0.2], abs=1e-9)
    assert len(p["lf_range"]) == 4 and all(0 < lo <= hi <= 1 for lo, hi in p["lf_range"])
    assert p["band_edges_nm"] == list(EDGES)


def test_admissible_region_clamping_is_reported():
    """Mistake D.  beta, gamma >= 0 and beta + gamma <= 1 (frequency elasticity >= 0)."""
    (b, g), notes = gf.admissible(1.2, 0.3)
    assert b + g == pytest.approx(1.0) and b == pytest.approx(0.8) and g == pytest.approx(0.2) and notes
    (b, g), notes = gf.admissible(-0.1, 0.02)
    assert (b, g) == (0.0, 0.02) and notes
    (b, g), notes = gf.admissible(0.3, -0.05)
    assert (b, g) == (0.3, 0.0) and notes
    (b, g), notes = gf.admissible(0.3, 0.05)
    assert (b, g) == (0.3, 0.05) and not notes


def test_lf_range_is_the_departure_weighted_percentile():
    """Mistake E.  LF 0.5 (1 dep), 0.8 (1 dep), 0.9 (98 deps): weighted CDF .01, .02, 1.0, so the
    5th and 95th weighted percentiles are both 0.9 (an unweighted one would give ~0.5-0.8)."""
    lo, hi = gf.weighted_range(np.array([0.5, 0.8, 0.9]), np.array([1.0, 1.0, 98.0]), 0.05, 0.95)
    assert lo == pytest.approx(0.9) and hi == pytest.approx(0.9)
    lo, hi = gf.weighted_range(np.array([0.8, 0.5, 0.7, 0.6]), np.ones(4), 0.0, 1.0)
    assert (lo, hi) == (0.5, 0.8)


def test_anchored_skill_is_one_for_an_exact_law_and_zero_for_a_null_response():
    """Mistake G.  Leave-one-out inside (origin, band): predict a held-out segment from the mean
    of the others.  Exact law + true slope: error 0 -> skill 1.  Slope 0 (null): skill 0."""
    df = _power_law(0.3, 0.05, 40, 5, seed=4)
    s_true = gf.anchored_skill(df, days=DAYS, seats_elasticity={1: 0.3}, lf_elasticity={1: 0.05})
    assert s_true["seats_skill"] == pytest.approx(1.0, abs=1e-9)
    assert s_true["lf_skill"] == pytest.approx(1.0, abs=1e-9)
    s_null = gf.anchored_skill(df, days=DAYS, seats_elasticity={1: 0.0}, lf_elasticity={1: 0.0})
    assert s_null["seats_skill"] == pytest.approx(0.0, abs=1e-12)
    assert s_null["lf_skill"] == pytest.approx(0.0, abs=1e-12)
    s_wrong = gf.anchored_skill(df, days=DAYS, seats_elasticity={1: 0.9}, lf_elasticity={1: 0.0})
    assert s_wrong["seats_skill"] < 0.0           # a badly wrong slope is worse than no response


def test_invalid_inputs_rejected():
    df = _power_law(0.3, 0.05, 10, 3, seed=2)
    with pytest.raises(ValueError):
        gf.fit_band(df.assign(pax=-1.0), days=DAYS, n_boot=0)
    with pytest.raises(ValueError):
        gf.fit_band(df, days=0.0, n_boot=0)
    with pytest.raises(ValueError):
        gf.fit_band(df.iloc[0:0], days=DAYS, n_boot=0)
    with pytest.raises(ValueError):
        gf.fit_band(df.assign(seats=0.0), days=DAYS, n_boot=0)
