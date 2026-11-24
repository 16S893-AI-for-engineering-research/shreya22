#!/usr/bin/env python3
"""
build_apu_table.py (NW-55) - APU fuel and emission rates by aircraft group and operating
mode, transcribed from ICAO Doc 9889 "Airport Air Quality Manual", Second Edition 2020,
Appendix 1 to Chapter 3, Tables 3-A1-6 (fuel), 3-A1-7 (NOx), 3-A1-8 (HC), 3-A1-9 (CO),
3-A1-10 (tPMmass), all in kg/h per aircraft, for the three suggested APU modes
(start-up no load / normal running maximum ECS / high load main-engine start).

The values are transcribed by hand (the tables are PDF text).  ``--pdf FILE`` re-checks EVERY
number of every row against the text extracted from the PDF (needs ``pypdf``, which is NOT a
project dependency: ``uv run --with pypdf python scripts/build_apu_table.py --pdf ...``) and
fails loudly on any mismatch.  Doc 9889 (2nd ed.) copy used:
  https://web.archive.org/web/2020/https://www.icao.int/publications/Documents/9889_cons_en.pdf
  (Wayback capture of the ICAO URL), sha256 8e5e3d1701ded7bf936938d12d090f06f102b8ba3a45eb6d9cdf49c07360502c.

Writes data/apu_doc9889.csv: group,mode,fuel_kg_h,nox_kg_h,hc_kg_h,co_kg_h,tpm_kg_h.
"""
from __future__ import annotations

import argparse
import csv
import pathlib
import re

DATA = pathlib.Path(__file__).resolve().parent.parent / "data"

GROUPS = (
    "regional_lt100",          # Business jets/regional jets (seats < 100)
    "narrow_100_200_newer",    # Smaller (100 <= seats < 200), newer types
    "narrow_100_200_older",    # Smaller (100 <= seats < 200), older types
    "mid_200_300",             # Mid-range (200 <= seats < 300), all types
    "large_ge300_older",       # Larger (300 <= seats), older types
    "large_ge300_newer",       # Larger (300 <= seats), newer types
)
MODES = ("startup", "normal", "high")      # no load / maximum ECS / main engine start

# table -> group -> (startup, normal, high), kg/h
TABLES = {
    "fuel": {   # Table 3-A1-6
        "regional_lt100": (68, 101, 110), "narrow_100_200_newer": (77, 110, 130),
        "narrow_100_200_older": (69, 122, 130), "mid_200_300": (108, 164, 191),
        "large_ge300_older": (106, 202, 214), "large_ge300_newer": (146, 238, 262)},
    "nox": {    # Table 3-A1-7
        "regional_lt100": (0.274, 0.700, 0.714), "narrow_100_200_newer": (0.384, 0.702, 1.128),
        "narrow_100_200_older": (0.329, 0.733, 0.826), "mid_200_300": (0.876, 1.556, 1.889),
        "large_ge300_older": (0.757, 1.847, 2.103), "large_ge300_newer": (1.062, 2.955, 3.347)},
    "hc": {     # Table 3-A1-8
        "regional_lt100": (1.026, 0.027, 0.049), "narrow_100_200_newer": (0.763, 0.043, 0.035),
        "narrow_100_200_older": (0.125, 0.040, 0.035), "mid_200_300": (0.108, 0.018, 0.020),
        "large_ge300_older": (0.113, 0.048, 0.042), "large_ge300_newer": (0.093, 0.031, 0.030)},
    "co": {     # Table 3-A1-9
        "regional_lt100": (3.345, 0.615, 0.655), "narrow_100_200_newer": (2.948, 0.386, 0.543),
        "narrow_100_200_older": (1.477, 0.927, 0.736), "mid_200_300": (1.446, 0.230, 0.170),
        "large_ge300_older": (1.476, 0.331, 0.257), "large_ge300_newer": (1.349, 0.152, 0.173)},
    "tpm": {    # Table 3-A1-10
        "regional_lt100": (0.063, 0.035, 0.036), "narrow_100_200_newer": (0.057, 0.022, 0.021),
        "narrow_100_200_older": (0.048, 0.056, 0.047), "mid_200_300": (0.031, 0.038, 0.041),
        "large_ge300_older": (0.070, 0.117, 0.127), "large_ge300_newer": (0.022, 0.025, 0.023)},
}
_PDF_LABEL = {
    "regional_lt100": r"Business jets/\s*[Rr]egional jets \(seats < 100\)",
    "narrow_100_200_newer": r"Smaller \(100 ≤ seats < 200\), newer types",
    "narrow_100_200_older": r"Smaller \(100 ≤ seats < 200\), older types",
    "mid_200_300": r"Mid-range \(200 ≤ seats < 300\), all types",
    "large_ge300_older": r"Larger \(300 ≤ seats\), older types",
    "large_ge300_newer": r"Larger \(300 ≤ seats\), newer types",
}
_PDF_TABLE_TITLE = {"fuel": "Table 3-A1-6", "nox": "Table 3-A1-7", "hc": "Table 3-A1-8",
                    "co": "Table 3-A1-9", "tpm": "Table 3-A1-10"}


def _fmt(x) -> str:
    return f"{x:g}" if isinstance(x, float) else str(x)


def verify_against_pdf(pdf: pathlib.Path) -> int:
    import pypdf
    text = "\n".join((p.extract_text() or "") for p in pypdf.PdfReader(str(pdf)).pages)
    bad = 0
    n = 0
    for tab, rows in TABLES.items():
        start = text.index(_PDF_TABLE_TITLE[tab] + ".")
        chunk = text[start:start + 2500]
        for g, vals in rows.items():
            m = re.search(_PDF_LABEL[g] + r"\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)", chunk)
            n += 1
            if not m or [float(v) for v in m.groups()] != [float(v) for v in vals]:
                bad += 1
                print(f"MISMATCH {tab}/{g}: pdf={m.groups() if m else None} script={vals}")
    print(f"verified {n - bad}/{n} table rows against {pdf.name}")
    return bad


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", type=pathlib.Path, help="Doc 9889 PDF to verify every number against")
    a = ap.parse_args(argv)
    if a.pdf and verify_against_pdf(a.pdf):
        return 1
    with open(DATA / "apu_doc9889.csv", "w", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["group", "mode", "fuel_kg_h", "nox_kg_h", "hc_kg_h", "co_kg_h", "tpm_kg_h"])
        for g in GROUPS:
            for i, mode in enumerate(MODES):
                w.writerow([g, mode] + [_fmt(TABLES[t][g][i]) for t in ("fuel", "nox", "hc", "co", "tpm")])
    print("wrote apu_doc9889.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
