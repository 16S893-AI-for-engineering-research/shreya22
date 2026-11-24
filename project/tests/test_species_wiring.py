"""
NW-51: per-species LTO/CCD emissions wired into pipeline outputs, manifest, CLI
and the annual subcommand.

Scientific contract (written before the implementation)
-------------------------------------------------------
* Every species in flight_emissions.SPECIES (the registry; never a hard-coded
  list) appears in segments.csv, segment_species.csv, pipeline_totals.json/.csv
  split LTO vs CCD, and the species list + emission-index provenance is in
  manifest.json.  Registering one more species adds it everywhere with no code
  change.
* Totals are the sum over segments (additive); LTO + CCD of fuel equals fuel_kg
  and of NOx equals nox_kg (a perf function that violates this is refused).
* Wiring changes NOTHING that existed before: with a perf function that reports
  no species, outputs keep the legacy files/columns; with species, the legacy
  columns, fuel/NOx totals and flight counts are identical to the legacy run.
* Annual species totals are the sum of the four quarters.

Expected numbers are derived by hand from a fake perf (no OpenAP) except for the
"real OpenAP" tests, which compare species mode against legacy mode of the SAME
code (differential) and against flight_fuel_nox.
Each test states the mistake it should catch.
"""
from __future__ import annotations

import csv
import json
import math
import pathlib
import sys

import pytest

_SRC = pathlib.Path(__file__).resolve().parent.parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import flight_emissions as fe  # noqa: E402
import pipeline  # noqa: E402

PHASES = fe.PHASES


# ── fake species perf, driven by the registry ──────────────────────────────

def _fake_species_perf_for(names):
    """kg per flight: species i (1-based): LTO = i*1.0, CCD = i*2.0; fuel LTO 100, CCD 900.
    NOx is species i of the list too; nox_kg = its LTO+CCD (so the balance holds)."""
    names = tuple(names)

    def perf(code, d):
        if code == "000":
            return None
        sp = {n: {"LTO": (i + 1) * 1.0, "CCD": (i + 1) * 2.0} for i, n in enumerate(names)}
        fuel = {"LTO": 100.0, "CCD": 900.0}
        out = {"fuel_kg": 1000.0, "nox_kg": 10.0, "fuel_phase_kg": fuel, "species_kg": sp}
        if "NOx" in sp:
            out["nox_kg"] = sp["NOx"]["LTO"] + sp["NOx"]["CCD"]
        return out
    return perf


def _legacy_perf(code, d):
    if code == "000":
        return None
    return {"fuel_kg": 1000.0, "nox_kg": 3.0}


_T100_HEADER = ("DEPARTURES_PERFORMED,SEATS,PASSENGERS,DISTANCE,AIR_TIME,"
                "UNIQUE_CARRIER,ORIGIN,DEST,AIRCRAFT_TYPE,AIRCRAFT_CONFIG,YEAR,MONTH\n")


def _inputs(tmp_path):
    """One OD BOS->ORD, 100 pax.  T-100: 10 deps, 1500 seats -> 150 seats/dep, LF 0.8.
    flights = 100 / (150 * 0.8) = 5/6 on BOS->ORD in BOTH structures (direct route)."""
    d = tmp_path / "demand.csv"
    d.write_text("origin,destination,passengers\nBOS,ORD,100.0\n", encoding="utf-8")
    t = tmp_path / "t100.csv"
    t.write_text(_T100_HEADER +
                 "10.0,1500.0,1200.0,867.0,120.0,UA,BOS,ORD,614,1,2019,1\n"
                 "10.0,1500.0,1200.0,867.0,120.0,UA,ORD,BOS,614,1,2019,1\n",
                 encoding="utf-8")
    return d, t


def _run(tmp_path, perf, name="out", **kw):
    d, t = _inputs(tmp_path)
    out = tmp_path / name
    out.mkdir()
    kw.setdefault("leg_mix", "t100")      # NW-56: these tests pin the legacy column layout
    rc = pipeline.run_pipeline(demand_path=str(d), hubs=["ORD"], t100_paths=[str(t)],
                               out_dir=str(out), perf_fn=perf, p2p_rule="all", **kw)
    return rc, out


def _rows(path):
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


FLIGHTS = 100.0 / (150.0 * 0.8)


# ── 1. segments.csv ────────────────────────────────────────────────────────

def test_segments_csv_has_every_registered_species_by_phase_hand_calc(tmp_path):
    """Hand calc, rel 1e-12: flights = 5/6; species i LTO = 5/6 * i, CCD = 5/6 * 2i;
    fuel LTO = 5/6*100.  Catches a species/phase column missing, swapped LTO/CCD,
    or a missing flights weighting."""
    names = tuple(fe.SPECIES)
    assert len(names) >= 2
    rc, out = _run(tmp_path, _fake_species_perf_for(names), species=names)
    assert rc == 0
    rows = _rows(out / "segments.csv")
    assert len(rows) == 2  # p2p + hub_spoke, one segment each
    for r in rows:
        assert math.isclose(float(r["flights"]), FLIGHTS, rel_tol=1e-12)
        assert math.isclose(float(r["fuel_lto_kg"]), FLIGHTS * 100.0, rel_tol=1e-12)
        assert math.isclose(float(r["fuel_ccd_kg"]), FLIGHTS * 900.0, rel_tol=1e-12)
        for i, n in enumerate(names):
            assert math.isclose(float(r[f"{n}_lto_kg"]), FLIGHTS * (i + 1) * 1.0, rel_tol=1e-12), n
            assert math.isclose(float(r[f"{n}_ccd_kg"]), FLIGHTS * (i + 1) * 2.0, rel_tol=1e-12), n


