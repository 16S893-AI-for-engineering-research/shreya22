"""
DB1B Market demand adapter.

Reads BTS DB1B Market data (CSV or zip) and aggregates to directional OD
passenger demand for a specified set of airports.

Public API
----------
SAMPLE_SCALE : int
    The DB1B ticket sample factor (10 — BTS publishes a 10% sample, so
    raw Passengers must be multiplied by 10 to get estimated full demand).

read_market(path_or_zip, region, chunksize=100_000, scale=SAMPLE_SCALE)
    Stream DB1B Market rows, keep domestic rows with both endpoints in
    *region*, aggregate to directional OD, and return a list of ODDemand.
    ``region=ALL_REGION`` (None; CLI ``--region ALL``) keeps every domestic OD
    (national matrix).  Rows with Origin == Dest are never kept.

read_market_with_stats(...) -> (list[ODDemand], MarketStats)
    Same, plus a ledger classifying every raw row/passenger as kept,
    international, same-airport or outside-region (NW-36); the CLI writes it
    with ``--summary FILE`` so totals can be reconciled against an independent sum.

write_demand_csv(od, path)
    Write a list of ODDemand objects to a CSV with exactly the header
    ``origin,destination,passengers`` so that networks.load_demand can
    read it back.

CLI
---
Run from project/src::

    python -m db1b --market <zip> --region BOS,DEN,DTW,MSP,ORD,SFO --out demand.csv
    python -m db1b --market <zip> --region ALL --out demand_national.csv --summary s.json

Design notes
------------
* No third-party dependencies — only the Python standard library.
* Rows are streamed one at a time (csv.reader, column indices from the
  header), so the 1.6 GB unzipped file is never in memory; memory is
  O(#OD pairs) (~55 MB RSS for the national Q1-2019 file, 6.5 M rows, ~20 s).
  *chunksize* is kept for API compatibility and has no effect on results
  (the chunk-size invariance tests still hold trivially).
* Only Origin, OriginCountry, Dest, DestCountry, Passengers are read.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import pathlib
import sys
import zipfile
from collections import defaultdict
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Set, Tuple, Union

# Expose this in the public API so tests can import it directly.
from networks import ODDemand

# ---------------------------------------------------------------------------
# Named constant (documented: DB1B is a 10% ticket sample)
# ---------------------------------------------------------------------------

#: The DB1B Market survey is a **10% random ticket sample**.  Multiply raw
#: ``Passengers`` by this factor to estimate full-market demand.
SAMPLE_SCALE: int = 10

#: Sentinel for ``read_market(..., region=ALL_REGION)``: keep every domestic
#: OD pair (national matrix).  On the CLI this is ``--region ALL``.
ALL_REGION = None


@dataclass
class MarketStats:
    """Accounting of every raw DB1B row/passenger read (NW-36).

    Identity (checked by tests): for both rows and raw passengers,
    ``read == kept + international + same_airport + outside_region``.
    Passengers are RAW (unscaled 10% sample); multiply by ``scale`` for the
    estimated full-market figure.
    """

    rows_read: int = 0
    rows_kept: int = 0
    rows_international: int = 0
    rows_same_airport: int = 0
    rows_outside_region: int = 0
    raw_passengers_read: float = 0.0
    raw_passengers_kept: float = 0.0
    raw_passengers_international: float = 0.0
    raw_passengers_same_airport: float = 0.0
    raw_passengers_outside_region: float = 0.0

    def as_dict(self) -> dict:
        return dict(self.__dict__)


# Columns we actually need (all others are ignored)
_NEED_COLS = {"Origin", "OriginCountry", "Dest", "DestCountry", "Passengers"}


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------


def _open_csv_source(path_or_zip: Union[str, pathlib.Path]):
    """
    Return a context manager that yields a text-mode iterable over the CSV
    rows of *path_or_zip*.

    Supports:
    * A plain ``.csv`` file path.
    * A ``.zip`` archive containing exactly one ``.csv`` file (BTS convention).
    """
    p = pathlib.Path(path_or_zip)
    if p.suffix.lower() == ".zip":
        return _ZipCsvContext(p)
    return open(p, newline="", encoding="utf-8")


class _ZipCsvContext:
    """Context manager that opens the first .csv member of a zip archive."""

    def __init__(self, zip_path: pathlib.Path) -> None:
        self._zip_path = zip_path
        self._zf: zipfile.ZipFile | None = None
        self._member_fh = None
        self._text_fh = None

    def __enter__(self):
        self._zf = zipfile.ZipFile(self._zip_path, "r")
        csv_members = [n for n in self._zf.namelist() if n.lower().endswith(".csv")]
        if not csv_members:
            raise FileNotFoundError(f"No .csv member found in {self._zip_path}")
        self._member_fh = self._zf.open(csv_members[0])
        self._text_fh = io.TextIOWrapper(self._member_fh, encoding="utf-8")
        return self._text_fh

    def __exit__(self, *args):
        if self._text_fh is not None:
            self._text_fh.close()
        if self._zf is not None:
            self._zf.close()


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def read_market(
    path_or_zip: Union[str, pathlib.Path],
    region: Optional[Set[str]],
    chunksize: int = 100_000,
    scale: int = SAMPLE_SCALE,
) -> List[ODDemand]:
    """
    Stream DB1B Market rows and aggregate to directional OD passenger demand.

    Parameters
    ----------
    path_or_zip:
        Path to a plain CSV file *or* a ``.zip`` archive (BTS PREZIP format).
    region:
        Set of IATA airport codes that define the study region, or
        ``ALL_REGION`` (``None``) for the national domestic matrix.  Only rows
        where *both* Origin and Dest are in *region* (and both countries are
        'US') are kept.  Rows with Origin == Dest are never kept (they have
        no route); they are counted in :class:`MarketStats`.
    chunksize:
        Retained for API compatibility.  Rows are streamed one at a time with
        O(#OD pairs) memory, so results are trivially independent of it.
    scale:
        Passenger multiplier; defaults to ``SAMPLE_SCALE`` (10).  Override
        for testing linearity.

    Returns
    -------
    List[ODDemand]
        One entry per unique directional OD pair in *region*, with
        ``passengers = scale × sum(raw Passengers)``.
        Entries are sorted (origin, destination) for determinism.
    """
    od, _ = read_market_with_stats(path_or_zip, region, chunksize=chunksize, scale=scale)
    return od


def read_market_with_stats(
    path_or_zip: Union[str, pathlib.Path],
    region: Optional[Set[str]],
    chunksize: int = 100_000,
    scale: int = SAMPLE_SCALE,
) -> Tuple[List[ODDemand], MarketStats]:
    """Like :func:`read_market` but also return a :class:`MarketStats` ledger.

    Every raw row is classified into exactly one bucket (kept, international,
    same-airport, outside-region) so nothing is dropped silently.
    """
    od_raw: Dict[tuple, float] = defaultdict(float)
    stats = MarketStats()
    region_set = None if region is None else frozenset(region)

    with _open_csv_source(path_or_zip) as f:
        reader = csv.reader(f)
        header = next(reader)
        idx = {name: i for i, name in enumerate(header)}
        missing = _NEED_COLS - set(idx)
        if missing:
            raise ValueError(f"DB1B file is missing required columns: {sorted(missing)}")
        i_o, i_oc = idx["Origin"], idx["OriginCountry"]
        i_d, i_dc = idx["Dest"], idx["DestCountry"]
        i_p = idx["Passengers"]
        for row in reader:
            if not row:
                continue
            pax = float(row[i_p])
            stats.rows_read += 1
            stats.raw_passengers_read += pax
            if row[i_oc].strip() != "US" or row[i_dc].strip() != "US":
                stats.rows_international += 1
                stats.raw_passengers_international += pax
                continue
            o = row[i_o].strip()
            d = row[i_d].strip()
            if o == d:
                stats.rows_same_airport += 1
                stats.raw_passengers_same_airport += pax
                continue
            if region_set is not None and (o not in region_set or d not in region_set):
                stats.rows_outside_region += 1
                stats.raw_passengers_outside_region += pax
                continue
            stats.rows_kept += 1
            stats.raw_passengers_kept += pax
            od_raw[(o, d)] += pax

    result = [
        ODDemand(origin=o, destination=d, passengers=pax * scale)
        for (o, d), pax in sorted(od_raw.items())
    ]
    return result, stats


def write_demand_csv(
    od: Iterable[ODDemand],
    path: Union[str, pathlib.Path],
) -> None:
    """
    Write a list of ODDemand objects to a CSV file.

    The output has exactly the header ``origin,destination,passengers`` so
    that ``networks.load_demand`` can read it back without modification.
    Passengers are written as plain floats (no integer truncation).

    Parameters
    ----------
    od:
        Iterable of ODDemand objects.
    path:
        Destination file path; parent directory must exist.
    """
    p = pathlib.Path(path)
    with open(p, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["origin", "destination", "passengers"])
        for rec in od:
            writer.writerow([rec.origin, rec.destination, rec.passengers])


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m db1b",
        description=(
            "Aggregate DB1B Market demand to OD CSV for a study region. "
            "Run from project/src."
        ),
    )
    p.add_argument("--market", required=True, help="Path to DB1B Market .zip or .csv")
    p.add_argument(
        "--region",
        required=True,
        help="Comma-separated IATA codes, e.g. BOS,DEN,DTW,MSP,ORD,SFO, "
        "or ALL for the national domestic OD matrix",
    )
    p.add_argument(
        "--summary",
        default=None,
        help="Optional path for a JSON reconciliation summary (row/passenger ledger)",
    )
    p.add_argument("--out", required=True, help="Output demand CSV path")
    p.add_argument(
        "--chunksize",
        type=int,
        default=100_000,
        help="Rows per streaming chunk (default 100000)",
    )
    return p


def main(argv: list | None = None) -> None:
    parser = _build_parser()
    args = parser.parse_args(argv)
    codes = {code.strip().upper() for code in args.region.split(",") if code.strip()}
    if "ALL" in codes:
        if codes != {"ALL"}:
            parser.error("--region ALL cannot be combined with airport codes")
        region = ALL_REGION
        region_label = "ALL"
    else:
        region = codes
        region_label = ",".join(sorted(codes))
    print(f"Reading {args.market!r} for region {region_label} …", file=sys.stderr)
    od, stats = read_market_with_stats(args.market, region, chunksize=args.chunksize)
    total = sum(r.passengers for r in od)
    print(f"  → {len(od)} OD pairs, {total:,.0f} total passengers", file=sys.stderr)
    write_demand_csv(od, args.out)
    print(f"  → written to {args.out!r}", file=sys.stderr)
    if args.summary:
        summary = {
            "market": pathlib.Path(args.market).name,
            "region": region_label,
            "scale": SAMPLE_SCALE,
            "od_pairs": len(od),
            "estimated_passengers_kept": total,
            **stats.as_dict(),
        }
        with open(args.summary, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, indent=2)
            fh.write("\n")
        print(f"  → summary written to {args.summary!r}", file=sys.stderr)


if __name__ == "__main__":  # pragma: no cover
    main()
