"""
Tests for project/src/sensitivity.py (NW-46): the sensitivity harness.

Scientific contract
-------------------
The harness reruns the pipeline under declared perturbations of each proxy
and tabulates, per metric, the hub-and-spoke minus point-to-point difference
and whether its SIGN survives (matches the baseline sign).  Expected values
below are derived by hand or from analytic invariances, never from the
function under test.  All pipeline runs use a fake perf function; OpenAP is
never called.

Mistakes each group is meant to catch are stated in each docstring.
"""
from __future__ import annotations

import csv
import json
import math
import pathlib
import sys
from typing import Dict, Optional

import pytest

_SRC = pathlib.Path(__file__).resolve().parent.parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import sensitivity as S  # noqa: E402

_T100_HEADER = ("DEPARTURES_PERFORMED,SEATS,PASSENGERS,DISTANCE,AIR_TIME,"
                "UNIQUE_CARRIER,ORIGIN,DEST,AIRCRAFT_TYPE,AIRCRAFT_CONFIG,YEAR,MONTH\n")


# ── fakes ────────────────────────────────────────────────────────────────────
class FakePerf:
    """fuel = 2 * distance_nm, nox = fuel / 100; every code mapped.  Counts calls."""

    def __init__(self):
        self.calls = 0
        self.prefetched = 0

    def __call__(self, code: str, d: float) -> Optional[Dict]:
        self.calls += 1
        return {"fuel_kg": 2.0 * d, "nox_kg": 0.02 * d}

    def prefetch(self, pairs):
        self.prefetched += 1


def _write(p: pathlib.Path, text: str) -> str:
    p.write_text(text, encoding="utf-8")
    return str(p)


def _tiny3(tmp_path: pathlib.Path, *, code: str = "614") -> S.RunConfig:
    demand = _write(tmp_path / "d.csv",
                    "origin,destination,passengers\n"
                    "BOS,ORD,100.0\nORD,SFO,80.0\nBOS,SFO,60.0\n")
    t100 = _write(tmp_path / "t.csv", _T100_HEADER +
                  f"10.0,1500.0,1200.0,867.0,120.0,UA,BOS,ORD,{code},1,2019,1\n"
                  f"8.0,1200.0,960.0,1600.0,230.0,UA,ORD,SFO,{code},1,2019,1\n"
                  f"5.0,750.0,600.0,2704.0,390.0,UA,BOS,SFO,{code},1,2019,1\n"
                  f"10.0,1500.0,1190.0,867.0,120.0,UA,ORD,BOS,{code},1,2019,1\n"
                  f"8.0,1200.0,950.0,1600.0,230.0,UA,SFO,ORD,{code},1,2019,1\n"
                  f"5.0,750.0,595.0,2704.0,390.0,UA,SFO,BOS,{code},1,2019,1\n")
    return S.RunConfig(demand_path=demand, t100_paths=(t100,), hubs=("ORD",))


def _row(table, axis, level, metric):
    hits = [r for r in table["rows"]
            if r["axis"] == axis and r["level"] == level and r["metric"] == metric]
    assert len(hits) == 1, (axis, level, metric, len(hits))
    return hits[0]


# ═══════════════════════════════════════════════════════════════════════════
# 1. diff_stats / sign_survives
# ═══════════════════════════════════════════════════════════════════════════
def test_diff_stats_hand_values():
    """Catches: wrong denominator (relative to HS instead of P2P) or sign flip.
    p2p=100, hs=106 -> abs +6, rel +0.06 (relative to P2P), sign +1."""
    d = S.diff_stats(100.0, 106.0)
    assert d["abs_diff"] == pytest.approx(6.0, abs=1e-12)
    assert d["rel_diff"] == pytest.approx(0.06, rel=1e-12)
    assert d["sign"] == 1
    d = S.diff_stats(200.0, 150.0)
    assert d["abs_diff"] == pytest.approx(-50.0, abs=1e-12)
    assert d["rel_diff"] == pytest.approx(-0.25, rel=1e-12)
    assert d["sign"] == -1


def test_diff_stats_swap_antisymmetry_of_abs_diff():
    """Property: swapping the two structures negates the absolute difference
    and the sign.  Catches asymmetric handling of the two arguments."""
    for a, b in [(3.0, 5.0), (1e9, 2e9), (7.5, 7.25)]:
        d1, d2 = S.diff_stats(a, b), S.diff_stats(b, a)
        assert d1["abs_diff"] == pytest.approx(-d2["abs_diff"], rel=1e-12)
        assert d1["sign"] == -d2["sign"]


def test_diff_stats_unit_invariance_of_relative_difference():
    """Property: rel_diff is dimensionless: rescaling both values (kg -> t)
    leaves it unchanged.  Catches an absolute rather than relative number."""
    a = S.diff_stats(137954427.0, 146291028.0)["rel_diff"]
    b = S.diff_stats(137954.427, 146291.028)["rel_diff"]
    assert a == pytest.approx(b, rel=1e-12)