def test_legacy_columns_come_first_and_are_unchanged(tmp_path):
    """Backward compatibility: the original eight columns keep name and position,
    new columns are appended.  Catches a reordering that breaks existing readers
    (scripts/check_national_run.py reads columns by name, others may not)."""
    names = tuple(fe.SPECIES)
    rc, out = _run(tmp_path, _fake_species_perf_for(names), species=names)
    header = (out / "segments.csv").read_text().splitlines()[0].split(",")
    assert header[:8] == ["structure", "origin", "dest", "passengers", "flights",
                          "fuel_kg", "nox_kg", "unmapped_share"]


def test_perf_without_species_keeps_legacy_files_and_columns(tmp_path):
    """Regression: a legacy perf (fuel/NOx only, as every pre-NW-51 caller) gives the
    legacy segments.csv header, no species files, no 'species' in manifest/totals.
    Catches wiring that adds species output unconditionally."""
    rc, out = _run(tmp_path, _legacy_perf)
    assert rc == 0
    assert (out / "segments.csv").read_text().splitlines()[0] == (
        "structure,origin,dest,passengers,flights,fuel_kg,nox_kg,unmapped_share")
    assert not (out / "segment_species.csv").exists()
    assert "species" not in json.loads((out / "manifest.json").read_text())
    tot = json.loads((out / "pipeline_totals.json").read_text())
    assert "species" not in tot and "species_kg" not in tot["p2p"]


def test_species_mode_does_not_change_legacy_numbers(tmp_path):
    """Differential: same fuel/NOx fake in legacy and species mode -> identical
    flights, fuel_kg, nox_kg columns/totals (AC#3 at unit level)."""
    names = tuple(fe.SPECIES)
    rc1, out1 = _run(tmp_path, _legacy_perf, "legacy")
    perf = _fake_species_perf_for(names)

    def same_legacy(code, d):  # species perf but legacy fuel/NOx identical to _legacy_perf
        r = perf(code, d)
        if r is None:
            return None
        r = dict(r)
        r["fuel_kg"] = 1000.0
        r["nox_kg"] = 3.0
        r["species_kg"] = {k: dict(v) for k, v in r["species_kg"].items()}
        r["species_kg"]["NOx"] = {"LTO": 1.0, "CCD": 2.0}   # 3.0 = nox_kg
        return r
    rc2, out2 = _run(tmp_path, same_legacy, "species", species=names)
    assert rc1 == rc2 == 0
    a, b = _rows(out1 / "segments.csv"), _rows(out2 / "segments.csv")
    for ra, rb in zip(a, b):
        for k in ra:
            assert ra[k] == rb[k], k
    ta = json.loads((out1 / "pipeline_totals.json").read_text())
    tb = json.loads((out2 / "pipeline_totals.json").read_text())
    for s in ("p2p", "hub_spoke"):
        for k in ta[s]:
            assert ta[s][k] == tb[s][k], (s, k)


# ── 2. pipeline_totals ─────────────────────────────────────────────────────

def test_pipeline_totals_json_species_split_lto_ccd_hand_calc(tmp_path):
    names = tuple(fe.SPECIES)
    rc, out = _run(tmp_path, _fake_species_perf_for(names), species=names)
    tot = json.loads((out / "pipeline_totals.json").read_text())
    assert tot["species"] == list(names)
    for s in ("p2p", "hub_spoke"):
        assert set(tot[s]["species_kg"]) == set(names)
        for i, n in enumerate(names):
            assert math.isclose(tot[s]["species_kg"][n]["LTO"], FLIGHTS * (i + 1), rel_tol=1e-12)
            assert math.isclose(tot[s]["species_kg"][n]["CCD"], FLIGHTS * 2 * (i + 1), rel_tol=1e-12)
        assert math.isclose(tot[s]["fuel_phase_kg"]["LTO"], FLIGHTS * 100.0, rel_tol=1e-12)
        assert math.isclose(tot[s]["fuel_phase_kg"]["CCD"], FLIGHTS * 900.0, rel_tol=1e-12)


def test_totals_equal_sum_over_segments_for_every_species_phase(tmp_path):
    """Property (additivity), rel 1e-12: pipeline totals == column sums of segments.csv
    per structure.  Catches totals computed from a different source than the segment rows."""
    d = tmp_path / "demand.csv"
    d.write_text("origin,destination,passengers\nBOS,SFO,100.0\nSFO,ORD,60.0\nBOS,ORD,40.0\n",
                 encoding="utf-8")
    t = tmp_path / "t100.csv"
    rows = ""
    for o, x, dist in (("BOS", "ORD", 867.0), ("ORD", "BOS", 867.0), ("ORD", "SFO", 1600.0),
                       ("SFO", "ORD", 1600.0), ("BOS", "SFO", 2704.0), ("SFO", "BOS", 2704.0)):
        rows += f"10.0,1500.0,1200.0,{dist},120.0,UA,{o},{x},614,1,2019,1\n"
    t.write_text(_T100_HEADER + rows, encoding="utf-8")
    names = tuple(fe.SPECIES)
    out = tmp_path / "o"
    out.mkdir()
    assert pipeline.run_pipeline(demand_path=str(d), hubs=["ORD"], t100_paths=[str(t)],
                                 out_dir=str(out), perf_fn=_fake_species_perf_for(names),
                                 p2p_rule="all", species=names) == 0
    tot = json.loads((out / "pipeline_totals.json").read_text())
    segs = _rows(out / "segments.csv")
    for s in ("p2p", "hub_spoke"):
        mine = [r for r in segs if r["structure"] == s]
        for n in names:
            for ph in PHASES:
                col = f"{n}_{ph.lower()}_kg"
                assert math.isclose(sum(float(r[col]) for r in mine),
                                    tot[s]["species_kg"][n][ph], rel_tol=1e-12), (s, n, ph)


