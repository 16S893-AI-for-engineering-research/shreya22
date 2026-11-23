"""
eedb.py — open emission-index sources for aircraft engines (NW-40).

Everything here is derived from OPEN data only (ADR 0004 / CONTEXT.md
"Published results"):

* ICAO Aircraft Engine Emissions Databank (EEDB) v32B, published by EASA
  (https://www.easa.europa.eu/en/domains/environment/icao-aircraft-engine-emissions-databank).
  ``data/eedb_engine_ei.csv`` is a small extract built by
  ``scripts/build_eedb_extract.py`` (xlsx sha256 recorded there).
* nvPM mass emission index: the EEDB *measured* ``nvPM EImass_SL`` (corrected
  for sampling-system losses, ICAO Annex 16 Vol II App. 8) where the databank
  has a non-superseded row for the engine; otherwise the First Order
  Approximation FOA3 from the certified smoke number (Wayson, Fleming &
  Iovinelli 2009, J. Air & Waste Manage. Assoc. 59:91-100,
  doi:10.3155/1047-3289.59.1.91).  The provenance of every engine's nvPM is
  stored in ``EngineRecord.nvpm_source``; it is never silent.
* Sulfur species: no databank holds them.  They follow from a stated
  fuel-sulfur assumption.  ``DEFAULT_FUEL_SULFUR_PPM`` = 600 ppm by mass
  reproduces OpenAP's ``Emission.sox`` EI of 1.2 g SO2/kg fuel, which OpenAP
  attributes to Barrett et al. 2010 (doi:10.1021/es101325r); a test pins that
  equality.  ``DEFAULT_S6_FRACTION`` = 2 % of fuel S emitted as sulfate (S(VI))
  is a literature-typical value that I did NOT verify against the paper in this
  session.  BOTH ARE ASSUMPTIONS, flagged for NW-46 (sensitivity tests).

Units (pinned in tests/test_eedb.py)
------------------------------------
* EEDB gaseous EIs, SO2/SO4 EIs, and every ``*_g_per_kg`` value: g per kg fuel.
* EEDB nvPM EImass: **mg per kg fuel** (field ``nvpm_ei_mg_per_kg``);
  ``nvpm_ei_g_per_kg`` converts (/1000).
* Fuel flow: kg/s per engine.  Smoke number: dimensionless.
* All per-mode vectors are in ICAO LTO mode order ``MODES`` =
  (T/O 100 %, C/O 85 %, App 30 %, Idle 7 %).

Known approximations (see also docs/emissions-species.md)
---------------------------------------------------------
* nvPM EI is looked up at the sea-level-equivalent fuel flow (Boeing Fuel
  Flow Method 2 flow correction, as OpenAP does for HC/CO) with NO further
  altitude correction.  Cruise nvPM is therefore extrapolated from LTO
  certification data.
* FOA3 is accurate only to roughly a factor of 3.  Against the 234 non-
  superseded EEDB v32B rows that have both smoke number and measured nvPM,
  the median FOA3/measured ratio is 1.9 / 1.4 / 0.76 / 0.34 at T/O, C/O, App,
  Idle with a 10th-90th percentile spread of ~0.1-6 (one-off check, session
  of NW-40).  It is used only for engines that lack a measured row.
* The FOA3 constants and the ICAO AFR values were NOT re-read from the
  primary source (paywalled/unreachable offline).  The 0.6484 exp(0.0766 SN) /
  (1 + exp(-1.098 (SN - 3.064))) form and 0.776 AFR + 0.877 are the commonly
  published FOA3 values.  A different smoke-number fit (0.054 x AFR x SN^1.234
  + 0.877, quoted in a secondary paper, Cui et al. 2022, doi:10.1038/s41597-022-01494-0)
  was seen but not reconciled with these constants and is NOT used.  A reviewer must
  confirm these constants against Wayson et al. 2009 / ICAO Doc 9889 before
  the publication run.
"""
from __future__ import annotations

import csv
import functools
import math
import pathlib
from dataclasses import dataclass
from typing import Dict, Optional, Tuple, Union

import numpy as np

_DATA_PATH = pathlib.Path(__file__).resolve().parent.parent / "data" / "eedb_engine_ei.csv"

#: ICAO LTO certification modes, in the order every per-mode vector uses.
MODES: Tuple[str, ...] = ("T/O", "C/O", "App", "Idle")

#: Engine air/fuel mass ratio per mode used by FOA3 (ICAO Doc 9889 / Wayson 2009).
ICAO_AFR: Dict[str, float] = {"T/O": 106.0, "C/O": 83.0, "App": 51.0, "Idle": 45.0}

#: Fuel sulfur content assumption, ppm by mass (= 0.6 g S per kg fuel). ASSUMPTION.
DEFAULT_FUEL_SULFUR_PPM = 600.0
#: Fraction of fuel sulfur emitted as S(VI) (sulfate, SO4) rather than SO2. ASSUMPTION.
DEFAULT_S6_FRACTION = 0.02

# g SO2 per g S and g SO4 per g S.  The exact molar-mass ratios are 64.06/32.06
# and 96.06/32.06; the integer ratios 2 and 3 are used so sulfur-atom
# conservation is exact.  The 0.1-0.3 % difference is far below the
# uncertainty of the sulfur assumption.
_SO2_PER_S = 2.0
_SO4_PER_S = 3.0

Array = Union[float, np.ndarray]
Vec4 = Tuple[float, float, float, float]