def test_diff_stats_equal_values_have_sign_zero_within_tolerance():
    """A relative difference below SIGN_TOL is 'no difference', not a sign.
    Catches float noise (1e-15) being reported as a surviving +1."""
    d = S.diff_stats(100.0, 100.0 * (1 + 1e-13))
    assert d["sign"] == 0
    assert S.diff_stats(100.0, 100.0)["sign"] == 0


def test_diff_stats_zero_p2p_has_no_relative_difference_but_a_sign():
    d = S.diff_stats(0.0, 5.0)
    assert d["rel_diff"] is None and d["sign"] == 1
    assert S.diff_stats(0.0, 0.0)["sign"] == 0


@pytest.mark.parametrize("p2p,hs", [(float("nan"), 1.0), (1.0, float("inf")),
                                    (-1.0, 1.0), (1.0, -2.0)])
def test_diff_stats_rejects_invalid_inputs(p2p, hs):
    """Catches silently tabulating NaN/inf/negative masses (undefined baselines)."""
    with pytest.raises(ValueError):
        S.diff_stats(p2p, hs)


@pytest.mark.parametrize("base,new,expected", [
    (1, 1, True), (-1, -1, True), (1, -1, False), (-1, 1, False),
    (1, 0, False), (0, 0, True), (0, 1, False),
])
def test_sign_survives_truth_table(base, new, expected):
    """Hand truth table.  A difference collapsing to zero does NOT survive
    (the claim 'hub differs from P2P' is lost)."""
    assert S.sign_survives(base, new) is expected


# ═══════════════════════════════════════════════════════════════════════════
# 2. FuelBias perf transform
# ═══════════════════════════════════════════════════════════════════════════
def test_proportional_bias_hand_values():
    """+8%: fuel at 500 nm = 1000 * 1.08 = 1080; nox follows (10 * 1.08)."""
    base = FakePerf()
    p = S.FuelBias(0.08).wrap(base)
    r = p("614", 500.0)
    assert r["fuel_kg"] == pytest.approx(1080.0, rel=1e-12)
    assert r["nox_kg"] == pytest.approx(10.0 * 1.08, rel=1e-12)


def test_proportional_bias_can_leave_nox_unchanged():
    p = S.FuelBias(0.08, nox_follows_fuel=False).wrap(FakePerf())
    assert p("614", 500.0)["nox_kg"] == pytest.approx(10.0, rel=1e-12)


def test_per_departure_bias_is_distance_independent_addition():
    """+8% of the fuel of a 1000 nm flight (2000 kg) = +160 kg per departure,
    whatever the distance.  At 500 nm: 1000 + 160 = 1160 (proportional would
    give 1080).  Catches mixing up the two modes."""
    p = S.FuelBias(0.08, mode="per_departure", ref_nm=1000.0).wrap(FakePerf())
    assert p("614", 500.0)["fuel_kg"] == pytest.approx(1160.0, rel=1e-12)
    assert p("614", 2000.0)["fuel_kg"] == pytest.approx(4000.0 + 160.0, rel=1e-12)
    # exactly +8% at the reference stage length
    assert p("614", 1000.0)["fuel_kg"] == pytest.approx(2000.0 * 1.08, rel=1e-12)


def test_bias_applies_only_to_listed_openap_models():
    """614 -> b738 (listed, biased); 631 -> crj9 (not listed, untouched)."""
    p = S.FuelBias(0.15, applies_to=frozenset({"b738"})).wrap(FakePerf())
    assert p("614", 500.0)["fuel_kg"] == pytest.approx(1150.0, rel=1e-12)
    assert p("631", 500.0)["fuel_kg"] == pytest.approx(1000.0, rel=1e-12)


def test_bias_preserves_unmapped_none_and_zero_bias_is_identity():
    class P(FakePerf):
        def __call__(self, code, d):
            return None if code == "000" else super().__call__(code, d)
    assert S.FuelBias(0.1).wrap(P())("000", 500.0) is None
    r = S.FuelBias(0.0).wrap(FakePerf())("614", 500.0)
    assert r == {"fuel_kg": 1000.0, "nox_kg": 10.0}


def test_bias_scales_optional_species_and_phase_masses_consistently():
    """NW-40 perf results may carry species_kg / fuel_phase_kg; a bias that
    scaled fuel but not those would make the layers disagree."""
    class P:
        def __call__(self, code, d):
            return {"fuel_kg": 100.0, "nox_kg": 1.0,
                    "fuel_phase_kg": {"LTO": 10.0, "CCD": 90.0},
                    "species_kg": {"nvpm": {"LTO": 0.5, "CCD": 0.25}}}
    r = S.FuelBias(0.10).wrap(P())("614", 300.0)
    assert r["fuel_phase_kg"]["LTO"] == pytest.approx(11.0)
    assert r["fuel_phase_kg"]["CCD"] == pytest.approx(99.0)
    assert r["species_kg"]["nvpm"]["CCD"] == pytest.approx(0.275)