def test_hub_spoke_has_more_legs_so_more_species_than_direct(tmp_path):
    """Hand calc, not a hypothesis: BOS->SFO via ORD is 2 legs vs 1 nonstop with the same
    fake per-flight masses, so hub_spoke species total is exactly 2x p2p's when every
    segment has the same flights (100 pax each).  Catches species summed over the wrong
    structure's segments."""
    d = tmp_path / "demand.csv"
    d.write_text("origin,destination,passengers\nBOS,SFO,100.0\n", encoding="utf-8")
    t = tmp_path / "t100.csv"
    rows = ""
    for o, x, dist in (("BOS", "ORD", 867.0), ("ORD", "SFO", 1600.0), ("BOS", "SFO", 2704.0)):
        rows += f"10.0,1500.0,1200.0,{dist},120.0,UA,{o},{x},614,1,2019,1\n"
    t.write_text(_T100_HEADER + rows, encoding="utf-8")
    names = tuple(fe.SPECIES)
    out = tmp_path / "o"
    out.mkdir()
    assert pipeline.run_pipeline(demand_path=str(d), hubs=["ORD"], t100_paths=[str(t)],
                                 out_dir=str(out), perf_fn=_fake_species_perf_for(names),
                                 p2p_rule="all", species=names) == 0
    tot = json.loads((out / "pipeline_totals.json").read_text())
    for n in names:
        for ph in PHASES:
            assert math.isclose(tot["hub_spoke"]["species_kg"][n][ph],
                                2 * tot["p2p"]["species_kg"][n][ph], rel_tol=1e-12)


def test_pipeline_totals_csv_rows_for_species_and_phase_with_ratio(tmp_path):
    names = tuple(fe.SPECIES)
    rc, out = _run(tmp_path, _fake_species_perf_for(names), species=names)
    rows = {(r["structure"], r["metric"]): r for r in _rows(out / "pipeline_totals.csv")}
    tot = json.loads((out / "pipeline_totals.json").read_text())
    for s in ("p2p", "hub_spoke"):
        for n in names:
            for ph in PHASES:
                r = rows[(s, f"{n}_{ph.lower()}_kg")]
                assert math.isclose(float(r["value"]), tot[s]["species_kg"][n][ph], rel_tol=1e-12)
                assert math.isclose(float(r["hub_over_p2p_ratio"]), 1.0, rel_tol=1e-12)
        assert (s, "fuel_lto_kg") in rows and (s, "fuel_ccd_kg") in rows
    # legacy rows still there
    assert ("p2p", "fuel_kg") in rows and ("hub_spoke", "nox_kg") in rows


# ── 3. long-format segment file (uses flight_emissions.species_rows) ───────

def test_segment_species_csv_equals_species_rows_of_network_perf(tmp_path):
    """Differential: segment_species.csv == flight_emissions.species_rows(network_perf(...))
    for each structure, same order.  Catches a second, divergent flattening."""
    names = tuple(fe.SPECIES)
    perf = _fake_species_perf_for(names)
    rc, out = _run(tmp_path, perf, species=names)
    got = [(r["structure"], r["origin"], r["dest"], r["species"], r["phase"], float(r["kg"]))
           for r in _rows(out / "segment_species.csv")]
    from networks import load_demand, build_routes_point_to_point, build_routes_hub_spoke
    from fleet import load_t100, aircraft_mix
    from network_perf import network_perf
    from distance import distance_nm
    d, t = _inputs(tmp_path)
    demand = load_demand(str(d))
    mix = aircraft_mix(load_t100([str(t)]), {"BOS", "ORD"})
    expect = []
    for struct, routes in (("p2p", build_routes_point_to_point(demand)),
                           ("hub_spoke", build_routes_hub_spoke(demand, hubs=["ORD"]))):
        res = network_perf(routes, mix, perf, distance_nm, allow_missing=True)
        expect += [(struct, o, x, sp, ph, kg) for (o, x, sp, ph, kg) in fe.species_rows(res)]
    assert len(got) == len(expect) == 2 * (1 + len(names)) * 2
    for g, e in zip(got, expect):
        assert g[:5] == e[:5]
        assert math.isclose(g[5], e[5], rel_tol=1e-12)


# ── 4. manifest provenance ─────────────────────────────────────────────────

