"""
national_hubs.py - the national 2019 US carrier hub list (NW-54, ADR 0010).

The list lives in data/national-hubs-2019/hubs_2019.csv (one row per hub, with
the carriers that name it a hub and the source ids documented in sources.csv).
File order is hub-list order and so breaks nearest-hub and detour ties.

``expand_hubs_arg('national2019')`` is what ``--hubs national2019`` uses;
any other string is a comma-separated list of codes.
"""
from __future__ import annotations

import csv
import pathlib
from typing import List, Optional, Union

NATIONAL_HUBS_ALIAS = "national2019"
DEFAULT_HUBS_CSV = (
    pathlib.Path(__file__).resolve().parent.parent.parent
    / "data" / "national-hubs-2019" / "hubs_2019.csv"
)


def load_national_hubs(path: Optional[Union[str, pathlib.Path]] = None) -> List[str]:
    """Return hub IATA codes in file order.  Blank or duplicate codes raise ValueError."""
    p = pathlib.Path(path) if path is not None else DEFAULT_HUBS_CSV
    codes: List[str] = []
    with open(p, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            code = (row.get("iata") or "").strip().upper()
            if not code:
                raise ValueError(f"blank hub code in {p}: {row}")
            if code in codes:
                raise ValueError(f"duplicate hub code {code!r} in {p}")
            codes.append(code)
    if not codes:
        raise ValueError(f"no hubs in {p}")
    return codes


def expand_hubs_arg(arg: str) -> List[str]:
    """``'national2019'`` -> the national list; else split a comma-separated list."""
    if arg.strip().lower() == NATIONAL_HUBS_ALIAS:
        return load_national_hubs()
    return [h.strip().upper() for h in arg.split(",") if h.strip()]
