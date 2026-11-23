#!/usr/bin/env python3
"""
project/scripts/build_airports.py

Reads the OurAirports airports.csv, the BTS T-100 monthly segment CSVs and
(NW-50) the BTS DB1B Market files, resolves every airport code that appears
in them to an OurAirports record, and writes:

  project/data/airports.csv      — iata,lat,lon, keyed by the *BTS* code
  project/data/airports_meta.json — provenance: source_url, download_date,
                                    source_sha256, resolved_aliases (every
                                    code NOT matched by exact iata_code, with
                                    the record and method used),
                                    ambiguous_codes and unmatched_codes

Resolution tiers (NW-50; no coordinates are typed in by hand)
-------------------------------------------------------------
BTS 2019 codes are the codes in force in 2019, OurAirports (2026) lists
today's.  PBI is now iata_code DJT (old code only in `keywords`); ISN is a
closed record linked only by keyword.  For each BTS code, in order:

  1. iata     exact iata_code of a non-closed record
  2. ident    non-closed US-region record whose ident is K<code> or whose
              local_code (FAA LID) is <code>
  3. keyword  US-region record with <code> as an exact comma-separated token
              of `keywords`; non-closed preferred; a closed record is used
              only if it is the sole candidate (method "keyword_closed")

If a tier finds more than one distinct record the code is NOT guessed: it is
listed under ambiguous_codes and left unmatched.

Distance gate (alias tiers 2-3 only)
------------------------------------
FAA local codes / K-idents are not unique to BTS's coding (e.g. BTS "A20",
"C01", "MA2" are *not* the OurAirports records with those local codes).  An
alias is therefore accepted only if its coordinates reproduce BTS's own
reported T-100 DISTANCE (statute miles, independent of OurAirports) for
every T-100 segment joining it to an exactly-matched airport:
|haversine - reported| <= max(5 % of reported, 10 mi).  An alias with no such
segment, or any failing segment, is rejected (rejected_aliases in the meta,
with the evidence) and the code stays unmatched.  Exact IATA matches are
never gated (pre-existing behaviour).

Usage (production — reads from data/bts-cache/: OurAirports, 12 T-100
months, 4 DB1B quarters of 2019):
    python project/scripts/build_airports.py

Usage (test — custom paths):
    python project/scripts/build_airports.py \\
        --oa-csv path/to/ourairports_airports.csv \\
        --t100-csvs path/to/t100_jan.csv path/to/t100_feb.csv \\
        [--db1b-files path/to/DB1BMarket_2019_1.zip ...] \\
        --out-dir path/to/output/

  --db1b-files defaults to the four production DB1B zips only when --oa-csv
  is also left at its production default (so fixture runs stay hermetic).

Source provenance
-----------------
OurAirports airports.csv:
  URL:           https://davidmegginson.github.io/ourairports-data/airports.csv
  Download date: 2026-10-15
  SHA-256:       536d6de0dfeed92d4bbe8fd7411ba6bc14c43251c2161f34b9fbfd50ee3f4113

T-100 files: BTS T-100 Domestic Segment (All Carriers), 2019, all 12 months
  data/bts-cache/t100_2019_01.csv ... t100_2019_12.csv
DB1B files: BTS DB1B Market 2019 Q1-Q4
  data/bts-cache/DB1BMarket_2019_{1,2,3,4}.zip
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
import zipfile
from dataclasses import dataclass

import pandas as pd

# ---------------------------------------------------------------------------
# Hard-coded provenance for the production OurAirports download
# ---------------------------------------------------------------------------

_OA_SOURCE_URL = (
    "https://davidmegginson.github.io/ourairports-data/airports.csv"
)
_OA_DOWNLOAD_DATE = "2026-10-15"
_OA_SHA256 = (
    "536d6de0dfeed92d4bbe8fd7411ba6bc14c43251c2161f34b9fbfd50ee3f4113"
)

# ---------------------------------------------------------------------------
# Default paths (relative to this script's location)
# ---------------------------------------------------------------------------

_SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
_PROJECT_DIR = _SCRIPT_DIR.parent
_REPO_ROOT = _PROJECT_DIR.parent

_DEFAULT_OA_CSV = _REPO_ROOT / "data" / "bts-cache" / "ourairports_airports.csv"
_DEFAULT_T100_CSVS = [
    _REPO_ROOT / "data" / "bts-cache" / f"t100_2019_{m:02d}.csv"
    for m in range(1, 13)
]
_DEFAULT_DB1B_FILES = [
    _REPO_ROOT / "data" / "bts-cache" / f"DB1BMarket_2019_{q}.zip"
    for q in (1, 2, 3, 4)
]
# OurAirports country codes for the US and its territories (BTS "domestic").
_US_REGION = frozenset({"US", "PR", "VI", "GU", "MP", "AS", "UM"})
_DEFAULT_OUT_DIR = _PROJECT_DIR / "data"


# ---------------------------------------------------------------------------
# Core logic
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Resolution:
    """How one BTS airport code was tied to an OurAirports record."""

    code: str
    lat: float
    lon: float
    method: str
    ident: str
    name: str
    oa_type: str
    oa_iata_code: str


def _is_open(row_type: str) -> bool:
    return row_type != "closed"


def resolve_airport_codes(oa: pd.DataFrame, codes):
    """Resolve BTS airport *codes* to OurAirports records (tiers in the module doc).

    Parameters
    ----------
    oa : DataFrame
        OurAirports airports table (needs ident, type, latitude_deg,
        longitude_deg, iso_country, iata_code, local_code, keywords, name).
    codes : iterable[str]

    Returns
    -------
    (resolved, unresolved) : (dict[str, Resolution], dict[str, list[str]])
        ``unresolved`` maps each unresolved code to the sorted idents of the
        candidate records that made the match ambiguous ([] if none found).
    """
    text_cols = [c for c in oa.columns if c not in ("latitude_deg", "longitude_deg")]
    df = oa[text_cols].fillna("").astype(str)
    # keep numeric columns as parsed floats (no str round-trip) so coordinates of
    # airports that matched before NW-50 stay bit-identical
    df["latitude_deg"] = pd.to_numeric(oa["latitude_deg"])
    df["longitude_deg"] = pd.to_numeric(oa["longitude_deg"])
    rows = df.to_dict("records")
    by_ident = {r["ident"]: r for r in rows}

    exact: dict[str, dict] = {}
    for r in rows:
        if _is_open(r["type"]) and r["iata_code"].strip():
            exact.setdefault(r["iata_code"].strip(), r)
            if exact[r["iata_code"].strip()] is not r:
                raise ValueError(
                    f"Duplicate iata_code {r['iata_code']!r} among non-closed "
                    "OurAirports records"
                )

    lid: dict[str, set[str]] = {}
    kw: dict[str, set[str]] = {}
    for r in rows:
        if r["iso_country"] not in _US_REGION:
            continue
        if _is_open(r["type"]):
            ident = r["ident"]
            if len(ident) == 4 and ident.startswith("K"):
                lid.setdefault(ident[1:], set()).add(ident)
            if r["local_code"].strip():
                lid.setdefault(r["local_code"].strip(), set()).add(ident)
        for tok in r["keywords"].split(","):
            tok = tok.strip()
            if tok:
                kw.setdefault(tok, set()).add(r["ident"])

    def make(code: str, method: str, r: dict) -> Resolution:
        return Resolution(
            code=code,
            lat=float(r["latitude_deg"]),
            lon=float(r["longitude_deg"]),
            method=method,
            ident=r["ident"],
            name=r["name"],
            oa_type=r["type"],
            oa_iata_code=r["iata_code"].strip(),
        )

    resolved: dict[str, Resolution] = {}
    unresolved: dict[str, list[str]] = {}
    for code in sorted(set(codes)):
        if code in exact:
            resolved[code] = make(code, "iata", exact[code])
            continue
        ident_hits = sorted(lid.get(code, ()))
        if len(ident_hits) == 1:
            resolved[code] = make(code, "ident", by_ident[ident_hits[0]])
            continue
        if len(ident_hits) > 1:
            unresolved[code] = ident_hits
            continue
        kw_hits = sorted(kw.get(code, ()))
        open_hits = [i for i in kw_hits if _is_open(by_ident[i]["type"])]
        pool = open_hits or kw_hits
        if len(pool) == 1:
            method = "keyword" if open_hits else "keyword_closed"
            resolved[code] = make(code, method, by_ident[pool[0]])
        else:
            unresolved[code] = pool
    return resolved, unresolved


_EARTH_RADIUS_SM = 3958.7613  # mean Earth radius, statute miles (6371.0088 km)
GATE_REL_TOL = 0.05
GATE_ABS_TOL_SM = 10.0


def _haversine_sm(lat1, lon1, lat2, lon2) -> float:
    import math

    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (
        math.sin((p2 - p1) / 2) ** 2
        + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    )
    return 2 * _EARTH_RADIUS_SM * math.asin(min(1.0, math.sqrt(a)))


def gate_aliases(
    resolved: dict[str, Resolution],
    segments: dict[tuple[str, str], float],
) -> tuple[dict[str, Resolution], dict[str, dict]]:
    """Apply the T-100 DISTANCE gate to every non-exact resolution.

    *segments* maps (origin, dest) -> reported DISTANCE in statute miles.
    Returns (accepted, rejected) where *rejected* maps code -> evidence dict.
    """
    accepted: dict[str, Resolution] = {}
    rejected: dict[str, dict] = {}
    for code, r in resolved.items():
        if r.method == "iata":
            accepted[code] = r
            continue
        checks = []
        for (o, d), reported in segments.items():
            if code not in (o, d) or o == d:
                continue
            other = d if o == code else o
            ro = resolved.get(other)
            if ro is None or ro.method != "iata":
                continue
            calc = _haversine_sm(r.lat, r.lon, ro.lat, ro.lon)
            ok = abs(calc - reported) <= max(GATE_REL_TOL * reported, GATE_ABS_TOL_SM)
            checks.append((other, reported, calc, ok))
        if not checks:
            rejected[code] = {"reason": "no_t100_segment_to_exact_airport",
                              "ident": r.ident, "method": r.method}
        elif not all(c[3] for c in checks):
            bad = [c for c in checks if not c[3]]
            rejected[code] = {
                "reason": "t100_distance_mismatch", "ident": r.ident, "method": r.method,
                "n_segments": len(checks),
                "worst": {"other": bad[0][0], "reported_sm": bad[0][1],
                          "haversine_sm": round(bad[0][2], 1)},
            }
        else:
            accepted[code] = r
    return accepted, rejected


def read_db1b_codes(paths) -> dict[str, float]:
    """Return {airport code: passengers} over Origin and Dest of DB1B Market files.

    Accepts plain CSVs or BTS .zip archives (first .csv member).  Passengers
    are raw (unscaled) sample counts, counted once per endpoint, so the value
    is a ranking weight for unresolved codes, not an estimate of traffic.
    """
    totals: dict[str, float] = {}
    for p in paths:
        p = pathlib.Path(p)
        zf = None
        try:
            if p.suffix.lower() == ".zip":
                zf = zipfile.ZipFile(p)
                member = next(n for n in zf.namelist() if n.lower().endswith(".csv"))
                fh = zf.open(member)
            else:
                fh = open(p, "rb")
            for chunk in pd.read_csv(
                fh, usecols=["Origin", "Dest", "Passengers"], chunksize=500_000
            ):
                for col in ("Origin", "Dest"):
                    g = chunk.groupby(col)["Passengers"].sum()
                    for code, v in g.items():
                        totals[code] = totals.get(code, 0.0) + float(v)
            fh.close()
        finally:
            if zf is not None:
                zf.close()
    return totals


def _sha256_hex(path: pathlib.Path) -> str:
    """Compute the SHA-256 hex digest of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def build_airports(
    oa_csv: pathlib.Path,
    t100_csvs: list[pathlib.Path],
    out_dir: pathlib.Path,
    db1b_files: list[pathlib.Path] | None = None,
) -> tuple[int, list[str]]:
    """
    Build airports.csv and airports_meta.json.

    Parameters
    ----------
    oa_csv : Path
        OurAirports airports.csv (full schema with iata_code, type, etc.)
    t100_csvs : list[Path]
        T-100 monthly CSVs (ORIGIN, DEST, AIRCRAFT_CONFIG columns required).
        Codes on passenger-configured rows (AIRCRAFT_CONFIG==1) join the universe.
    out_dir : Path
        Directory to write airports.csv and airports_meta.json into.
    db1b_files : list[Path], optional
        DB1B Market CSV/zip files; every Origin/Dest code joins the universe.

    Returns
    -------
    (n_matched, unmatched_codes) : tuple[int, list[str]]
        Number of matched airports and sorted list of unmatched codes.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    db1b_files = list(db1b_files or [])

    # --- 1. OurAirports ---
    text = {c: str for c in ("ident", "type", "name", "iso_country", "iata_code",
                             "local_code", "keywords")}
    oa = pd.read_csv(oa_csv, low_memory=False, dtype=text, keep_default_na=False,
                     na_values={"latitude_deg": [""], "longitude_deg": [""]})

    # --- 2. Code universe: T-100 passenger airports + DB1B endpoints ---
    dfs = [pd.read_csv(p) for p in t100_csvs]
    t100 = pd.concat(dfs, ignore_index=True)
    pax = t100[t100["AIRCRAFT_CONFIG"] == 1]
    t100_codes: set[str] = set(pax["ORIGIN"].dropna().unique()) | set(
        pax["DEST"].dropna().unique()
    )
    db1b_pax = read_db1b_codes(db1b_files) if db1b_files else {}
    all_codes = t100_codes | set(db1b_pax)

    # --- 3. Resolve (exact IATA, then documented alias tiers) ---
    resolved, unresolved = resolve_airport_codes(oa, all_codes)
    seg = t100[t100["DISTANCE"] > 0].groupby(["ORIGIN", "DEST"])["DISTANCE"].first()
    segments = {(o, d): float(v) for (o, d), v in seg.items()}
    resolved, rejected = gate_aliases(resolved, segments)
    matched_codes = sorted(resolved)
    unmatched_codes = sorted(set(all_codes) - set(resolved))

    # --- 4/5. airports.csv, keyed by the BTS code, sorted for determinism ---
    out_csv = out_dir / "airports.csv"
    with open(out_csv, "w") as f:
        f.write("iata,lat,lon\n")
        for code in matched_codes:
            r = resolved[code]
            f.write(f"{code},{r.lat},{r.lon}\n")

    # --- 6. Sidecar JSON ---
    if oa_csv.resolve() == _DEFAULT_OA_CSV.resolve():
        sha256 = _OA_SHA256
    else:
        sha256 = _sha256_hex(oa_csv)

    aliases = {
        code: {
            "method": r.method,
            "ident": r.ident,
            "name": r.name,
            "oa_type": r.oa_type,
            "oa_iata_code": r.oa_iata_code,
            "lat": r.lat,
            "lon": r.lon,
        }
        for code, r in sorted(resolved.items())
        if r.method != "iata"
    }
    meta = {
        "source_url": _OA_SOURCE_URL,
        "download_date": _OA_DOWNLOAD_DATE,
        "source_sha256": sha256,
        "oa_csv_used": str(oa_csv),
        "t100_csvs_used": [str(p) for p in t100_csvs],
        "db1b_files_used": [str(p) for p in db1b_files],
        "n_t100_airports": len(t100_codes),
        "n_db1b_airports": len(db1b_pax),
        "n_codes": len(all_codes),
        "n_matched": len(matched_codes),
        "n_matched_exact_iata": len(matched_codes) - len(aliases),
        "n_matched_alias": len(aliases),
        "n_unmatched": len(unmatched_codes),
        "resolved_aliases": aliases,
        "rejected_aliases": dict(sorted(rejected.items())),
        "alias_gate": {"rel_tol": GATE_REL_TOL, "abs_tol_sm": GATE_ABS_TOL_SM},
        "ambiguous_codes": {c: v for c, v in sorted(unresolved.items()) if v},
        "unmatched_codes": unmatched_codes,
        "unmatched_db1b_passengers": {
            c: db1b_pax[c] for c in unmatched_codes if c in db1b_pax
        },
    }

    out_json = out_dir / "airports_meta.json"
    with open(out_json, "w") as f:
        json.dump(meta, f, indent=2)
        f.write("\n")

    return len(matched_codes), unmatched_codes


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Build project/data/airports.csv from OurAirports + T-100."
    )
    p.add_argument(
        "--oa-csv",
        type=pathlib.Path,
        default=_DEFAULT_OA_CSV,
        help="Path to OurAirports airports.csv",
    )
    p.add_argument(
        "--t100-csvs",
        nargs="+",
        type=pathlib.Path,
        default=_DEFAULT_T100_CSVS,
        help="Path(s) to T-100 monthly CSV file(s)",
    )
    p.add_argument(
        "--db1b-files",
        nargs="*",
        type=pathlib.Path,
        default=None,
        help="DB1B Market CSV/zip file(s) whose Origin/Dest codes must resolve "
             "(default: the four 2019 production zips when --oa-csv is the "
             "production file, else none)",
    )
    p.add_argument(
        "--out-dir",
        type=pathlib.Path,
        default=_DEFAULT_OUT_DIR,
        help="Output directory for airports.csv and airports_meta.json",
    )
    return p.parse_args()


def main() -> None:
    args = _parse_args()

    if not args.oa_csv.exists():
        print(
            f"ERROR: OurAirports CSV not found: {args.oa_csv}\n"
            "       Run with --oa-csv to specify a custom path, or ensure\n"
            "       data/bts-cache/ourairports_airports.csv is present.",
            file=sys.stderr,
        )
        sys.exit(1)

    missing_t100 = [p for p in args.t100_csvs if not p.exists()]
    if missing_t100:
        print(
            f"ERROR: T-100 CSV(s) not found: {missing_t100}\n"
            "       Run with --t100-csvs to specify custom paths.",
            file=sys.stderr,
        )
        sys.exit(1)

    db1b_files = args.db1b_files
    if db1b_files is None:
        db1b_files = (
            list(_DEFAULT_DB1B_FILES)
            if args.oa_csv.resolve() == _DEFAULT_OA_CSV.resolve()
            else []
        )
    missing_db1b = [p for p in db1b_files if not p.exists()]
    if missing_db1b:
        print(f"ERROR: DB1B file(s) not found: {missing_db1b}", file=sys.stderr)
        sys.exit(1)

    n_matched, unmatched = build_airports(
        args.oa_csv, args.t100_csvs, args.out_dir, db1b_files
    )

    print(
        f"airports.csv written to {args.out_dir / 'airports.csv'}\n"
        f"  Matched airports: {n_matched}\n"
        f"  Unmatched T-100 codes: {len(unmatched)}\n"
        f"  Unmatched: {unmatched}"
    )
    print(
        f"airports_meta.json written to {args.out_dir / 'airports_meta.json'}"
    )


if __name__ == "__main__":
    main()