def test_manifest_records_species_list_and_ei_provenance(tmp_path):
    names = tuple(fe.SPECIES)
    rc, out = _run(tmp_path, _fake_species_perf_for(names), species=names)
    man = json.loads((out / "manifest.json").read_text())
    sp = man["species"]
    assert sp["names"] == list(names)
    for n in names:
        assert sp["registry"][n]["basis"] == fe.SPECIES[n].basis
        assert sp["registry"][n]["source"] == fe.SPECIES[n].source
    assert sp["phases"]["LTO"] and sp["phases"]["CCD"]
    assert sp["lto_ceiling_ft"] == fe.LTO_CEILING_FT
    assert sp["provisional"] is True            # until NW-41 fixes the adjoint species list
    assert "segment_species.csv" in man["outputs"]
    assert man["parameters"]["species"] == list(names)
    # engines behind the aircraft in the region mix (614 -> b738), with EEDB uid + nvPM source
    eng = {e["openap"]: e for e in sp["engines"]}
    assert "b738" in eng
    assert eng["b738"]["eedb_uid"] and eng["b738"]["nvpm_source"] in ("EEDB-measured", "FOA3-from-SN")


def test_manifest_hashes_cover_new_files(tmp_path):
    import hashlib
    names = tuple(fe.SPECIES)
    rc, out = _run(tmp_path, _fake_species_perf_for(names), species=names)
    man = json.loads((out / "manifest.json").read_text())
    for fname, meta in man["outputs"].items():
        assert meta["sha256"] == hashlib.sha256((out / fname).read_bytes()).hexdigest(), fname
    assert {"segments.csv", "segment_species.csv", "pipeline_totals.json"} <= set(man["outputs"])


def test_manifest_records_perf_emission_parameters_when_reported(tmp_path):
    names = tuple(fe.SPECIES)
    perf = _fake_species_perf_for(names)
    perf.emission_config = lambda: {"fuel_sulfur_ppm": 600.0, "s6_fraction": 0.02}
    rc, out = _run(tmp_path, perf, species=names)
    man = json.loads((out / "manifest.json").read_text())["species"]
    assert man["emission_parameters"] == {"fuel_sulfur_ppm": 600.0, "s6_fraction": 0.02}


def test_model_txt_documents_species_limitations(tmp_path):
    names = tuple(fe.SPECIES)
    rc, out = _run(tmp_path, _fake_species_perf_for(names), species=names)
    txt = (out / "MODEL.txt").read_text()
    for n in names:
        assert n in txt
    for phrase in ("taxi", "provisional", "nw-41"):
        assert phrase in txt.lower(), phrase


# ── 5. registry-driven: nothing hard-coded ─────────────────────────────────

def test_newly_registered_species_flows_to_every_output_without_code_change(tmp_path):
    """Extensibility (NW-41 will add species): one register_species call, nothing else."""
    fe.register_species("TESTSPEC", lambda c: 2.0 * c.ffac, basis="test basis", source="test source")
    try:
        names = tuple(fe.SPECIES)
        assert "TESTSPEC" in names
        rc, out = _run(tmp_path, _fake_species_perf_for(names), species=names)
        assert rc == 0
        assert "TESTSPEC_lto_kg" in (out / "segments.csv").read_text().splitlines()[0]
        assert "TESTSPEC" in json.loads((out / "pipeline_totals.json").read_text())["p2p"]["species_kg"]
        assert any(r["species"] == "TESTSPEC" for r in _rows(out / "segment_species.csv"))
        assert json.loads((out / "manifest.json").read_text())["species"]["registry"]["TESTSPEC"][
            "source"] == "test source"
    finally:
        fe.unregister_species("TESTSPEC")


def test_species_reported_but_not_registered_is_refused(tmp_path):
    """Negative: no provenance -> no output.  Catches silently writing species whose EI
    source is unknown."""
    perf = _fake_species_perf_for(("NOx", "MYSTERY"))
    rc, out = _run(tmp_path, perf)
    assert rc != 0
    assert list(out.iterdir()) == []


def test_requested_species_must_equal_reported_species(tmp_path):
    """Negative: asking for a set the perf function does not report (either direction)
    is an error, not a silent partial table."""
    names = tuple(fe.SPECIES)
    rc, out = _run(tmp_path, _fake_species_perf_for(names[:-1]), species=names)
    assert rc != 0 and list(out.iterdir()) == []
    rc, out2 = _run(tmp_path, _fake_species_perf_for(names), "out2", species=names[:-1])
    assert rc != 0 and list(out2.iterdir()) == []
    rc, out3 = _run(tmp_path, _legacy_perf, "out3", species=names)
    assert rc != 0 and list(out3.iterdir()) == []


def test_phase_sum_must_equal_scalar_fuel_and_nox(tmp_path):
    """Negative, rel 1e-9: LTO+CCD must reproduce fuel_kg / nox_kg; a perf function that
    breaks that (e.g. mixed trajectories) is refused with exit 3 and nothing written."""
    names = tuple(fe.SPECIES)
    good = _fake_species_perf_for(names)

    def bad_fuel(code, d):
        r = good(code, d)
        if r is not None:
            r = dict(r, fuel_kg=r["fuel_kg"] * 1.01)
        return r

    def bad_nox(code, d):
        r = good(code, d)
        if r is not None:
            r = dict(r, nox_kg=r["nox_kg"] * 1.01)
        return r
    for i, p in enumerate((bad_fuel, bad_nox)):
        rc, out = _run(tmp_path, p, f"o{i}", species=names)
        assert rc == 3 and list(out.iterdir()) == []


