"""
NW-39: per-quarter pipeline runs and an annual aggregate (project/src/annual.py).

Scientific contract
-------------------
* Quarter q of a calendar year uses T-100 months 3q-2 .. 3q (seasonal fleet mix
  and observed-segment set per quarter) and DB1B quarter q (seasonal demand).
* The annual aggregate of ADDITIVE quantities (passengers, passenger_legs,
  flights, fuel_kg, nox_kg) is the plain sum of the four quarterly values; the
  hub/P2P ratio is recomputed from the annual sums, never averaged.
* Per-quarter demand totals are reported and their sum is the annual demand.
* A missing quarter/month file is an error (non-zero exit, nothing written):
  a silent three-quarter "annual" figure is the mistake this guards against.

Mistakes each test should catch are stated per test.  Expected values are
derived by hand (fake perf is constant: 1000 kg fuel, 10 kg NOx per flight).
No network, no OpenAP.
"""
from __future__ import annotations

import csv
import io
import json
import math
import pathlib
import sys
import zipfile

import pytest

_SRC = pathlib.Path(__file__).resolve().parent.parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import annual  # noqa: E402


# ── helpers ────────────────────────────────────────────────────────────────

def _fake_perf(code, dist):
    return {"fuel_kg": 1000.0, "nox_kg": 10.0}


_DB1B_HEADER = "Origin,OriginCountry,Dest,DestCountry,Passengers\n"


