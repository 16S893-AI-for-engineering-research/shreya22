#!/usr/bin/env python3
"""
build_eedb_extract.py — NW-40

Builds project/data/eedb_engine_ei.csv, a small extract of the ICAO Aircraft
Engine Emissions Databank (EEDB) for the engines behind fleet.BTS_TO_OPENAP.

SOURCE (open): ICAO Aircraft Engine Emissions Databank, v32B, published by
EASA: https://www.easa.europa.eu/en/domains/environment/icao-aircraft-engine-emissions-databank
  file  edb-emissions-databank_v32B__web_.xlsx  (download id 131424)
  sha256 b4f0f39d41f805c78ed0dcfa642ef0711cae99663b890d80e99f202e1ec44c2b

Usage (repo root):
  uv run --directory project -p 3.11 python scripts/build_eedb_extract.py \
      [--xlsx /path/to/edb.xlsx]       # default: download from EASA and verify sha256

Columns written (per engine; vectors are in mode order T/O, C/O, App, Idle):
  name, uid                       OpenAP default-engine name; EEDB gaseous-sheet UID
  ff_*                            fuel flow, kg/s per engine  (gaseous sheet)
  nox_*, hc_*, co_*               emission index, g/kg fuel    (gaseous sheet)
  sn_*                            smoke number (dimensionless) (gaseous sheet)
  nvpm_uid, nvpm_mg_kg_*          measured nvPM EImass_SL, mg/kg fuel, corrected for
                                  sampling-system losses (nvPM sheet); blank when the
                                  engine has no nvPM row in v32B (consumer then uses FOA3)

nvPM row selection is the explicit table NVPM_UID below (one non-superseded
row per engine); it is reviewed by hand, not fuzzy-matched.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import pathlib
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
PROJECT = HERE.parent
sys.path.insert(0, str(PROJECT / "src"))

EEDB_URL = "https://www.easa.europa.eu/en/downloads/131424/en"
EEDB_SHA256 = "b4f0f39d41f805c78ed0dcfa642ef0711cae99663b890d80e99f202e1ec44c2b"
EEDB_VERSION = "v32B"
OUT = PROJECT / "data" / "eedb_engine_ei.csv"

# Hand-reviewed nvPM row per OpenAP default engine (non-superseded rows only).
# Engines absent here have no nvPM row in v32B -> FOA3 from smoke number.
NVPM_UID = {
    "PW1127G-JM": "01P29PW233",
    "PW1133G-JM": "01P29PW240",
    "V2524-A5": "01P10IA020",
    "CFM56-5B4": "01P08CM105",
    "CFM56-5B1": "01P08CM102",
    "Trent 772": "01P14RR102",
    "Trent XWB-84": "01P18RR124",
    "LEAP-1B": "08P28CM143",
    "CFM56-7B26": "01P11CM116",
    "CFM56-7B27E": "01P11CM121",
    "CF6-80C2B1F": "07P27GE218",
    "GEnx-2B67": "07P27GE238",
    "CF34-8C5": "07P27GE221",
    "AE3007A1": "01P06AL028",
    "CF34-8E5": "07P27GE226",
    "CF34-8E6": "01P08GE200",
    # NW-51: engines of the NW-37 size-class fallback models (fleet.FALLBACK_OPENAP)
    "BR700-725A1-12": "01P11BR016",   # glf6 (the only non-superseded v32B nvPM row)
}

_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
MODES = ("to", "co", "app", "idl")

GAS_COLS = {  # EEDB 'Gaseous Emissions and Smoke' column letters, mode order T/O,C/O,App,Idle
    "hc": ("Q", "R", "S", "T"),
    "co": ("AD", "AE", "AF", "AG"),
    "nox": ("AQ", "AR", "AS", "AT"),
    "sn": ("BI", "BJ", "BK", "BL"),
    "ff": ("BZ", "CA", "CB", "CC"),
}
NVPM_EI_SL_COLS = ("AY", "AZ", "BA", "BB")  # nvPM EImass_SL T/O, C/O, App, Idle (mg/kg)


def _sheet_rows(z: zipfile.ZipFile, sheet: str, shared: list[str]):
    root = ET.fromstring(z.read(f"xl/worksheets/{sheet}.xml"))
    for r in root.iter(f"{{{_NS['m']}}}row"):
        d = {}
        for c in r.findall("m:c", _NS):
            v = c.find("m:v", _NS)
            if v is None:
                continue
            col = re.match("[A-Z]+", c.get("r")).group()
            d[col] = shared[int(v.text)] if c.get("t") == "s" else v.text
        yield d


def read_workbook(xlsx: pathlib.Path):
    z = zipfile.ZipFile(xlsx)
    sst = ET.fromstring(z.read("xl/sharedStrings.xml"))
    shared = ["".join(t.text or "" for t in si.iter(f"{{{_NS['m']}}}t"))
                for si in sst.findall("m:si", _NS)]
    gas = {d["A"]: d for d in list(_sheet_rows(z, "sheet3", shared))[1:] if "A" in d}
    nvpm = {d["A"]: d for d in list(_sheet_rows(z, "sheet4", shared))[1:] if "A" in d}
    return gas, nvpm


def fleet_engines() -> dict[str, str]:
    """{engine name: example aircraft} for every OpenAP default engine behind BTS_TO_OPENAP."""
    from openap import prop
    from fleet import BTS_TO_OPENAP, FALLBACK_OPENAP
    out: dict[str, str] = {}
    # NW-51: also the engines of the NW-37 fallback models (c550, glf6, ...), else
    # per-species emissions fail under the default unmapped_treatment=size_class.
    models = {v for v in BTS_TO_OPENAP.values() if v} | set(FALLBACK_OPENAP.values())
    for ac in sorted(models):
        out.setdefault(prop.aircraft(ac, use_synonym=True)["engine"]["default"], ac)
    return out


def build(xlsx: pathlib.Path, out: pathlib.Path = OUT) -> int:
    from openap import prop
    gas, nvpm = read_workbook(xlsx)
    header = ["name", "uid", "eedb_version"]
    for k in ("ff", "nox", "hc", "co", "sn"):
        header += [f"{k}_{m}" for m in MODES]
    header += ["nvpm_uid"] + [f"nvpm_mg_kg_{m}" for m in MODES] + ["notes"]
    rows = []
    for name in sorted(fleet_engines()):
        uid = prop.engine(name)["uid"]
        g = gas[uid]
        row = {"name": name, "uid": uid, "eedb_version": EEDB_VERSION, "notes": ""}
        for k, cols in GAS_COLS.items():
            for m, c in zip(MODES, cols):
                if k == "sn" and c not in g:
                    # Old certifications (e.g. JT15D-4) report ONE smoke number (the
                    # maximum, in the T/O column).  Use it for every mode: an upper
                    # bound for the FOA3 nvPM fallback.  Flagged in `notes`.
                    g[c] = g[cols[0]]
                    row["notes"] = "smoke number reported once (max); reused for all modes"
                row[f"{k}_{m}"] = repr(float(g[c]))
        nv_uid = NVPM_UID.get(name, "")
        row["nvpm_uid"] = nv_uid
        for m, c in zip(MODES, NVPM_EI_SL_COLS):
            row[f"nvpm_mg_kg_{m}"] = repr(float(nvpm[nv_uid][c])) if nv_uid else ""
        if nv_uid and nvpm[nv_uid].get("J") == "Yes":
            raise SystemExit(f"nvPM row {nv_uid} for {name} is superseded in EEDB {EEDB_VERSION}")
        rows.append(row)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=header, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {out} ({len(rows)} engines, {sum(1 for r in rows if r['nvpm_uid'])} with measured nvPM)")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--xlsx", type=pathlib.Path, help="local EEDB xlsx (default: download)")
    a = ap.parse_args(argv)
    xlsx = a.xlsx
    if xlsx is None:
        xlsx = pathlib.Path("/tmp/edb-emissions-databank_v32B.xlsx")
        urllib.request.urlretrieve(EEDB_URL, xlsx)
    sha = hashlib.sha256(xlsx.read_bytes()).hexdigest()
    if sha != EEDB_SHA256:
        raise SystemExit(f"EEDB sha256 mismatch: {sha} != {EEDB_SHA256}")
    return build(xlsx)


if __name__ == "__main__":
    raise SystemExit(main())