def test_unmapped_share_excluded_from_species_like_fuel(tmp_path):
    """The unmapped treatment still works with species: a code whose perf is None
    contributes no species mass and no fuel, and is still counted as unmapped."""
    names = tuple(fe.SPECIES)
    d, t = _inputs(tmp_path)
    t.write_text(_T100_HEADER +
                 "5.0,750.0,600.0,867.0,120.0,UA,BOS,ORD,614,1,2019,1\n"
                 "5.0,750.0,600.0,867.0,120.0,UA,BOS,ORD,000,1,2019,1\n"
                 "10.0,1500.0,1200.0,867.0,120.0,UA,ORD,BOS,614,1,2019,1\n", encoding="utf-8")
    out = tmp_path / "o"
    out.mkdir()
    assert pipeline.run_pipeline(demand_path=str(d), hubs=["ORD"], t100_paths=[str(t)],
                                 out_dir=str(out), perf_fn=_fake_species_perf_for(names),
                                 p2p_rule="all", species=names) == 0
    tot = json.loads((out / "pipeline_totals.json").read_text())
    assert math.isclose(tot["p2p"]["unmapped_share"], 0.5, rel_tol=1e-12)
    # half the departures are mapped: species mass is exactly half of the all-mapped case
    assert math.isclose(tot["p2p"]["species_kg"][names[0]]["LTO"], 0.5 * FLIGHTS * 1.0, rel_tol=1e-12)


def test_species_outputs_deterministic(tmp_path):
    names = tuple(fe.SPECIES)
    _, a = _run(tmp_path, _fake_species_perf_for(names), "a", species=names)
    _, b = _run(tmp_path, _fake_species_perf_for(names), "b", species=names)
    assert sorted(p.name for p in a.iterdir()) == sorted(p.name for p in b.iterdir())
    for p in a.iterdir():
        assert p.read_bytes() == (b / p.name).read_bytes(), p.name


def test_scaling_demand_scales_species_linearly(tmp_path):
    """Metamorphic, rel 1e-12: doubling demand doubles every species/phase total."""
    names = tuple(fe.SPECIES)
    _, a = _run(tmp_path, _fake_species_perf_for(names), "a", species=names)
    _, b = _run(tmp_path, _fake_species_perf_for(names), "b", species=names, scale=2.0)
    ta = json.loads((a / "pipeline_totals.json").read_text())
    tb = json.loads((b / "pipeline_totals.json").read_text())
    for n in names:
        for ph in PHASES:
            assert math.isclose(tb["p2p"]["species_kg"][n][ph], 2 * ta["p2p"]["species_kg"][n][ph],
                                rel_tol=1e-12)


# ── 6. CachedPerf species mode ─────────────────────────────────────────────

def test_cachedperf_default_unchanged_has_only_legacy_keys():
    from perf_cache import CachedPerf
    cp = CachedPerf(evaluate=lambda ac, d: {"fuel_kg": 1.0, "nox_kg": 2.0}, code_map={"614": "b738"})
    assert cp("614", 500.0) == {"fuel_kg": 1.0, "nox_kg": 2.0}
    assert cp.emission_config() is None


def _sp_eval(ac, d):
    return {"fuel_kg": 1000.0, "nox_kg": 3.0, "fuel_phase_kg": {"LTO": 100.0, "CCD": 900.0},
            "species_kg": {"NOx": {"LTO": 1.0, "CCD": 2.0}}}


def test_cachedperf_species_mode_passes_species_through_and_reports_config():
    from perf_cache import CachedPerf
    cp = CachedPerf(evaluate=_sp_eval, code_map={"614": "b738"}, species=("NOx",))
    r = cp("614", 503.0)
    assert r["species_kg"] == {"NOx": {"LTO": 1.0, "CCD": 2.0}}
    assert r["fuel_phase_kg"] == {"LTO": 100.0, "CCD": 900.0}
    assert cp.emission_config()["species"] == ["NOx"]
    assert cp.emission_config()["fuel_sulfur_ppm"] == 600.0


def test_cachedperf_species_mode_rejects_evaluator_without_species():
    """Negative: an evaluator that silently drops species would understate them."""
    from perf_cache import CachedPerf
    cp = CachedPerf(evaluate=lambda ac, d: {"fuel_kg": 1.0, "nox_kg": 2.0},
                    code_map={"614": "b738"}, species=("NOx",))
    with pytest.raises(ValueError, match="species"):
        cp("614", 500.0)


def test_cachedperf_species_cache_roundtrip_and_fingerprint(tmp_path):
    from perf_cache import CachedPerf, default_fingerprint
    path = tmp_path / "c.json"
    calls = []

    def ev(ac, d):
        calls.append((ac, d))
        return _sp_eval(ac, d)
    cp = CachedPerf(evaluate=ev, code_map={"614": "b738"}, species=("NOx",), path=path)
    x = cp("614", 777.0)
    cp.save()
    calls.clear()
    cp2 = CachedPerf(evaluate=ev, code_map={"614": "b738"}, species=("NOx",), path=path)
    assert cp2("614", 777.0) == x and calls == []
    # a cache written for a different species set / sulfur assumption must not be reused
    for kw in (dict(species=("NOx", "HC")), dict(species=("NOx",), fuel_sulfur_ppm=300.0),
               dict(species=("NOx",), s6_fraction=0.05), dict(species=None)):
        calls.clear()
        cp3 = CachedPerf(evaluate=ev, code_map={"614": "b738"}, path=path, **kw)
        try:
            cp3("614", 777.0)
        except ValueError:
            pass
        assert calls == [("b738", 780.0)] or calls == [("b738", 780.0)], kw
    assert default_fingerprint()  # legacy fingerprint function still available