@dataclass(frozen=True)
class EngineRecord:
    """Per-engine certification data, vectors in ``MODES`` order."""

    name: str
    uid: str
    ff_kg_s: Vec4                       # fuel flow per engine, kg/s
    sn: Vec4                            # smoke number
    nvpm_ei_mg_per_kg: Vec4             # nvPM EImass, mg/kg fuel
    nvpm_source: str                    # "EEDB-measured" | "FOA3-from-SN"
    nox_ei_g_per_kg: Vec4 = (0.0, 0.0, 0.0, 0.0)
    hc_ei_g_per_kg: Vec4 = (0.0, 0.0, 0.0, 0.0)
    co_ei_g_per_kg: Vec4 = (0.0, 0.0, 0.0, 0.0)
    nvpm_uid: str = ""


def _check_finite_nonneg(x: float, what: str) -> float:
    x = float(x)
    if not math.isfinite(x) or x < 0.0:
        raise ValueError(f"{what} must be finite and >= 0; got {x!r}")
    return x


def foa3_nvpm_mg_per_kg(sn: float, afr: float) -> float:
    """FOA3 nvPM (black-carbon) mass emission index, mg per kg fuel.

    C_BC [mg/m3] = 0.6484 exp(0.0766 SN) / (1 + exp(-1.098 (SN - 3.064)))
    Q    [m3/kg] = 0.776 AFR + 0.877   (exhaust volume per kg fuel)
    EI   [mg/kg] = C_BC * Q
    """
    sn = _check_finite_nonneg(sn, "smoke number")
    afr = float(afr)
    if not math.isfinite(afr) or afr <= 0.0:
        raise ValueError(f"AFR must be finite and > 0; got {afr!r}")
    c_bc = 0.6484 * math.exp(0.0766 * sn) / (1.0 + math.exp(-1.098 * (sn - 3.064)))
    return c_bc * (0.776 * afr + 0.877)


def sulfur_eis_g_per_kg(
    fuel_sulfur_ppm: float = DEFAULT_FUEL_SULFUR_PPM,
    s6_fraction: float = DEFAULT_S6_FRACTION,
) -> Dict[str, float]:
    """SO2 and SO4 emission indices (g per kg fuel) from a fuel-sulfur assumption.

    All fuel sulfur is emitted; fraction ``s6_fraction`` as sulfate (SO4),
    the rest as SO2.  Sulfur is conserved: SO2/2 + SO4/3 = FSC [g S per kg fuel].
    """
    fsc_ppm = _check_finite_nonneg(fuel_sulfur_ppm, "fuel_sulfur_ppm")
    eps = float(s6_fraction)
    if not math.isfinite(eps) or not (0.0 <= eps <= 1.0):
        raise ValueError(f"s6_fraction must be in [0, 1]; got {s6_fraction!r}")
    s_g_per_kg = fsc_ppm * 1e-3  # 1 ppm by mass = 1 mg/kg = 1e-3 g/kg
    return {
        "SO2": s_g_per_kg * (1.0 - eps) * _SO2_PER_S,
        "SO4": s_g_per_kg * eps * _SO4_PER_S,
    }


def nvpm_ei_g_per_kg(rec: EngineRecord, ff_sl_kg_s: Array) -> Array:
    """nvPM mass EI (g/kg fuel) at sea-level-equivalent per-engine fuel flow.

    Piecewise-linear in fuel flow through the four certified (flow, EI)
    points; clamped (not extrapolated) outside the certified flow range.
    """
    ff = np.asarray(rec.ff_kg_s, dtype=float)
    ei = np.asarray(rec.nvpm_ei_mg_per_kg, dtype=float) * 1e-3  # mg/kg -> g/kg
    order = np.argsort(ff)  # ascending flow: Idle, App, C/O, T/O
    return np.interp(ff_sl_kg_s, ff[order], ei[order])


def _vec(row: dict, key: str) -> Vec4:
    return tuple(float(row[f"{key}_{m}"]) for m in ("to", "co", "app", "idl"))  # type: ignore[return-value]


@functools.lru_cache(maxsize=4)
def _load(path: str) -> Dict[str, EngineRecord]:
    out: Dict[str, EngineRecord] = {}
    with open(path, newline="") as fh:
        for row in csv.DictReader(fh):
            ff = _vec(row, "ff")
            if not all(ff[i] > ff[i + 1] for i in range(3)):
                raise ValueError(f"{row['name']}: fuel flows not strictly decreasing T/O->Idle: {ff}")
            sn = _vec(row, "sn")
            if row["nvpm_uid"]:
                nv = _vec(row, "nvpm_mg_kg")
                src = "EEDB-measured"
            else:
                nv = tuple(foa3_nvpm_mg_per_kg(s, ICAO_AFR[m]) for s, m in zip(sn, MODES))  # type: ignore[assignment]
                src = "FOA3-from-SN"
            out[row["name"]] = EngineRecord(
                name=row["name"], uid=row["uid"], ff_kg_s=ff, sn=sn,
                nvpm_ei_mg_per_kg=nv, nvpm_source=src,
                nox_ei_g_per_kg=_vec(row, "nox"), hc_ei_g_per_kg=_vec(row, "hc"),
                co_ei_g_per_kg=_vec(row, "co"), nvpm_uid=row["nvpm_uid"],
            )
    return out


def load_engine_table(path: Optional[Union[str, pathlib.Path]] = None) -> Dict[str, EngineRecord]:
    """Return {OpenAP default-engine name: EngineRecord} from the EEDB extract."""
    return _load(str(path or _DATA_PATH))
