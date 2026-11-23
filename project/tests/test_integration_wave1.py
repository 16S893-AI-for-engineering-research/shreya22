"""
Integration seams between NW-36 (CachedPerf), NW-37 (unmapped treatment) and
NW-39 (annual subcommand), checked after merging the branches.

Kind: example tests on the wiring.  Cannot catch: numerical differences between
treatments (covered by test_fleet_fallback.py and the committed region runs).
Mistakes caught: CachedPerf ignoring the treatment (old BTS_TO_OPENAP lookup);
cli pipeline/annual not forwarding --unmapped-treatment; annual runs silently
using the default treatment.
"""
from __future__ import annotations

import pathlib
import sys

import pytest

_SRC = pathlib.Path(__file__).resolve().parent.parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import annual  # noqa: E402
import cli  # noqa: E402
import fleet  # noqa: E402
from perf_cache import CachedPerf  # noqa: E402


def _ev(code, dist):
    return {"fuel_kg": 1.0, "nox_kg": 2.0}


def _fallback_code():
    return next(c for c in sorted(fleet.FALLBACK_OPENAP) if fleet.BTS_TO_OPENAP.get(c) is None)


def test_cachedperf_resolves_through_openap_code():
    code = _fallback_code()
    sc = CachedPerf(evaluate=_ev, treatment="size_class")
    ex = CachedPerf(evaluate=_ev, treatment="exclude")
    assert sc(code, 500.0) is not None
    assert ex(code, 500.0) is None          # exclude == pre-NW-37 behaviour
    assert CachedPerf(evaluate=_ev)(code, 500.0) is not None  # default size_class


def test_cachedperf_key_uses_the_fallback_model():
    code = _fallback_code()
    seen = []
    cp = CachedPerf(evaluate=lambda c, d: seen.append((c, d)) or _ev(c, d), treatment="size_class")
    cp(code, 504.0)
    assert seen == [(fleet.FALLBACK_OPENAP[code], 500.0)]


def test_cachedperf_matches_openap_code_for_every_known_code():
    for t in ("size_class", "exclude"):
        cp = CachedPerf(evaluate=_ev, treatment=t)
        for code in sorted(set(fleet.BTS_TO_OPENAP) | set(fleet.FALLBACK_OPENAP)):
            assert (cp(code, 300.0) is None) == (fleet.openap_code(code, t) is None)


def test_cachedperf_rejects_unknown_treatment():
    with pytest.raises(ValueError):
        CachedPerf(evaluate=_ev, treatment="bogus")


def test_cli_pipeline_forwards_treatment(monkeypatch, tmp_path):
    import pipeline
    got = {}
    monkeypatch.setattr(pipeline, "run_pipeline", lambda **kw: got.update(kw) or 0)
    rc = cli.main_pipeline(["--demand", "d.csv", "--hubs", "ORD", "--t100", "t.csv",
                            "--out", str(tmp_path), "--unmapped-treatment", "exclude"])
    assert rc == 0
    assert got["unmapped_treatment"] == "exclude"
    assert got["perf_fn"].treatment == "exclude"
    assert fleet.openap_code(_fallback_code(), "exclude") is None
    assert got["perf_fn"](_fallback_code(), 500.0) is None


@pytest.mark.parametrize("flag", ["exclude", "size_class"])
def test_cli_annual_forwards_treatment(monkeypatch, tmp_path, flag):
    got = {}
    monkeypatch.setattr(annual, "run_annual", lambda **kw: got.update(kw) or 0)
    rc = cli.main_annual(["--cache", str(tmp_path), "--region", "BOS,ORD", "--hubs", "ORD",
                          "--out", str(tmp_path / "o"), "--unmapped-treatment", flag])
    assert rc == 0
    assert got["unmapped_treatment"] == flag
    assert got["perf_fn"].treatment == flag


def test_run_annual_passes_treatment_to_every_quarter(monkeypatch, tmp_path):
    import pipeline
    seen = []
    monkeypatch.setattr(pipeline, "run_pipeline",
                        lambda **kw: seen.append(kw["unmapped_treatment"]) or 1)
    import test_annual as ta
    cache = ta._make_cache(tmp_path, ta._SAME)
    out = tmp_path / "out"
    out.mkdir()
    annual.run_annual(year=2019, region=["BOS", "ORD", "SFO"], hubs=["ORD"], cache_dir=cache,
                      out_dir=out, perf_fn=_ev, unmapped_treatment="exclude")
    assert seen == ["exclude"]  # stops at first failing quarter, but with the flag