def test_cachedperf_species_mode_still_honours_unmapped_treatment():
    import fleet
    from perf_cache import CachedPerf
    code = next(c for c in sorted(fleet.FALLBACK_OPENAP) if fleet.BTS_TO_OPENAP.get(c) is None)
    assert CachedPerf(evaluate=_sp_eval, species=("NOx",), treatment="size_class")(code, 500.0) is not None
    assert CachedPerf(evaluate=_sp_eval, species=("NOx",), treatment="exclude")(code, 500.0) is None


def test_every_openap_model_the_pipeline_can_use_has_an_eedb_engine():
    """Regression for the c550/glf6 gap found while wiring (NW-37 fallback models had no
    EEDB row, so species mode raised KeyError under the default size_class treatment)."""
    import fleet
    models = {v for v in fleet.BTS_TO_OPENAP.values() if v} | set(fleet.FALLBACK_OPENAP.values())
    for ac in sorted(models):
        rec = fe.engine_record_for(ac)
        assert rec.nvpm_source in ("EEDB-measured", "FOA3-from-SN"), ac
        assert all(math.isfinite(v) and v >= 0 for v in rec.nvpm_ei_mg_per_kg), ac


@pytest.mark.parametrize("code", ["614", "479", "667"])   # b738 exact; c550 / glf6 fallbacks
def test_real_openap_species_mode_legacy_numbers_bit_identical(code):
    """Differential, EXACT equality (AC#3): in species mode fuel_kg and nox_kg are the same
    floats as legacy mode (both from openap_perf.flight_fuel_nox); LTO+CCD matches them to
    1e-9 relative; every registered species is present and finite, non-negative."""
    from perf_cache import CachedPerf
    names = tuple(fe.SPECIES)
    leg = CachedPerf(treatment="size_class")(code, 640.0)
    new = CachedPerf(treatment="size_class", species=names)(code, 640.0)
    assert leg["fuel_kg"] == new["fuel_kg"] and leg["nox_kg"] == new["nox_kg"]
    assert set(new["species_kg"]) == set(names)
    fuel = new["fuel_phase_kg"]
    assert math.isclose(fuel["LTO"] + fuel["CCD"], new["fuel_kg"], rel_tol=1e-9)
    nox = new["species_kg"]["NOx"]
    assert math.isclose(nox["LTO"] + nox["CCD"], new["nox_kg"], rel_tol=1e-9)
    for sp in names:
        for ph in PHASES:
            assert math.isfinite(new["species_kg"][sp][ph]) and new["species_kg"][sp][ph] >= 0.0


def test_real_openap_prefetch_parallel_equals_serial_in_species_mode():
    from perf_cache import CachedPerf
    names = tuple(fe.SPECIES)
    pairs = [("614", 480.0), ("612", 300.0)]
    a = CachedPerf(species=names)
    a.prefetch(pairs, workers=1)
    b = CachedPerf(species=names)
    b.prefetch(pairs, workers=2)
    for code, d in pairs:
        assert a(code, d) == b(code, d)


def test_real_openap_pipeline_species_run_matches_legacy_run_exactly(tmp_path):
    """AC#3 at pipeline level with real OpenAP on a tiny network: the legacy columns/totals of a
    species run are byte-for-byte those of a legacy run; species NOx LTO+CCD == nox_kg."""
    from perf_cache import CachedPerf
    names = tuple(fe.SPECIES)
    d, t = _inputs(tmp_path)
    t.write_text(_T100_HEADER +
                 "6.0,900.0,700.0,867.0,120.0,UA,BOS,ORD,614,1,2019,1\n"
                 "4.0,200.0,150.0,867.0,120.0,UA,BOS,ORD,479,1,2019,1\n"
                 "10.0,1500.0,1200.0,867.0,120.0,UA,ORD,BOS,614,1,2019,1\n", encoding="utf-8")
    outs = {}
    for label, perf, sp in (("legacy", CachedPerf(), None), ("species", CachedPerf(species=names), names)):
        out = tmp_path / label
        out.mkdir()
        assert pipeline.run_pipeline(demand_path=str(d), hubs=["ORD"], t100_paths=[str(t)],
                                     out_dir=str(out), perf_fn=perf, p2p_rule="all", species=sp) == 0
        outs[label] = out
    la = _rows(outs["legacy"] / "segments.csv")
    sb = _rows(outs["species"] / "segments.csv")
    for ra, rb in zip(la, sb):
        for k in ra:
            assert ra[k] == rb[k], k
    tl = json.loads((outs["legacy"] / "pipeline_totals.json").read_text())
    ts = json.loads((outs["species"] / "pipeline_totals.json").read_text())
    for s in ("p2p", "hub_spoke"):
        for k in tl[s]:
            assert tl[s][k] == ts[s][k], (s, k)
        nox = ts[s]["species_kg"]["NOx"]
        assert math.isclose(nox["LTO"] + nox["CCD"], ts[s]["nox_kg"], rel_tol=1e-9)
        assert ts[s]["species_kg"]["SO2"]["LTO"] > 0.0 and ts[s]["species_kg"]["nvPM"]["CCD"] > 0.0
        man = json.loads((outs["species"] / "manifest.json").read_text())["species"]
        assert {e["openap"] for e in man["engines"]} == {"b738", "c550"}


