"""
test_airport_aliases.py — NW-50: BTS airport codes whose IATA code was
reassigned (or retired) in the 2026 OurAirports snapshot still need coordinates.

Scientific contract
-------------------
BTS 2019 uses the airport codes in force in 2019; the OurAirports snapshot
(2026) reflects today's codes.  PBI (West Palm Beach) is now OurAirports
iata_code DJT, with the old code kept only in `keywords`; ISN (Sloulin Field,
Williston ND) is a *closed* record whose only link is the keyword ISN; SSB is
an ordinary exact IATA match that was missed only because the code universe
was T-100 Q1 only.  Resolution is tiered and source-backed (no hand-typed
coordinates):

    iata     exact non-closed iata_code
    ident    ICAO-style ident K<code> / FAA local_code, non-closed, US-region
    keyword  exact comma-separated token in `keywords`, US-region; non-closed
             preferred, a closed record only when it is the sole candidate

A tier that finds several candidates must NOT guess: the code is reported as
ambiguous (DTT = Detroit metro code, matches both DTW and YIP).

Mistakes these tests are designed to catch
------------------------------------------
* alias tier missing  -> PBI/ISN stay unresolved (national run drops 1.5 % of pax)
* no country restriction -> ISN resolves to Isla Natividad, Mexico (MX-0020)
* tier order wrong / alias overriding an exact IATA match
* silently picking one of several candidates (DTT)
* closed records matched on exact IATA (ZZX must stay unmatched)
* coordinates not coming from the cited OurAirports record
* result depends on OurAirports row order

Expected values below are copied from the OurAirports source rows for the
named idents (KPBI, US-11527, VI32, KL41), never computed by the code under test.
"""
from __future__ import annotations

import csv
import importlib.util
import json
import os
import pathlib
import random
import subprocess
import sys

import pandas as pd
import pytest

_THIS = pathlib.Path(__file__).resolve().parent
_PROJECT = _THIS.parent
_SRC = _PROJECT / "src"
_DATA = _PROJECT / "data"
_SCRIPT = _PROJECT / "scripts" / "build_airports.py"
_FIX = _THIS / "fixtures" / "airports"
_OA_ALIAS = _FIX / "ourairports_alias_sample.csv"
_T100_ALIAS = _FIX / "t100_alias_sample.csv"
_DB1B_ALIAS = _FIX / "db1b_alias_sample.csv"

sys.path.insert(0, str(_SRC))

_BTS = pathlib.Path(
    os.environ.get("BTS_CACHE_DIR", _PROJECT.parent / "data" / "bts-cache")
)
_FULL_OA = _BTS / "ourairports_airports.csv"
_T100_FULL = [_BTS / f"t100_2019_{m:02d}.csv" for m in range(1, 13)]
_DB1B_FULL = [_BTS / f"DB1BMarket_2019_{q}.zip" for q in (1, 2, 3, 4)]
_HAVE_FULL = _FULL_OA.exists() and all(p.exists() for p in _T100_FULL + _DB1B_FULL)


