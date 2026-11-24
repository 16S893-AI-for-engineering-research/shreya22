#!/usr/bin/env python3
"""
assemble_national_q1.py (NW-38) - turn a pipeline run directory plus its exposure-proxy
directory into the committed layout under data/national-2019q1/<gauge-dir>/.

* segments.csv is gzipped deterministically (gzip header mtime 0, level 9); the sha256 of the
  uncompressed bytes is checked against the run's own manifest.json before and after, so the
  committed .gz decompresses to exactly the file the pipeline hashed.
* segment_species.csv (long format, ~39 MB) is NOT copied.  It carries the same numbers as the
  per-species columns of segments.csv.  The script verifies this cell by cell (exact equality of
  the parsed floats) and refuses to proceed otherwise; its manifest sha256 is kept.
* writes SHA256SUMS.json: sha256 of every committed file, plus the run manifest hashes.

Usage (from project/):  python scripts/assemble_national_q1.py --run RUN --proxy PROXY --out OUT
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import pathlib
import shutil
import sys

PHASE_SUFFIX = {"LTO": "_lto_kg", "CCD": "_ccd_kg", "GND": "_gnd_kg"}


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def gzip_deterministic(src: pathlib.Path, dst: pathlib.Path) -> None:
    with open(src, "rb") as f, open(dst, "wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=9, mtime=0) as gz:
            shutil.copyfileobj(f, gz, 1 << 20)


def species_matches_segments(segments_csv: pathlib.Path, species_csv: pathlib.Path) -> int:
    """Return the number of long-format rows checked; raise ValueError on the first mismatch."""
    seg = {}
    with open(segments_csv, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            seg[(r["structure"], r["origin"], r["dest"])] = r
    n = 0
    with open(species_csv, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            s = seg.get((r["structure"], r["origin"], r["dest"]))
            if s is None:
                raise ValueError(f"segment_species row for a leg not in segments.csv: {r}")
            col = ("fuel" if r["species"] == "fuel" else r["species"]) + PHASE_SUFFIX[r["phase"]]
            if col not in s:
                raise ValueError(f"segments.csv has no column {col!r}")
            if float(r["kg"]) != float(s[col]):
                raise ValueError(f"{col} for {r['origin']}-{r['dest']} {r['structure']}: "
                                 f"{r['kg']} != {s[col]}")
            n += 1
    return n


def assemble(run: pathlib.Path, proxy: pathlib.Path, out: pathlib.Path) -> dict:
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    for name, rec in manifest["outputs"].items():
        got = sha256_file(run / name)
        if got != rec["sha256"]:
            raise ValueError(f"{name}: sha256 {got} != manifest {rec['sha256']}")
    checked = species_matches_segments(run / "segments.csv", run / "segment_species.csv")

    out.mkdir(parents=True, exist_ok=True)
    for name in ("manifest.json", "MODEL.txt", "pipeline_totals.json", "pipeline_totals.csv",
                 "coverage.json", "airport_ground.csv", "fleet_mapping.csv"):
        shutil.copyfile(run / name, out / name)
    gzip_deterministic(run / "segments.csv", out / "segments.csv.gz")
    with gzip.open(out / "segments.csv.gz", "rb") as f:
        back = sha256_bytes(f.read())
    if back != manifest["outputs"]["segments.csv"]["sha256"]:
        raise ValueError("segments.csv.gz does not decompress to the manifest's segments.csv")

    pdir = out / "exposure-proxy"
    pdir.mkdir(exist_ok=True)
    for p in sorted(proxy.iterdir()):
        if p.is_file():
            shutil.copyfile(p, pdir / p.name)

    sums = {
        "committed_files": {
            str(p.relative_to(out)): sha256_file(p)
            for p in sorted(out.rglob("*")) if p.is_file() and p.name != "SHA256SUMS.json"
        },
        "segments.csv_uncompressed_sha256": back,
        "not_committed": {
            "segment_species.csv": {
                "sha256_in_run_manifest": manifest["outputs"]["segment_species.csv"]["sha256"],
                "reason": "same values as the per-species columns of segments.csv "
                          f"(verified exactly on {checked} long-format rows)",
            }
        },
        "inputs_from_run_manifest": manifest["inputs"],
    }
    (out / "SHA256SUMS.json").write_text(json.dumps(sums, indent=2), encoding="utf-8")
    return sums


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--run", required=True, type=pathlib.Path)
    ap.add_argument("--proxy", required=True, type=pathlib.Path)
    ap.add_argument("--out", required=True, type=pathlib.Path)
    a = ap.parse_args(argv)
    try:
        sums = assemble(a.run, a.proxy, a.out)
    except (ValueError, OSError, KeyError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(f"{len(sums['committed_files'])} files written to {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