# ── 7. CLI ─────────────────────────────────────────────────────────────────

def test_cli_pipeline_species_default_is_whole_registry_and_forwarded(monkeypatch, tmp_path):
    import cli
    got = {}
    monkeypatch.setattr(pipeline, "run_pipeline", lambda **kw: got.update(kw) or 0)
    assert cli.main_pipeline(["--demand", "d.csv", "--hubs", "ORD", "--t100", "t.csv",
                              "--out", str(tmp_path)]) == 0
    assert tuple(got["species"]) == tuple(fe.SPECIES)
    assert got["perf_fn"].emission_config()["species"] == list(fe.SPECIES)
    assert got["unmapped_treatment"] == "size_class"      # unchanged default


def test_cli_pipeline_species_default_follows_registry(monkeypatch, tmp_path):
    import cli
    fe.register_species("TESTSPEC", lambda c: c.ffac, basis="b", source="s")
    try:
        got = {}
        monkeypatch.setattr(pipeline, "run_pipeline", lambda **kw: got.update(kw) or 0)
        # NW-55: a registered species with no APU rule is refused under the default --ground auto
        # (tested in test_ground_pipeline); this test is about the species forwarding only.
        cli.main_pipeline(["--demand", "d.csv", "--hubs", "ORD", "--t100", "t.csv", "--out", str(tmp_path),
                           "--ground", "off"])
        assert "TESTSPEC" in got["species"]
    finally:
        fe.unregister_species("TESTSPEC")


@pytest.mark.parametrize("flag,expected", [("none", None), ("NOx,SO2", ("NOx", "SO2")), ("all", "ALL")])
def test_cli_pipeline_species_option(monkeypatch, tmp_path, flag, expected):
    import cli
    got = {}
    monkeypatch.setattr(pipeline, "run_pipeline", lambda **kw: got.update(kw) or 0)
    assert cli.main_pipeline(["--demand", "d.csv", "--hubs", "ORD", "--t100", "t.csv",
                              "--out", str(tmp_path), "--species", flag,
                              "--unmapped-treatment", "exclude"]) == 0
    if expected is None:
        assert got["species"] is None and got["perf_fn"].emission_config() is None
    elif expected == "ALL":
        assert tuple(got["species"]) == tuple(fe.SPECIES)
    else:
        assert tuple(got["species"]) == expected
    assert got["perf_fn"].treatment == "exclude"          # --unmapped-treatment still honoured


def test_cli_pipeline_unknown_species_exit2(monkeypatch, tmp_path, capsys):
    import cli
    monkeypatch.setattr(pipeline, "run_pipeline", lambda **kw: pytest.fail("must not run"))
    assert cli.main_pipeline(["--demand", "d.csv", "--hubs", "ORD", "--t100", "t.csv",
                              "--out", str(tmp_path), "--species", "NOx,BOGUS"]) == 2
    assert "BOGUS" in capsys.readouterr().err


def test_cli_annual_forwards_species(monkeypatch, tmp_path):
    import annual
    import cli
    got = {}
    monkeypatch.setattr(annual, "run_annual", lambda **kw: got.update(kw) or 0)
    assert cli.main_annual(["--cache", str(tmp_path), "--region", "BOS,ORD", "--hubs", "ORD",
                            "--out", str(tmp_path / "o"), "--species", "NOx,nvPM"]) == 0
    assert tuple(got["species"]) == ("NOx", "nvPM")
    assert got["perf_fn"].emission_config()["species"] == ["NOx", "nvPM"]
    got.clear()
    assert cli.main_annual(["--cache", str(tmp_path), "--region", "BOS,ORD", "--hubs", "ORD",
                            "--out", str(tmp_path / "o")]) == 0
    assert tuple(got["species"]) == tuple(fe.SPECIES)


# ── 8. annual ──────────────────────────────────────────────────────────────

def _annual_cache(tmp_path):
    import test_annual as ta
    return ta._make_cache(tmp_path, {1: [("BOS", "ORD", 3), ("ORD", "SFO", 2)],
                                     2: [("BOS", "ORD", 6), ("ORD", "SFO", 2)],
                                     3: [("BOS", "ORD", 1), ("ORD", "SFO", 2)],
                                     4: [("BOS", "ORD", 4), ("ORD", "SFO", 5)]})