def _db1b_zip(path: pathlib.Path, rows) -> None:
    """rows: (origin, dest, passengers[, country]) -> a PREZIP-like zip."""
    body = _DB1B_HEADER + "".join(
        f"{r[0]},US,{r[1]},US,{r[2]}\n" for r in rows
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("Origin_and_Destination_Survey_DB1BMarket.csv", body)
        zf.writestr("readme.html", "x")


_T100_HEADER = ("DEPARTURES_PERFORMED,SEATS,PASSENGERS,DISTANCE,AIR_TIME,"
                "UNIQUE_CARRIER,ORIGIN,DEST,AIRCRAFT_TYPE,AIRCRAFT_CONFIG,YEAR,MONTH\n")


def _t100(path: pathlib.Path, month: int, deps: float = 10.0, lf: float = 0.8) -> None:
    rows = [
        ("BOS", "ORD", 867.0), ("ORD", "BOS", 867.0),
        ("ORD", "SFO", 1600.0), ("SFO", "ORD", 1600.0),
    ]
    path.write_text(_T100_HEADER + "".join(
        f"{deps},{deps*150},{deps*150*lf},{d},120.0,UA,{o},{x},614,1,2019,{month}\n"
        for o, x, d in rows
    ), encoding="utf-8")


def _make_cache(tmp_path, quarter_pax, lf_by_month=None):
    """quarter_pax: {q: [(o, d, raw_pax)]}; writes zips + 12 T-100 months."""
    cache = tmp_path / "cache"
    cache.mkdir()
    for q, rows in quarter_pax.items():
        _db1b_zip(cache / f"DB1BMarket_2019_{q}.zip", rows)
    for m in range(1, 13):
        _t100(cache / f"t100_2019_{m:02d}.csv", m, 10.0, (lf_by_month or {}).get(m, 0.8))
    return cache


_REGION = {"BOS", "ORD", "SFO"}
_SAME = {q: [("BOS", "ORD", 3), ("ORD", "SFO", 2)] for q in (1, 2, 3, 4)}


def _run(tmp_path, cache, **kw):
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    rc = annual.run_annual(
        year=2019, region=sorted(_REGION), hubs=["ORD"], cache_dir=cache,
        out_dir=out, perf_fn=_fake_perf, **kw)
    return rc, out


# ── quarter -> month mapping ───────────────────────────────────────────────

def test_quarter_months_partition_the_year():
    """Kind: property (partition). Tolerance: none.
    Cannot catch: months in the right quarter but wrong T-100 file naming
    (see test_t100_paths_use_cache_naming)."""
    flat = [m for q in (1, 2, 3, 4) for m in annual.QUARTER_MONTHS[q]]
    assert sorted(flat) == list(range(1, 13))
    assert annual.QUARTER_MONTHS[1] == (1, 2, 3)
    assert annual.QUARTER_MONTHS[4] == (10, 11, 12)


def test_t100_paths_use_cache_naming(tmp_path):
    """Kind: example. Tolerance: none (exact names). Cannot catch: files with right
    names but wrong content."""
    cache = _make_cache(tmp_path, _SAME)
    names = [p.name for p in annual.t100_paths_for_quarter(cache, 2019, 3)]
    assert names == ["t100_2019_07.csv", "t100_2019_08.csv", "t100_2019_09.csv"]


def test_missing_t100_month_is_an_error(tmp_path):
    """Kind: negative. Tolerance: none. Cannot catch: a missing DB1B file (next test)."""
    cache = _make_cache(tmp_path, _SAME)
    (cache / "t100_2019_11.csv").unlink()
    with pytest.raises(FileNotFoundError, match="t100_2019_11"):
        annual.t100_paths_for_quarter(cache, 2019, 4)


# ── pure aggregation ───────────────────────────────────────────────────────

def _q(p, legs, fl, fuel, nox, unm=0.0, miss=0):
    s = {"passengers": p, "passenger_legs": legs, "flights": fl, "fuel_kg": fuel,
         "nox_kg": nox, "unmapped_share": unm, "missing_segment_count": miss}
    return {"p2p": dict(s), "hub_spoke": {**s, "passengers": p, "passenger_legs": 2 * legs,
                                           "flights": 2 * fl, "fuel_kg": 2 * fuel, "nox_kg": 2 * nox}}


def test_aggregate_sums_additive_metrics_by_hand():
    """Kind: example, hand-computed. Tolerance: exact (small integers in float).
    Cannot catch: wrong weighting of non-additive metrics (own tests)."""
    qt = {1: _q(10, 10, 1, 100, 1), 2: _q(20, 20, 2, 200, 2),
          3: _q(30, 30, 3, 300, 3), 4: _q(40, 40, 4, 400, 4)}
    a = annual.aggregate_quarters(qt)
    assert a["p2p"]["passengers"] == 100
    assert a["p2p"]["flights"] == 10
    assert a["p2p"]["fuel_kg"] == 1000
    assert a["hub_spoke"]["fuel_kg"] == 2000
    assert a["hub_spoke"]["passenger_legs"] == 200
    assert a["hub_over_p2p_ratio"]["fuel_kg"] == 2.0


def test_aggregate_ratio_is_ratio_of_sums_not_mean_of_ratios():
    """Kind: property (counter-example to mean-of-ratios). Tolerance: 1e-12 relative.
    Cannot catch: ratios where both sums are zero (blank, see next test).
    Quarter ratios 1.0 and 3.0 with fuel 1000 and 100: ratio of sums = (1000+300)/(1000+100) != 2."""
    q1 = _q(1, 1, 1, 1000, 1); q1["hub_spoke"]["fuel_kg"] = 1000
    q2 = _q(1, 1, 1, 100, 1); q2["hub_spoke"]["fuel_kg"] = 300
    a = annual.aggregate_quarters({1: q1, 2: q2}, require_all=False)
    assert math.isclose(a["hub_over_p2p_ratio"]["fuel_kg"], 1300 / 1100, rel_tol=1e-12)
    assert not math.isclose(a["hub_over_p2p_ratio"]["fuel_kg"], 2.0, rel_tol=1e-3)


def test_aggregate_zero_denominator_gives_none_not_inf():
    """Kind: negative. Tolerance: none. Cannot catch: tiny non-zero denominators."""
    z = _q(0, 0, 0, 0, 0)
    a = annual.aggregate_quarters({1: z}, require_all=False)
    assert a["hub_over_p2p_ratio"]["fuel_kg"] is None


def test_aggregate_rejects_missing_quarter_and_nonfinite():
    """Kind: negative. Tolerance: none. Cannot catch: duplicate quarter keys (dict can't)."""
    with pytest.raises(ValueError, match="quarters"):
        annual.aggregate_quarters({1: _q(1, 1, 1, 1, 1)})  # not all four, strict default
    bad = _q(1, 1, 1, float("nan"), 1)
    with pytest.raises(ValueError, match="finite"):
        annual.aggregate_quarters({q: bad for q in (1, 2, 3, 4)})


def test_aggregate_is_permutation_invariant_and_scale_covariant():
    """Kind: metamorphic. Tolerance: 1e-12 relative.
    Scaling every quarter's additive values by k scales the annual by k and
    leaves the ratio unchanged; key order is irrelevant.
    Cannot catch: an error that is itself linear (e.g. a constant factor applied twice)."""
    base = {1: _q(10, 10, 1.5, 123.4, 1.1), 2: _q(20, 20, 2.5, 223.4, 2.1),
            3: _q(30, 30, 3.5, 323.4, 3.1), 4: _q(40, 40, 4.5, 423.4, 4.1)}
    k = 7.3

    def scaled(d):
        out = {}
        for s in ("p2p", "hub_spoke"):
            out[s] = {m: (v * k if m in annual.ADDITIVE_METRICS else v) for m, v in d[s].items()}
        return out

    a = annual.aggregate_quarters(base)
    b = annual.aggregate_quarters({q: scaled(v) for q, v in reversed(list(base.items()))})
    for m in annual.ADDITIVE_METRICS:
        assert math.isclose(b["p2p"][m], k * a["p2p"][m], rel_tol=1e-12)
        assert math.isclose(b["hub_spoke"][m], k * a["hub_spoke"][m], rel_tol=1e-12)
    assert math.isclose(b["hub_over_p2p_ratio"]["fuel_kg"], a["hub_over_p2p_ratio"]["fuel_kg"], rel_tol=1e-12)


# ── end to end on tiny synthetic data ──────────────────────────────────────

def test_identical_quarters_give_annual_equal_four_times_one_quarter(tmp_path):
    """Kind: metamorphic / limiting case. Tolerance: 1e-9 relative.
    With identical demand and fleet mix in every quarter the annual must be exactly
    4x a quarter.  Cannot catch: an error common to every quarter (e.g. x10 applied twice)."""
    cache = _make_cache(tmp_path, _SAME)
    rc, out = _run(tmp_path, cache)
    assert rc == 0
    tot = json.loads((out / "annual_totals.json").read_text())
    q1 = tot["quarters"]["1"]
    for s in ("p2p", "hub_spoke"):
        for m in annual.ADDITIVE_METRICS:
            assert math.isclose(tot["annual"][s][m], 4 * q1[s][m], rel_tol=1e-9), (s, m)
    # hand value: raw (3 + 2) pax x10 sampling = 50 per quarter -> 200 annual
    assert tot["annual"]["p2p"]["passengers"] == 200.0


def test_per_quarter_demand_totals_reported_by_hand(tmp_path):
    """Kind: example, hand-computed. Tolerance: exact.
    Raw DB1B passengers per quarter 5, 7, 9, 11 (x10 sample scale) -> 50, 70, 90, 110.
    Cannot catch: wrong rows kept (region/domestic filters are db1b's own tests)."""
    qp = {1: [("BOS", "ORD", 5)], 2: [("BOS", "ORD", 3), ("ORD", "SFO", 4)],
          3: [("BOS", "ORD", 9)], 4: [("ORD", "SFO", 6), ("BOS", "ORD", 5)]}
    cache = _make_cache(tmp_path, qp)
    rc, out = _run(tmp_path, cache)
    assert rc == 0
    rows = list(csv.DictReader((out / "demand_totals.csv").open()))
    got = {r["quarter"]: float(r["passengers"]) for r in rows if r["quarter"] != "annual"}
    assert got == {"1": 50.0, "2": 70.0, "3": 90.0, "4": 110.0}
    ann = [r for r in rows if r["quarter"] == "annual"][0]
    assert float(ann["passengers"]) == 320.0
    # conservation: pipeline passengers per quarter equal demand totals
    tot = json.loads((out / "annual_totals.json").read_text())
    for q, v in got.items():
        assert tot["quarters"][q]["p2p"]["passengers"] == v
        assert tot["quarters"][q]["hub_spoke"]["passengers"] == v


def test_seasonal_t100_changes_that_quarter_only(tmp_path):
    """Kind: metamorphic (locality + direction). Tolerance: exact equality for
    untouched quarters; strict inequality in Q3.
    Lowering the T-100 load factor in Q3 months from 0.8 to 0.6 (same seats; still above
    the NW-57 floor of 0.5, which would otherwise mask a lower value) multiplies the flights
    needed for the same passengers by 0.8/0.6 = 4/3 (flights = load / (seats x LF)), in Q3 only;
    Q1, Q2, Q4 must be identical to the baseline run.
    Cannot catch: a Q3 effect of the right sign but wrong size (hand value below
    is checked on the p2p flights ratio)."""
    for d in ("a", "b"):
        (tmp_path / d).mkdir()
    cache1 = _make_cache(tmp_path / "a", _SAME)
    cache2 = _make_cache(tmp_path / "b", _SAME, lf_by_month={7: 0.6, 8: 0.6, 9: 0.6})
    rc1, out1 = _run(tmp_path / "a", cache1)
    rc2, out2 = _run(tmp_path / "b", cache2)
    assert rc1 == rc2 == 0
    t1 = json.loads((out1 / "annual_totals.json").read_text())["quarters"]
    t2 = json.loads((out2 / "annual_totals.json").read_text())["quarters"]
    for q in ("1", "2", "4"):
        assert t1[q] == t2[q]
    assert math.isclose(t2["3"]["p2p"]["flights"], t1["3"]["p2p"]["flights"] * 4.0 / 3.0, rel_tol=1e-9)
    assert t2["3"]["p2p"]["passengers"] == t1["3"]["p2p"]["passengers"]


def test_missing_quarter_zip_fails_and_writes_nothing(tmp_path):
    """Kind: negative. Tolerance: none. Cannot catch: partially written outputs from
    a mid-run exception (atomicity is checked by the empty-dir assertion)."""
    cache = _make_cache(tmp_path, {q: _SAME[q] for q in (1, 2, 3)})  # no Q4 zip
    rc, out = _run(tmp_path, cache)
    assert rc != 0
    assert list(out.iterdir()) == []


def test_missing_t100_month_fails_and_writes_nothing(tmp_path):
    """Kind: negative. Tolerance: none. Cannot catch: a missing T-100 month in a
    quarter we do not run (all four are required)."""
    cache = _make_cache(tmp_path, _SAME)
    (cache / "t100_2019_12.csv").unlink()
    rc, out = _run(tmp_path, cache)
    assert rc != 0
    assert list(out.iterdir()) == []


def test_outputs_are_deterministic(tmp_path):
    """Kind: property (reproducibility). Tolerance: byte equality.
    Cannot catch: nondeterminism that only appears with real (large) data."""
    cache = _make_cache(tmp_path, _SAME)
    (tmp_path / "r1").mkdir(); (tmp_path / "r2").mkdir()
    _, o1 = _run(tmp_path / "r1", cache)
    _, o2 = _run(tmp_path / "r2", cache)
    f1 = sorted(p.relative_to(o1).as_posix() for p in o1.rglob("*") if p.is_file())
    f2 = sorted(p.relative_to(o2).as_posix() for p in o2.rglob("*") if p.is_file())
    assert f1 == f2 and f1
    for f in f1:
        assert (o1 / f).read_bytes() == (o2 / f).read_bytes(), f


def test_output_has_no_absolute_paths_or_timestamps(tmp_path):
    """Kind: property (portability). Tolerance: none.
    Cannot catch: a username embedded in some other encoding."""
    cache = _make_cache(tmp_path, _SAME)
    rc, out = _run(tmp_path, cache)
    for p in out.rglob("*"):
        if p.is_file():
            text = p.read_text(errors="ignore")
            assert str(tmp_path) not in text, p
            assert "/Users/" not in text, p
            assert "retrieval_date" not in text, p


def test_manifest_lists_input_hashes_for_every_quarter(tmp_path):
    """Kind: example. Tolerance: none (sha256 compared to independent hashlib).
    Cannot catch: hashes of the right file recorded under the wrong quarter label."""
    import hashlib
    cache = _make_cache(tmp_path, _SAME)
    rc, out = _run(tmp_path, cache)
    man = json.loads((out / "manifest.json").read_text())
    for q in (1, 2, 3, 4):
        z = cache / f"DB1BMarket_2019_{q}.zip"
        assert man["quarters"][str(q)]["db1b"]["sha256"] == hashlib.sha256(z.read_bytes()).hexdigest()
        assert man["quarters"][str(q)]["db1b"]["path"] == z.name
        assert [t["path"] for t in man["quarters"][str(q)]["t100"]] == [
            f"t100_2019_{m:02d}.csv" for m in annual.QUARTER_MONTHS[q]]


# ── CLI wiring ─────────────────────────────────────────────────────────────

def test_cli_annual_subcommand_dispatches_and_exit_code_propagates(tmp_path):
    """Kind: example. Tolerance: none. Cannot catch: a wrong perf function (faked here)."""
    import cli
    from unittest import mock
    cache = _make_cache(tmp_path, _SAME)
    out = tmp_path / "o"; out.mkdir()
    # NW-51: the CLI default is --species all; this fake perf reports fuel/NOx only,
    # so ask for the legacy output explicitly (the mismatch is refused: see test_species_wiring).
    argv = ["annual", "--cache", str(cache), "--region", "BOS,ORD,SFO", "--hubs", "ORD", "--out", str(out),
            "--species", "none"]
    with mock.patch("cli._build_real_perf", return_value=_fake_perf):
        assert cli._dispatch(argv) == 0
        assert (out / "annual_totals.json").exists()
        out2 = tmp_path / "o2"; out2.mkdir()
        (cache / "DB1BMarket_2019_4.zip").unlink()
        assert cli._dispatch(argv[:7] + ["--out", str(out2), "--species", "none"]) != 0
        assert list(out2.iterdir()) == []