def _load_script():
    spec = importlib.util.spec_from_file_location("build_airports", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["build_airports"] = mod
    spec.loader.exec_module(mod)
    return mod


ba = _load_script()


def _oa() -> pd.DataFrame:
    return pd.read_csv(_OA_ALIAS, dtype=str, keep_default_na=False)


def _resolve(codes, oa=None):
    return ba.resolve_airport_codes(_oa() if oa is None else oa, codes)


# Source values (OurAirports rows), independent of the code under test
KPBI = (26.683201, -80.095596)
SLOULIN = (48.177898, -103.641998)  # US-11527 (closed)
VI32 = (17.747908, -64.707928)
KL41 = (36.8125, -111.647003)


# ---------------------------------------------------------------------------
# Per-alias tests (AC #2)
# ---------------------------------------------------------------------------


def test_pbi_resolves_to_kpbi_coordinates():
    """PBI: keyword + ICAO ident K<code>; OurAirports iata_code is now DJT."""
    resolved, unresolved = _resolve(["PBI"])
    assert "PBI" not in unresolved
    r = resolved["PBI"]
    assert (r.lat, r.lon) == pytest.approx(KPBI, abs=1e-9)
    assert r.ident == "KPBI"
    assert r.oa_iata_code == "DJT"  # records *why* an alias was needed
    assert r.method in {"ident", "keyword"}


def test_isn_resolves_to_closed_sloulin_not_mexican_decoy():
    """ISN: only a closed record carries the keyword; MX-0020 has local_code ISN."""
    resolved, unresolved = _resolve(["ISN"])
    assert "ISN" not in unresolved
    r = resolved["ISN"]
    assert r.ident == "US-11527"
    assert (r.lat, r.lon) == pytest.approx(SLOULIN, abs=1e-9)
    assert r.method == "keyword_closed"
    assert r.oa_type == "closed"
    assert r.lat > 0 and r.lon < -100  # Williston ND, not Baja California (-115)


def test_ssb_resolves_by_exact_iata_to_christiansted_seaplane_base():
    resolved, unresolved = _resolve(["SSB"])
    r = resolved["SSB"]
    assert r.method == "iata" and r.ident == "VI32"
    assert (r.lat, r.lon) == pytest.approx(VI32, abs=1e-9)


def test_faa_lid_resolves_via_local_code_to_same_airport_as_new_iata():
    """L41 (FAA lid) -> KL41, the same record whose IATA is now MYH."""
    resolved, _ = _resolve(["L41", "MYH"])
    assert resolved["L41"].method == "ident"
    assert resolved["L41"].ident == "KL41"
    assert (resolved["L41"].lat, resolved["L41"].lon) == pytest.approx(KL41, abs=1e-9)
    assert (resolved["L41"].lat, resolved["L41"].lon) == (
        resolved["MYH"].lat, resolved["MYH"].lon)


def test_hik_keyword_resolves_to_honolulu_record():
    resolved, _ = _resolve(["HIK"])
    assert resolved["HIK"].ident == "PHNL"
    assert resolved["HIK"].method == "keyword"


# ---------------------------------------------------------------------------
# Safety properties of the resolver
# ---------------------------------------------------------------------------


def test_ambiguous_keyword_is_reported_not_guessed():
    """DTT is a keyword of both KDTW and KYIP: refuse to choose."""
    resolved, unresolved = _resolve(["DTT"])
    assert "DTT" not in resolved
    assert sorted(unresolved["DTT"]) == ["KDTW", "KYIP"]


def test_ambiguous_ident_tier_is_reported_not_guessed():
    """One record has ident KAB1, another has FAA local_code AB1: two different
    airports claim the BTS code AB1 -> refuse to choose."""
    base = dict(type="small_airport", latitude_deg="1.0", longitude_deg="1.0",
                iso_country="US", iata_code="", keywords="", name="n")
    oa = pd.DataFrame([
        dict(base, ident="KAB1", local_code="XX9"),
        dict(base, ident="OTHER", local_code="AB1"),
    ])
    resolved, unresolved = ba.resolve_airport_codes(oa, ["AB1"])
    assert resolved == {} and unresolved["AB1"] == ["KAB1", "OTHER"]


def test_ambiguous_keyword_among_open_records_with_closed_decoy_still_ambiguous():
    base = dict(type="small_airport", iso_country="US", iata_code="", local_code="", name="n")
    oa = pd.DataFrame([
        dict(base, ident="A", latitude_deg="1.0", longitude_deg="1.0", keywords="QZ1"),
        dict(base, ident="B", latitude_deg="2.0", longitude_deg="2.0", keywords="QZ1"),
        dict(base, ident="C", latitude_deg="3.0", longitude_deg="3.0", keywords="QZ1", type="closed"),
    ])
    resolved, unresolved = ba.resolve_airport_codes(oa, ["QZ1"])
    assert resolved == {} and unresolved["QZ1"] == ["A", "B"]


def test_unknown_code_is_unresolved_with_no_candidates():
    resolved, unresolved = _resolve(["QQQ"])
    assert resolved == {} and unresolved == {"QQQ": []}


def test_closed_exact_iata_is_not_matched():
    """Pre-existing contract (ZZX): a closed record's iata_code never matches."""
    oa = pd.read_csv(_FIX / "ourairports_sample.csv", dtype=str, keep_default_na=False)
    resolved, unresolved = ba.resolve_airport_codes(oa, ["ZZX", "BOS"])
    assert "ZZX" not in resolved and "BOS" in resolved
    assert "ZZX" in unresolved


def test_exact_iata_wins_over_alias_tiers():
    """Every code with an exact open IATA match uses method 'iata' — even HNL,
    which also appears as a keyword/ident elsewhere."""
    oa = _oa()
    exact = sorted(set(oa.loc[oa.type != "closed", "iata_code"]) - {""})
    resolved, unresolved = ba.resolve_airport_codes(oa, exact)
    assert not unresolved
    assert {r.method for r in resolved.values()} == {"iata"}


def test_open_keyword_candidate_preferred_over_closed():
    oa = pd.DataFrame(
        [
            dict(ident="OLD1", type="closed", latitude_deg="1.0", longitude_deg="1.0",
                 iso_country="US", iata_code="", local_code="", keywords="XYZ", name="old"),
            dict(ident="NEW1", type="small_airport", latitude_deg="2.0", longitude_deg="2.0",
                 iso_country="US", iata_code="", local_code="", keywords="XYZ", name="new"),
        ]
    )
    resolved, _ = ba.resolve_airport_codes(oa, ["XYZ"])
    assert resolved["XYZ"].ident == "NEW1" and resolved["XYZ"].method == "keyword"


def test_keyword_must_be_whole_token_not_substring():
    oa = pd.DataFrame(
        [dict(ident="A1", type="small_airport", latitude_deg="1.0", longitude_deg="1.0",
              iso_country="US", iata_code="", local_code="", keywords="KPBI, MFWX", name="a")]
    )
    resolved, unresolved = ba.resolve_airport_codes(oa, ["PBI", "MFW"])
    assert resolved == {}  # PBI is a substring of KPBI; MFW of MFWX: neither counts
    assert set(unresolved) == {"PBI", "MFW"}


def test_resolution_coordinates_round_trip_to_cited_record():
    """Property: each resolved lat/lon equals the cited ident's source row."""
    oa = _oa()
    codes = ["PBI", "ISN", "SSB", "L41", "HIK", "MYH", "BOS", "DEN", "DOV", "ATY"]
    resolved, _ = ba.resolve_airport_codes(oa, codes)
    by_ident = oa.set_index("ident")
    for code, r in resolved.items():
        row = by_ident.loc[r.ident]
        assert (r.lat, r.lon) == (float(row.latitude_deg), float(row.longitude_deg)), code
        assert -90 <= r.lat <= 90 and -180 <= r.lon <= 180


def test_resolution_is_independent_of_oa_row_order():
    oa = _oa()
    codes = ["PBI", "ISN", "SSB", "L41", "HIK", "DTT", "DOV", "QQQ"]
    base_res, base_un = ba.resolve_airport_codes(oa, codes)
    rng = random.Random(50)
    for _ in range(10):
        shuffled = oa.sample(frac=1.0, random_state=rng.randrange(10**6)).reset_index(drop=True)
        res, un = ba.resolve_airport_codes(shuffled, codes)
        assert res == base_res
        assert {k: sorted(v) for k, v in un.items()} == {k: sorted(v) for k, v in base_un.items()}


# ---------------------------------------------------------------------------
# Distance gate: alias coordinates must reproduce BTS's own T-100 DISTANCE
# ---------------------------------------------------------------------------


def _res(code, lat, lon, method):
    return ba.Resolution(code=code, lat=lat, lon=lon, method=method, ident="X",
                         name="n", oa_type="small_airport", oa_iata_code="")


# Hand calculation: 1 degree of latitude on a sphere of R = 3958.7613 mi is
# R * pi / 180 = 69.0934 mi.
ONE_DEG_SM = 3958.7613 * 3.141592653589793 / 180.0


def test_gate_accepts_alias_consistent_with_reported_distance():
    res = {"AAA": _res("AAA", 0.0, 0.0, "iata"), "ZZ1": _res("ZZ1", 5.0, 0.0, "ident")}
    acc, rej = ba.gate_aliases(res, {("AAA", "ZZ1"): 5 * ONE_DEG_SM})
    assert "ZZ1" in acc and not rej


def test_gate_rejects_alias_whose_coordinates_contradict_reported_distance():
    """The catch: a 'local code' that is a different airport than BTS's code."""
    res = {"AAA": _res("AAA", 0.0, 0.0, "iata"), "ZZ1": _res("ZZ1", 20.0, 0.0, "ident")}
    acc, rej = ba.gate_aliases(res, {("AAA", "ZZ1"): 5 * ONE_DEG_SM})
    assert "ZZ1" not in acc and rej["ZZ1"]["reason"] == "t100_distance_mismatch"


def test_gate_rejects_alias_with_no_segment_evidence():
    res = {"AAA": _res("AAA", 0.0, 0.0, "iata"), "ZZ1": _res("ZZ1", 5.0, 0.0, "keyword")}
    acc, rej = ba.gate_aliases(res, {("AAA", "BBB"): 100.0})
    assert "ZZ1" not in acc and rej["ZZ1"]["reason"] == "no_t100_segment_to_exact_airport"


def test_gate_evidence_ignores_other_aliases_only_exact_anchors_count():
    """An alias cannot vouch for another alias."""
    res = {"Z1": _res("Z1", 0.0, 0.0, "ident"), "Z2": _res("Z2", 5.0, 0.0, "ident")}
    acc, rej = ba.gate_aliases(res, {("Z1", "Z2"): 5 * ONE_DEG_SM})
    assert not acc and set(rej) == {"Z1", "Z2"}


def test_gate_every_segment_must_pass_not_just_one():
    res = {"AAA": _res("AAA", 0.0, 0.0, "iata"), "BBB": _res("BBB", 0.0, 10.0, "iata"),
           "ZZ1": _res("ZZ1", 5.0, 0.0, "ident")}
    seg = {("AAA", "ZZ1"): 5 * ONE_DEG_SM, ("BBB", "ZZ1"): 1.0}  # second contradicts
    acc, rej = ba.gate_aliases(res, seg)
    assert "ZZ1" in rej


def test_gate_tolerance_boundary_and_short_hop_floor():
    res = {"AAA": _res("AAA", 0.0, 0.0, "iata"), "ZZ1": _res("ZZ1", 10.0, 0.0, "ident")}
    d = 10 * ONE_DEG_SM
    acc, _ = ba.gate_aliases(res, {("AAA", "ZZ1"): d / 1.04})  # +4 % off: inside 5 %
    assert "ZZ1" in acc
    acc, _ = ba.gate_aliases(res, {("AAA", "ZZ1"): d / 1.07})  # +7 % off: outside
    assert "ZZ1" not in acc
    short = {"AAA": _res("AAA", 0.0, 0.0, "iata"), "ZZ1": _res("ZZ1", 0.0, 0.05, "ident")}
    acc, _ = ba.gate_aliases(short, {("AAA", "ZZ1"): 1.0})  # 3.5 mi vs 1 mi: 10 mi floor
    assert "ZZ1" in acc


def test_gate_never_touches_exact_iata_matches():
    res = {"AAA": _res("AAA", 0.0, 0.0, "iata")}
    acc, rej = ba.gate_aliases(res, {})
    assert acc == res and not rej


def test_script_gates_aliases_with_real_t100_segments(tmp_path):
    """Fixture T-100 DISTANCEs are the great-circle miles between the real source
    coordinates; every alias in the fixture (PBI, ISN, 1B1, HIK, L41) must pass."""
    df, meta = _run(tmp_path, "--db1b-files", str(_DB1B_ALIAS))
    assert {"PBI", "ISN", "1B1", "HIK", "L41"} <= set(df.iata)
    assert meta["rejected_aliases"] == {}


# ---------------------------------------------------------------------------
# DB1B code reader and end-to-end script
# ---------------------------------------------------------------------------


def test_read_db1b_codes_sums_passengers_both_ends():
    codes = ba.read_db1b_codes([_DB1B_ALIAS])
    # PBI 3 (origin); DEN 3+2; ISN 2; SSB 1; ATY 1; BOS 1+1+4; ZZZ 4
    assert codes["PBI"] == 3 and codes["DEN"] == 5 and codes["BOS"] == 6
    assert codes["ZZZ"] == 4 and set(codes) == {"PBI", "DEN", "ISN", "SSB", "ATY", "BOS", "ZZZ"}


def _run(tmp, *extra):
    r = subprocess.run(
        [sys.executable, str(_SCRIPT), "--oa-csv", str(_OA_ALIAS),
         "--t100-csvs", str(_T100_ALIAS), "--out-dir", str(tmp), *extra],
        capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return pd.read_csv(tmp / "airports.csv"), json.loads((tmp / "airports_meta.json").read_text())


def test_script_writes_alias_rows_under_bts_code_and_meta_provenance(tmp_path):
    df, meta = _run(tmp_path, "--db1b-files", str(_DB1B_ALIAS))
    row = df.set_index("iata")
    assert (row.loc["PBI", "lat"], row.loc["PBI", "lon"]) == pytest.approx(KPBI)
    assert (row.loc["ISN", "lat"], row.loc["ISN", "lon"]) == pytest.approx(SLOULIN)
    assert "SSB" in row.index
    assert "DJT" not in row.index  # keyed by the BTS code, not the 2026 IATA
    alias = meta["resolved_aliases"]
    assert alias["PBI"]["ident"] == "KPBI" and alias["PBI"]["oa_iata_code"] == "DJT"
    assert alias["ISN"]["method"] == "keyword_closed"
    assert "SSB" not in alias  # exact IATA matches are not aliases
    assert meta["ambiguous_codes"]["DTT"] == ["KDTW", "KYIP"]
    assert "ZZZ" in meta["unmatched_codes"] and "ZZX" in meta["unmatched_codes"]
    assert meta["unmatched_db1b_passengers"]["ZZZ"] == 4
    assert meta["n_matched"] == len(df) and meta["n_unmatched"] == len(meta["unmatched_codes"])


def test_db1b_only_codes_are_in_universe(tmp_path):
    """ATY appears only in the DB1B file: without --db1b-files it is not built."""
    without, _ = _run(tmp_path / "a")
    with_db1b, _ = _run(tmp_path / "b", "--db1b-files", str(_DB1B_ALIAS))
    assert "ATY" not in set(without.iata) and "ATY" in set(with_db1b.iata)


def test_script_output_is_deterministic(tmp_path):
    a, ma = _run(tmp_path / "a", "--db1b-files", str(_DB1B_ALIAS))
    b, mb = _run(tmp_path / "b", "--db1b-files", str(_DB1B_ALIAS))
    assert a.equals(b)
    assert ma["resolved_aliases"] == mb["resolved_aliases"]


# ---------------------------------------------------------------------------
# Committed data (AC #1, #3): loaded through the production loader
# ---------------------------------------------------------------------------


def test_distance_loader_exposes_alias_airports():
    import distance
    for code, (lat, lon) in {"PBI": KPBI, "ISN": SLOULIN, "SSB": VI32}.items():
        assert code in distance.AIRPORT_COORDS, code
        assert distance.AIRPORT_COORDS[code] == pytest.approx((lat, lon), abs=1e-6)


def test_committed_meta_documents_each_alias():
    meta = json.loads((_DATA / "airports_meta.json").read_text())
    for code in ("PBI", "ISN"):
        assert code in meta["resolved_aliases"], code
        a = meta["resolved_aliases"][code]
        assert {"method", "ident", "name", "oa_type", "oa_iata_code"} <= set(a)
    assert meta["resolved_aliases"]["PBI"]["oa_iata_code"] == "DJT"
    assert meta["db1b_files_used"], "meta must record which DB1B files defined the universe"


@pytest.mark.skipif(not _HAVE_FULL, reason="full bts-cache (OurAirports, 12 T-100 months, 4 DB1B quarters) absent")
def test_every_db1b_and_t100_2019_code_has_coordinates_or_is_explained():
    """AC #1/#3 on real data: all DB1B 2019 codes resolve; remaining T-100
    passenger-config codes are unresolved only if listed in the meta with a
    passenger count that is a tiny share of T-100 passengers."""
    meta = json.loads((_DATA / "airports_meta.json").read_text())
    have = set(pd.read_csv(_DATA / "airports.csv").iata)
    db1b = ba.read_db1b_codes(_DB1B_FULL)
    missing_db1b = {c: p for c, p in db1b.items() if c not in have}
    assert not missing_db1b, f"DB1B codes without coordinates: {missing_db1b}"
    t100 = pd.concat(pd.read_csv(p) for p in _T100_FULL)
    pax = t100[t100.AIRCRAFT_CONFIG == 1]
    codes = set(pax.ORIGIN) | set(pax.DEST)
    unexplained = sorted((codes - have) - set(meta["unmatched_codes"]))
    assert not unexplained
    tot = pax.groupby("ORIGIN").PASSENGERS.sum().add(pax.groupby("DEST").PASSENGERS.sum(), fill_value=0)
    lost = tot[[c for c in tot.index if c not in have]].sum() / tot.sum()
    assert lost < 0.002, f"{lost:.4%} of T-100 endpoint passengers lack coordinates"


@pytest.mark.skipif(not _HAVE_FULL, reason="full bts-cache absent")
def test_pbi_isn_coordinates_agree_with_t100_distance():
    """Differential: independent of OurAirports, BTS's own reported DISTANCE
    (statute miles) must match the haversine from the alias coordinates."""
    import distance
    t = pd.concat(pd.read_csv(p) for p in _T100_FULL)
    t = t[(t.AIRCRAFT_CONFIG == 1) & (t.DISTANCE > 0)]
    for code in ("PBI", "ISN"):
        seg = t[(t.ORIGIN == code) | (t.DEST == code)].groupby(["ORIGIN", "DEST"]).DISTANCE.first()
        seg = [(o, d, dist) for (o, d), dist in seg.items()
               if o in distance.AIRPORT_COORDS and d in distance.AIRPORT_COORDS]
        assert len(seg) >= 3, code
        for o, d, sm in seg:
            ratio = distance.distance_nm(o, d) * 1.150779 / sm
            assert 0.97 <= ratio <= 1.03, (o, d, ratio)