def test_annual_species_are_sum_of_quarters_and_recorded(tmp_path):
    import annual
    names = tuple(fe.SPECIES)
    cache = _annual_cache(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    rc = annual.run_annual(year=2019, region=["BOS", "ORD", "SFO"], hubs=["ORD"], cache_dir=cache,
                           out_dir=out, perf_fn=_fake_species_perf_for(names), species=names)
    assert rc == 0
    tot = json.loads((out / "annual_totals.json").read_text())
    for s in ("p2p", "hub_spoke"):
        for n in names:
            for ph in PHASES:
                qsum = math.fsum(tot["quarters"][str(q)][s]["species_kg"][n][ph] for q in (1, 2, 3, 4))
                assert math.isclose(tot["annual"][s]["species_kg"][n][ph], qsum, rel_tol=1e-12)
                assert tot["annual"][s]["species_kg"][n][ph] > 0.0
        for ph in PHASES:
            assert math.isclose(tot["annual"][s]["fuel_phase_kg"][ph],
                                math.fsum(tot["quarters"][str(q)][s]["fuel_phase_kg"][ph]
                                          for q in (1, 2, 3, 4)), rel_tol=1e-12)
    # hub/P2P ratio of annual sums, per species and phase
    r = tot["annual"]["hub_over_p2p_ratio_species_kg"]
    for n in names:
        for ph in PHASES:
            assert math.isclose(r[n][ph], tot["annual"]["hub_spoke"]["species_kg"][n][ph] /
                                tot["annual"]["p2p"]["species_kg"][n][ph], rel_tol=1e-12)
    rows = [l for l in (out / "annual_totals.csv").read_text().splitlines() if "annual,p2p," in l]
    assert any(l.startswith(f"annual,p2p,{names[0]}_lto_kg,") for l in rows)
    man = json.loads((out / "manifest.json").read_text())
    assert man["species"]["names"] == list(names)
    assert {e["openap"] for e in man["species"]["engines"]} == {"b738"}
    assert "registry" in man["species"]
    for q in (1, 2, 3, 4):
        assert (out / "quarters" / f"Q{q}" / "segment_species.csv").exists()


def test_annual_legacy_perf_has_no_species_keys(tmp_path):
    import annual
    cache = _annual_cache(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    rc = annual.run_annual(year=2019, region=["BOS", "ORD", "SFO"], hubs=["ORD"], cache_dir=cache,
                           out_dir=out, perf_fn=_legacy_perf)
    assert rc == 0
    tot = json.loads((out / "annual_totals.json").read_text())
    assert "species_kg" not in tot["annual"]["p2p"]
    assert "species" not in json.loads((out / "manifest.json").read_text())


def test_aggregate_quarters_species_mixed_presence_rejected():
    import annual
    base = {"passengers": 1, "passenger_legs": 1, "flights": 1, "fuel_kg": 1, "nox_kg": 1,
            "unmapped_share": 0.0, "missing_segment_count": 0}
    with_sp = dict(base, species_kg={"NOx": {"LTO": 1.0, "CCD": 2.0}},
                   fuel_phase_kg={"LTO": 0.5, "CCD": 0.5})
    qt = {1: {"p2p": with_sp, "hub_spoke": with_sp}, 2: {"p2p": base, "hub_spoke": base}}
    with pytest.raises(ValueError, match="species"):
        annual.aggregate_quarters(qt, require_all=False)


# ── 9. added after mutation checks (survivors of the first round) ───────────

def test_per_segment_phase_imbalance_refused_even_if_totals_balance(tmp_path):
    """Negative.  Segment A (BOS-ORD, 867 nm) fuel_kg is +1 %, segment B (ORD-SFO, 1600 nm)
    -1 %, with equal flights, so the NETWORK totals still balance while each segment does
    not.  Catches a check that only looks at network totals (compensating errors)."""
    names = tuple(fe.SPECIES)
    good = _fake_species_perf_for(names)

    def comp(code, d):
        r = good(code, d)
        return dict(r, fuel_kg=r["fuel_kg"] * (1.01 if d < 1000 else 0.99))
    dm = tmp_path / "demand.csv"
    dm.write_text("origin,destination,passengers\nBOS,ORD,100.0\nORD,SFO,100.0\n", encoding="utf-8")
    t = tmp_path / "t100.csv"
    t.write_text(_T100_HEADER +
                 "10.0,1500.0,1200.0,867.0,120.0,UA,BOS,ORD,614,1,2019,1\n"
                 "10.0,1500.0,1200.0,1600.0,230.0,UA,ORD,SFO,614,1,2019,1\n", encoding="utf-8")
    out = tmp_path / "o"
    out.mkdir()
    rc = pipeline.run_pipeline(demand_path=str(dm), hubs=["ORD"], t100_paths=[str(t)],
                               out_dir=str(out), perf_fn=comp, p2p_rule="all", species=names)
    assert rc == 3 and list(out.iterdir()) == []


def test_species_none_uses_registry_order_not_alphabetical(tmp_path):
    """With species=None the run's species are those the perf function reports, in REGISTRY
    order (stable column order for downstream readers), not sorted/alphabetical."""
    names = tuple(fe.SPECIES)
    assert list(names) != sorted(names)           # premise: registry order is not alphabetical
    perf = _fake_species_perf_for(tuple(reversed(names)))   # dict order of the perf is irrelevant
    rc, out = _run(tmp_path, perf)
    assert rc == 0
    assert json.loads((out / "pipeline_totals.json").read_text())["species"] == list(names)
    header = (out / "segments.csv").read_text().splitlines()[0].split(",")
    assert header[8:] == ["fuel_lto_kg", "fuel_ccd_kg"] + [f"{n}_{ph}_kg" for n in names for ph in ("lto", "ccd")]


def test_annual_forwards_species_to_every_quarter(tmp_path):
    """run_annual(species=subset) must reach run_pipeline: a perf reporting MORE species than
    the requested subset is then refused (exit != 0, nothing written)."""
    import annual
    names = tuple(fe.SPECIES)
    cache = _annual_cache(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    rc = annual.run_annual(year=2019, region=["BOS", "ORD", "SFO"], hubs=["ORD"], cache_dir=cache,
                           out_dir=out, perf_fn=_fake_species_perf_for(names), species=names[:2])
    assert rc != 0 and list(out.iterdir()) == []