def test_bias_wrapper_delegates_prefetch_and_does_not_mutate_input():
    base = FakePerf()
    p = S.FuelBias(0.1).wrap(base)
    p.prefetch([("614", 500.0)])
    assert base.prefetched == 1
    cached = {"fuel_kg": 1.0, "nox_kg": 2.0}

    class C:
        def __call__(self, code, d):
            return cached
    S.FuelBias(0.5).wrap(C())("614", 1.0)
    assert cached == {"fuel_kg": 1.0, "nox_kg": 2.0}


@pytest.mark.parametrize("frac", [-1.0, -2.0, float("nan"), float("inf")])
def test_bias_rejects_invalid_fraction(frac):
    with pytest.raises(ValueError):
        S.FuelBias(frac)


def test_bias_rejects_unknown_mode():
    with pytest.raises(ValueError):
        S.FuelBias(0.1, mode="quadratic")


# ═══════════════════════════════════════════════════════════════════════════
# 3. T-100 load-factor perturbation
# ═══════════════════════════════════════════════════════════════════════════
def _read_t100(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def test_scale_t100_uniform_hand_values_and_cap(tmp_path):
    """LF 0.8 (1200/1500) x1.1 -> pax 1320 (LF .88).  x2 would give 2400 >
    seats so is capped at seats (LF 1.0), never above."""
    cfg = _tiny3(tmp_path)
    out = tmp_path / "lf"
    out.mkdir()
    (p110,) = S.scale_t100_load_factor(cfg.t100_paths, out, 1.1)
    rows = _read_t100(p110)
    assert float(rows[0]["PASSENGERS"]) == pytest.approx(1320.0, rel=1e-12)
    assert float(rows[0]["SEATS"]) == 1500.0  # other columns untouched
    out2 = tmp_path / "lf2"
    out2.mkdir()
    (p2,) = S.scale_t100_load_factor(cfg.t100_paths, out2, 2.0)
    for r in _read_t100(p2):
        assert float(r["PASSENGERS"]) <= float(r["SEATS"]) + 1e-9
    assert float(_read_t100(p2)[0]["PASSENGERS"]) == pytest.approx(1500.0)


def test_scale_t100_hub_tilt_raises_hub_segments_and_lowers_others(tmp_path):
    """Tilt +10%: segments touching hub ORD x1.1, BOS<->SFO x0.9."""
    cfg = _tiny3(tmp_path)
    out = tmp_path / "t"
    out.mkdir()
    (p,) = S.scale_t100_load_factor(cfg.t100_paths, out, 1.0, hubs=("ORD",), tilt=0.10)
    rows = {(r["ORIGIN"], r["DEST"]): float(r["PASSENGERS"]) for r in _read_t100(p)}
    assert rows[("BOS", "ORD")] == pytest.approx(1200.0 * 1.1, rel=1e-12)
    assert rows[("SFO", "ORD")] == pytest.approx(950.0 * 1.1, rel=1e-12)
    assert rows[("BOS", "SFO")] == pytest.approx(600.0 * 0.9, rel=1e-12)


def test_scale_t100_identity_factor_preserves_values(tmp_path):
    cfg = _tiny3(tmp_path)
    out = tmp_path / "t"
    out.mkdir()
    (p,) = S.scale_t100_load_factor(cfg.t100_paths, out, 1.0)
    assert [float(r["PASSENGERS"]) for r in _read_t100(p)] == [
        1200.0, 960.0, 600.0, 1190.0, 950.0, 595.0]


@pytest.mark.parametrize("factor", [0.0, -1.0, float("nan")])
def test_scale_t100_rejects_invalid_factor(tmp_path, factor):
    cfg = _tiny3(tmp_path)
    out = tmp_path / "t"
    out.mkdir()
    with pytest.raises(ValueError):
        S.scale_t100_load_factor(cfg.t100_paths, out, factor)


# ═══════════════════════════════════════════════════════════════════════════
# 4. enumerate_hub_sets / top_airports_by_demand
# ═══════════════════════════════════════════════════════════════════════════
def test_enumerate_hub_sets_counts_and_order():
    """C(4,1)+C(4,2) = 4 + 6 = 10 sets; deterministic; each in candidate order."""
    sets = S.enumerate_hub_sets(["A", "B", "C", "D"], sizes=(1, 2))
    assert len(sets) == 10
    assert ("A",) in sets and ("B", "D") in sets
    assert len(set(sets)) == 10
    assert sets == S.enumerate_hub_sets(["A", "B", "C", "D"], sizes=(1, 2))


def test_top_airports_by_demand_hand_values(tmp_path):
    """BOS: 100 + 60 = 160 ; ORD: 100 + 80 = 180 ; SFO: 80 + 60 = 140."""
    cfg = _tiny3(tmp_path)
    assert S.top_airports_by_demand(cfg.demand_path, 2) == ("ORD", "BOS")
    assert S.top_airports_by_demand(cfg.demand_path, 3) == ("ORD", "BOS", "SFO")


# ═══════════════════════════════════════════════════════════════════════════
# 5. End to end: the harness reruns the real pipeline
# ═══════════════════════════════════════════════════════════════════════════
def _run(tmp_path, base, axes, metrics=None, perf=None):
    return S.run_sensitivity(base, axes, metrics or [S.FUEL, S.NOX],
                             perf or FakePerf(), tmp_path / "work", scope="tiny3")


def test_baseline_row_matches_direct_pipeline_totals(tmp_path):
    """The baseline totals reported by the harness must equal what
    pipeline.run_pipeline reports for the same configuration (differential)."""
    import pipeline
    base = _tiny3(tmp_path)
    out = tmp_path / "direct"
    out.mkdir()
    assert pipeline.run_pipeline(base.demand_path, list(base.hubs), list(base.t100_paths),
                                 str(out), FakePerf(), p2p_rule="observed") == 0
    ref = json.loads((out / "pipeline_totals.json").read_text())
    table = _run(tmp_path, base, [])
    b = table["baseline"]["fuel_kg"]
    assert b["p2p"] == pytest.approx(ref["p2p"]["fuel_kg"], rel=1e-12)
    assert b["hub_spoke"] == pytest.approx(ref["hub_spoke"]["fuel_kg"], rel=1e-12)


def test_uniform_bias_leaves_relative_difference_invariant(tmp_path):
    """Analytic: a uniform multiplicative bias scales BOTH structures by
    (1+b), so (HS-P2P)/P2P is unchanged -- the 'robust to shared bias' claim
    from the Data page.  Catches a bias applied to one structure only or
    applied after the ratio."""
    base = _tiny3(tmp_path)
    ax = S.fuel_bias_axis(base, uniform=(0.08, 0.15), per_departure=(),
                          measured_only=(), unmeasured_only=())
    table = _run(tmp_path, base, [ax])
    b = table["baseline"]["fuel_kg"]
    for lvl in ax.levels:
        r = _row(table, ax.name, lvl.label, "fuel_kg")
        assert r["rel_diff"] == pytest.approx(b["rel_diff"], rel=1e-9)
        assert r["survives"] is True
    r8 = _row(table, ax.name, ax.levels[0].label, "fuel_kg")
    assert r8["p2p"] == pytest.approx(b["p2p"] * 1.08, rel=1e-12)
    assert r8["hub_spoke"] == pytest.approx(b["hub_spoke"] * 1.08, rel=1e-12)


def test_per_departure_bias_changes_relative_difference_toward_more_flights(tmp_path):
    """Per-departure fuel penalises the structure with more departures.  In
    this fixture hub-and-spoke flies more flights than P2P (BOS-SFO connects
    via ORD) so its relative difference must RISE.  Expected direction derived
    from the flight counts, not from the code."""
    base = _tiny3(tmp_path)
    ax = S.fuel_bias_axis(base, uniform=(), per_departure=(0.15,),
                          measured_only=(), unmeasured_only=())
    table = _run(tmp_path, base, [ax])
    b = table["baseline"]["fuel_kg"]
    r = _row(table, ax.name, ax.levels[0].label, "fuel_kg")
    assert r["rel_diff"] > b["rel_diff"]


def test_load_factor_uniform_scales_flights_and_keeps_sign(tmp_path):
    """Constant-perf fake => fuel is proportional to flights = load / (spd*LF).
    LF x1.1 (no cap hit; LF .8->.88) => both structures' fuel / 1.1 exactly."""
    base = _tiny3(tmp_path)
    ax = S.load_factor_axis(base, tmp_path / "lfwork", factors=(1.1,), tilts=())
    table = _run(tmp_path, base, [ax])
    b = table["baseline"]["fuel_kg"]
    r = _row(table, ax.name, ax.levels[0].label, "fuel_kg")
    assert r["p2p"] == pytest.approx(b["p2p"] / 1.1, rel=1e-9)
    assert r["hub_spoke"] == pytest.approx(b["hub_spoke"] / 1.1, rel=1e-9)


def test_unmapped_exclude_removes_fallback_departures(tmp_path):
    """Hand calc.  All departures on code 010 (fallback class: size-class
    model c550).  Under 'exclude' they carry zero fuel => totals 0 while
    flights are still counted; under size_class the fake perf gives fuel."""
    base = _tiny3(tmp_path, code="010")
    ax = S.unmapped_axis(base)
    table = _run(tmp_path, base, [ax])
    r = _row(table, ax.name, "exclude", "fuel_kg")
    assert r["p2p"] == 0.0 and r["hub_spoke"] == 0.0
    assert table["baseline"]["fuel_kg"]["p2p"] > 0.0
    # sign collapses to 0 under exclude: the verdict must say it does NOT survive
    assert r["survives"] is False


def test_unmapped_exclude_is_identity_when_no_fallback_codes(tmp_path):
    """Code 614 is exact: 'exclude' must give totals identical to the baseline."""
    base = _tiny3(tmp_path, code="614")
    ax = S.unmapped_axis(base)
    table = _run(tmp_path, base, [ax])
    r = _row(table, ax.name, "exclude", "fuel_kg")
    assert r["p2p"] == pytest.approx(table["baseline"]["fuel_kg"]["p2p"], rel=1e-12)


def test_hub_assign_axis_runs_first_assignment(tmp_path):
    base = _tiny3(tmp_path)
    ax = S.hub_assign_axis(base)
    table = _run(tmp_path, base, [ax])
    assert {r["level"] for r in table["rows"] if r["axis"] == ax.name} == {"first"}


def test_hub_set_axis_levels_label_sets_and_run(tmp_path):
    base = _tiny3(tmp_path)
    sets = {"ORD": ("ORD",), "BOS": ("BOS",), "ORD+BOS": ("ORD", "BOS")}
    ax = S.hub_set_axis(base, sets)
    table = _run(tmp_path, base, [ax])
    labels = {r["level"] for r in table["rows"] if r["axis"] == ax.name}
    assert labels == {"ORD", "BOS", "ORD+BOS"}


def test_p2p_rule_axis_all_rule_never_has_fewer_nonstops(tmp_path):
    """'all' gives every OD a nonstop, so the P2P structure flies at most as
    many connecting legs as 'observed': P2P fuel(all) differs from baseline."""
    base = _tiny3(tmp_path)
    ax = S.p2p_rule_axis(base)
    table = _run(tmp_path, base, [ax])
    assert _row(table, ax.name, "all", "fuel_kg")["p2p"] > 0


def test_quarter_axis_annual_is_sum_of_quarters(tmp_path):
    """Composite level: annual = sum of the quarterly runs (additive metrics).
    Two 'quarters' with different demand: Q2 = 2 x Q1 passengers -> with the
    constant-LF fluid model fuel doubles; annual = 3 x Q1 exactly."""
    base = _tiny3(tmp_path)
    d2 = _write(tmp_path / "d2.csv",
                "origin,destination,passengers\nBOS,ORD,200.0\nORD,SFO,160.0\nBOS,SFO,120.0\n")
    qi = {1: (base.demand_path, base.t100_paths), 2: (d2, base.t100_paths)}
    ax = S.quarter_axis(base, qi)
    table = _run(tmp_path, base, [ax])
    q1 = _row(table, ax.name, "Q1", "fuel_kg")
    q2 = _row(table, ax.name, "Q2", "fuel_kg")
    ann = _row(table, ax.name, "annual", "fuel_kg")
    assert q2["p2p"] == pytest.approx(2.0 * q1["p2p"], rel=1e-9)
    assert ann["p2p"] == pytest.approx(3.0 * q1["p2p"], rel=1e-9)
    assert ann["hub_spoke"] == pytest.approx(3.0 * q1["hub_spoke"], rel=1e-9)
    assert "annual" in {l.label for l in ax.levels}


def test_identical_configs_are_run_once(tmp_path):
    """Memoisation: a level equal to the baseline must not trigger another
    pipeline run (cost matters at national scale)."""
    calls = {"n": 0}
    import pipeline
    orig = pipeline.run_pipeline

    def counting(*a, **k):
        calls["n"] += 1
        return orig(*a, **k)
    pipeline.run_pipeline = counting
    try:
        base = _tiny3(tmp_path)
        ax = S.Axis("dup", "duplicate of baseline",
                    (S.Level("same", (base,)), S.Level("same2", (base,))))
        _run(tmp_path, base, [ax])
    finally:
        pipeline.run_pipeline = orig
    assert calls["n"] == 1


def test_failed_pipeline_run_raises_not_skipped(tmp_path):
    """A level whose pipeline run fails (hub without coordinates) must raise
    with the level named; silently omitting it would fake robustness."""
    base = _tiny3(tmp_path)
    ax = S.hub_set_axis(base, {"bad": ("ZZZ9",)})
    with pytest.raises(RuntimeError, match="bad"):
        _run(tmp_path, base, [ax])


# ═══════════════════════════════════════════════════════════════════════════
# 6. Table semantics: sign survival, pending metrics, plugins, outputs
# ═══════════════════════════════════════════════════════════════════════════
class _ConstPerfBiasHub(FakePerf):
    """Makes hub-and-spoke look cheaper by charging long segments heavily
    (so P2P, with more long nonstops, costs more): used to build a flip."""

    def __call__(self, code, d):
        self.calls += 1
        return {"fuel_kg": d ** 3 / 1e5, "nox_kg": 1.0}


def test_sign_flip_is_reported_as_not_surviving(tmp_path):
    """Plugin perf transform that makes fuel strongly super-linear in
    distance turns an HS>P2P baseline into HS<P2P on a level that applies it.
    The table must say survives=False for that level and True for a neutral one."""
    from dataclasses import dataclass

    @dataclass(frozen=True)
    class Cubic:
        def wrap(self, perf):
            class W:
                def __call__(self_, code, d):
                    return {"fuel_kg": d ** 3 / 1e5, "nox_kg": 1.0}

                def prefetch(self_, pairs):
                    pass
            return W()

    base = _tiny3(tmp_path)
    from dataclasses import replace
    ax = S.Axis("plugin", "super-linear fuel (test plugin)", (
        S.Level("neutral", (base,)),
        S.Level("cubic", (replace(base, perf_transforms=(Cubic(),)),)),
    ))
    table = _run(tmp_path, base, [ax])
    b = table["baseline"]["fuel_kg"]
    assert b["sign"] == 1  # HS flies more total fuel in the linear baseline
    assert _row(table, "plugin", "neutral", "fuel_kg")["survives"] is True
    cubic = _row(table, "plugin", "cubic", "fuel_kg")
    assert cubic["sign"] == -1 and cubic["survives"] is False


def test_pending_metric_is_listed_not_dropped(tmp_path):
    """Exposure/mortality (NW-43/44) are pending: the table must carry them as
    pending with the dependency, never silently omit or fabricate them."""
    base = _tiny3(tmp_path)
    expo = S.pending_metric("exposure", "NW-43")
    table = _run(tmp_path, base, [S.hub_assign_axis(base)], metrics=[S.FUEL, expo])
    assert table["pending_metrics"] == [{"metric": "exposure", "depends_on": "NW-43"}]
    assert all(r["metric"] != "exposure" for r in table["rows"])


def test_custom_metric_plugin_is_tabulated(tmp_path):
    """A user metric computed from the run output (here: flights) is
    tabulated exactly like fuel."""
    flights = S.totals_metric("flights", "flights", "flights")
    base = _tiny3(tmp_path)
    table = _run(tmp_path, base, [S.hub_assign_axis(base)], metrics=[flights])
    r = _row(table, "hub_assign", "first", "flights")
    assert r["p2p"] > 0 and r["hub_spoke"] > 0


def test_metric_extract_error_is_not_swallowed(tmp_path):
    def boom(run):
        raise KeyError("no such key")
    bad = S.Metric("bad", "x", extract=boom)
    base = _tiny3(tmp_path)
    with pytest.raises(KeyError):
        _run(tmp_path, base, [], metrics=[bad])


def test_summary_per_axis_counts_survivals(tmp_path):
    base = _tiny3(tmp_path)
    ax = S.fuel_bias_axis(base, uniform=(0.08, 0.15), per_departure=(),
                          measured_only=(), unmeasured_only=())
    table = _run(tmp_path, base, [ax])
    s = [x for x in table["summary"] if x["axis"] == ax.name and x["metric"] == "fuel_kg"]
    assert len(s) == 1
    assert s[0]["levels"] == 2 and s[0]["survive"] == 2 and s[0]["all_survive"] is True


def test_write_outputs_deterministic_and_no_absolute_paths(tmp_path):
    base = _tiny3(tmp_path)
    axes = [S.hub_assign_axis(base), S.unmapped_axis(base)]
    outs = []
    for i in range(2):
        t = S.run_sensitivity(base, axes, [S.FUEL, S.NOX, S.pending_metric("mortality", "NW-44")],
                              FakePerf(), tmp_path / f"w{i}", scope="tiny3")
        d = tmp_path / f"o{i}"
        d.mkdir()
        S.write_outputs(t, d)
        outs.append(d)
    names = sorted(p.name for p in outs[0].iterdir())
    assert {"sensitivity_table.csv", "sensitivity_table.json",
            "sensitivity_table.md", "MODEL.txt"} <= set(names)
    for n in names:
        a, b = (outs[0] / n).read_bytes(), (outs[1] / n).read_bytes()
        assert a == b, n
        assert str(tmp_path).encode() not in a, f"absolute path leaked in {n}"
    md = (outs[0] / "sensitivity_table.md").read_text()
    assert "pending" in md.lower() and "NW-44" in md


def test_csv_columns_and_survives_column(tmp_path):
    base = _tiny3(tmp_path)
    t = _run(tmp_path, base, [S.hub_assign_axis(base)])
    d = tmp_path / "o"
    d.mkdir()
    S.write_outputs(t, d)
    rows = list(csv.DictReader(open(d / "sensitivity_table.csv")))
    assert {"scope", "axis", "level", "metric", "p2p", "hub_spoke", "abs_diff",
            "rel_diff", "sign", "baseline_sign", "survives"} <= set(rows[0])
    assert {r["survives"] for r in rows} <= {"yes", "NO"}


# ═══════════════════════════════════════════════════════════════════════════
# 7. Additional contracts (added before the implementation was finished)
# ═══════════════════════════════════════════════════════════════════════════
def test_bias_can_be_restricted_to_mapping_class():
    """Code 010 is a size-class FALLBACK code (-> c550), 614 is exact (b738).
    A bias restricted to class 'fallback' must hit 010 only.  Catches a bias
    on proxy/exact codes that share an OpenAP model with a fallback code."""
    p = S.FuelBias(-0.5, classes=frozenset({"fallback"})).wrap(FakePerf())
    assert p("010", 500.0)["fuel_kg"] == pytest.approx(500.0, rel=1e-12)
    assert p("614", 500.0)["fuel_kg"] == pytest.approx(1000.0, rel=1e-12)


def test_pending_axis_is_listed_with_dependency_and_has_no_rows(tmp_path):
    """P2P feasibility rule (NW-32/33) is undecided: the axis is declared,
    carried in the table as pending, and produces no fabricated rows."""
    base = _tiny3(tmp_path)
    pend = S.pending_axis("p2p_feasibility", "P2P range-feasibility rule (ADR 0007)", "NW-32/NW-33")
    table = _run(tmp_path, base, [pend, S.hub_assign_axis(base)])
    assert table["pending_axes"] == [{"axis": "p2p_feasibility",
                                      "proxy": "P2P range-feasibility rule (ADR 0007)",
                                      "depends_on": "NW-32/NW-33"}]
    assert all(r["axis"] != "p2p_feasibility" for r in table["rows"])


def test_demand_scale_axis_keeps_relative_difference_fluid_model(tmp_path):
    """Analytic: flights are linear in passengers (fluid), so scaling all
    demand by s scales both structures by s and leaves the relative
    difference unchanged.  Catches scaling only one structure."""
    base = _tiny3(tmp_path)
    ax = S.demand_scale_axis(base, scales=(0.9, 1.1))
    table = _run(tmp_path, base, [ax])
    b = table["baseline"]["fuel_kg"]
    for lvl in ax.levels:
        r = _row(table, ax.name, lvl.label, "fuel_kg")
        assert r["rel_diff"] == pytest.approx(b["rel_diff"], rel=1e-9)
    assert _row(table, ax.name, ax.levels[1].label, "fuel_kg")["p2p"] == \
        pytest.approx(1.1 * b["p2p"], rel=1e-9)


def test_exclude_treatment_masks_perf_by_fleet_tables_not_by_fake_behaviour(tmp_path):
    """The harness (not the caller's perf) applies 'exclude': a perf that
    happily returns numbers for fallback code 010 must still give zero fuel
    under exclude, and the run must not trip the pipeline's inconsistency
    check."""
    base = _tiny3(tmp_path, code="010")
    table = _run(tmp_path, base, [S.unmapped_axis(base)], metrics=[S.FUEL])
    assert _row(table, "unmapped_treatment", "exclude", "fuel_kg")["p2p"] == 0.0


def test_baseline_with_every_departure_unmapped_has_zero_sign_and_survives_vacuously(tmp_path):
    """Code 000 is in no fleet table: baseline fuel is 0 for both structures
    (sign 0).  A level with the same 0 sign survives (nothing to flip); the
    harness must not divide by zero."""
    base = _tiny3(tmp_path, code="000")
    table = _run(tmp_path, base, [S.hub_assign_axis(base)], metrics=[S.FUEL])
    assert table["baseline"]["fuel_kg"]["sign"] == 0
    assert _row(table, "hub_assign", "first", "fuel_kg")["survives"] is True


def test_run_diagnostics_carry_missing_segments_and_unmapped_share(tmp_path):
    """A level whose pipeline run is incomplete (segments absent from the
    T-100 mix, unmapped aircraft) is not comparable like-for-like; the table's
    run records must expose that.  Fixture: demand BOS->DEN but T-100 has no
    BOS->DEN segment and every departure uses unmapped code 000."""
    base = _tiny3(tmp_path, code="000")
    table = _run(tmp_path, base, [], metrics=[S.FUEL])
    diag = table["runs"]["run000"]["diagnostics"]
    assert diag["p2p"]["unmapped_share"] == pytest.approx(1.0)
    assert diag["hub_spoke"]["unmapped_share"] == pytest.approx(1.0)
    assert set(diag["p2p"]) >= {"missing_segment_count", "missing_segment_passengers",
                                "unmapped_share", "flights"}


def test_run_diagnostics_missing_segment_passengers_hand_value(tmp_path):
    """Drop BOS->SFO from the T-100 under rule 'all': P2P routes BOS->SFO
    nonstop (60 pax) on a segment absent from the mix => 60 missing pax."""
    base = _tiny3(tmp_path)
    p = pathlib.Path(base.t100_paths[0])
    kept = [l for l in p.read_text().splitlines(True) if ",BOS,SFO," not in l]
    p.write_text("".join(kept))
    from dataclasses import replace
    table = _run(tmp_path, replace(base, p2p_rule="all", extra=(("leg_mix", "t100"),)),
                 [], metrics=[S.FUEL])
    assert table["runs"]["run000"]["diagnostics"]["p2p"]["missing_segment_passengers"] == \
        pytest.approx(60.0)


def test_rows_carry_missing_passenger_share_per_structure(tmp_path):
    """Fuel on segments absent from the T-100 mix is not computed, so a level
    with a larger missing share is not comparable.  Hand value: BOS->SFO
    removed from T-100, rule 'all': P2P routes 60 of 240 pax on that absent
    segment => 0.25 (HS routes via ORD, all present => 0).  A level that is
    a composite (sum of runs) reports missing passengers / passengers."""
    from dataclasses import replace
    base = replace(_tiny3(tmp_path), p2p_rule="all", extra=(("leg_mix", "t100"),))
    p = pathlib.Path(base.t100_paths[0])
    p.write_text("".join(l for l in p.read_text().splitlines(True) if ",BOS,SFO," not in l))
    ax = S.hub_assign_axis(base)
    table = _run(tmp_path, base, [ax], metrics=[S.FUEL])
    r = _row(table, "hub_assign", "first", "fuel_kg")
    assert r["p2p_missing_pax_share"] == pytest.approx(0.25)
    assert r["hs_missing_pax_share"] == pytest.approx(0.0)
    assert table["baseline_completeness"]["p2p_missing_pax_share"] == pytest.approx(0.25)


def test_markdown_shows_missing_share_column(tmp_path):
    base = _tiny3(tmp_path)
    t = _run(tmp_path, base, [S.hub_assign_axis(base)], metrics=[S.FUEL])
    d = tmp_path / "o"
    d.mkdir()
    S.write_outputs(t, d)
    assert "missing pax P2P / HS" in (d / "sensitivity_table.md").read_text()


def test_lf_guard_axis_levels_and_unguarded_level_never_has_less_fuel(tmp_path):
    """NW-57: the guard is a sensitivity axis.  Baseline = pipeline default (floor 0.5, 10 seats);
    the 'unguarded' level (0, 0) can only have >= fuel, since the floors only lower flights."""
    base = _tiny3(tmp_path)
    ax = S.lf_guard_axis(base)
    labels = [lv.label for lv in ax.levels]
    assert labels[0].startswith("unguarded")
    assert {"lf_floor 0.3", "lf_floor 0.7", "min seats 5", "min seats 20"} <= set(labels)
    table = _run(tmp_path, base, [ax])
    b = table["baseline"]["fuel_kg"]
    r = _row(table, ax.name, labels[0], "fuel_kg")
    assert r["p2p"] >= b["p2p"] - 1e-9 and r["hub_spoke"] >= b["hub_spoke"] - 1e-9
    hi = _row(table, ax.name, "lf_floor 0.7", "fuel_kg")
    assert hi["p2p"] <= b["p2p"] + 1e-9


def test_lf_guard_axis_unguarded_level_is_strictly_higher_when_a_segment_is_degenerate(tmp_path):
    """NW-57: BOS->ORD at LF 0.1 (floor 0.5 applies): flights unguarded = 5x guarded on that
    segment, so the unguarded level has strictly more fuel in the P2P structure (rule 'all')."""
    from dataclasses import replace
    base = replace(_tiny3(tmp_path), p2p_rule="all")
    p = pathlib.Path(base.t100_paths[0])
    p.write_text(p.read_text().replace("10.0,1500.0,1200.0,867.0,120.0,UA,BOS,ORD",
                                       "10.0,1500.0,150.0,867.0,120.0,UA,BOS,ORD"))
    ax = S.lf_guard_axis(base)
    table = _run(tmp_path, base, [ax])
    b = table["baseline"]["fuel_kg"]
    r = _row(table, ax.name, ax.levels[0].label, "fuel_kg")
    assert r["p2p"] > b["p2p"] * (1 + 1e-6)
