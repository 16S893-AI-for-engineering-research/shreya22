"""
payload_range.py - payload-range feasibility from OpenAP data (NW-33, ADR 0009).

ADR 0009 says an aircraft is range-feasible for a route only if it can fly that
stage length at the payload the route actually carries plus reserves; nameplate
``cruise.range`` is not the test.  OpenAP provides MTOW, OEW, MFC, MLW and a
per-flight fuel model but no payload-range diagram, so this module builds one
from the SAME per-flight fuel model the pipeline uses.

Method
------
``data/payload-range/openap_fuel_grid.json`` (built by
``scripts/build_payload_range_table.py``) tabulates openap_perf.flight_fuel_nox
fuel burn F(R, m/MTOW) on a grid of stage length R (nm) and aircraft mass
fraction, for every OpenAP model the pipeline can use.  The table IS the
calibration: there is no Breguet constant to fit, and trip fuel at grid points
equals the pipeline's own fuel exactly.  Between grid points F is interpolated
bilinearly (error measured off-grid and stored in the table; see its README).

A type can fly stage R at payload P when, with reserve fuel V and trip fuel T,
    OEW + P + V + T <= MTOW       take-off weight
    T + V           <= MFC        fuel capacity
    OEW + P + V     <= MLW        landing weight (needs no range)
OpenAP integrates the whole flight at one constant mass, so T is evaluated at
the mean mass  OEW + P + V + T/2  (fixed point, converges in a few steps).

Reserves (``RangeParams``)
--------------------------
V = (1 + contingency_frac) x [ fuel to fly ``reserve_alternate_nm`` +
    ``reserve_hold_min`` minutes at cruise speed and marginal cruise burn ],
both evaluated at the landing mass OEW + P + V.  Defaults: 200 nm alternate and
45 min hold, no contingency.  The 45 min is 14 CFR 121.639 (domestic: fly to the
destination, then to the alternate, then 45 min at normal cruising fuel
consumption).  The 200 nm alternate distance is an ASSUMPTION (a typical
alternate); 5 % contingency (international practice) is available but off.

Payload is passenger-only: seats x load factor x ``passenger_kg``.  92.5 kg =
(174 lb winter passenger weight incl. carry-on + 30 lb checked bag) = 204 lb,
from the worked survey example in FAA Advisory Circular 120-27F (2019),
Appendix E; Q1 is in the Nov-Apr winter-weight season (AC 120-27F 3.2.1.3).
No belly cargo is carried, which favours range slightly (conservative for
feasibility only in the sense of being optimistic about range).

Public API
----------
RangeParams(...)                     frozen dataclass of the assumptions above
payload_kg(seats, load_factor, p)    passenger payload of one departure (kg)
RangeModel(table, params)            .from_file(path), .models()
    .trip_fuel_kg(model, R_nm, mass_fraction)
    .max_range_nm(model, payload_kg)
    .feasible(model, payload_kg, R_nm)
"""
from __future__ import annotations

import bisect
import functools
import json
import math
import pathlib
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional

# Speed of sound at 11 km (ISA), knots: 295.07 m/s / 0.514444.
SPEED_OF_SOUND_KT = 573.57

KG_PER_LB = 0.45359237
DEFAULT_TABLE = (
    pathlib.Path(__file__).resolve().parent.parent.parent
    / "data" / "payload-range" / "openap_fuel_grid.json"
)


@dataclass(frozen=True)
class RangeParams:
    """Assumptions of the payload-range test; every field is a sensitivity knob."""

    passenger_kg: float = (174.0 + 30.0) * KG_PER_LB     # 92.5 kg, AC 120-27F Appendix E
    reserve_alternate_nm: float = 200.0
    reserve_hold_min: float = 45.0                        # 14 CFR 121.639
    contingency_frac: float = 0.0

    def __post_init__(self) -> None:
        for name in ("passenger_kg", "reserve_alternate_nm", "reserve_hold_min", "contingency_frac"):
            v = getattr(self, name)
            if not (isinstance(v, (int, float)) and math.isfinite(v) and v >= 0.0):
                raise ValueError(f"RangeParams.{name} must be finite and >= 0, got {v!r}")
        if self.passenger_kg <= 0.0:
            raise ValueError("RangeParams.passenger_kg must be > 0")


def payload_kg(seats: float, load_factor: float, params: RangeParams) -> float:
    """Passenger payload of one departure: seats x load factor x kg per passenger."""
    if not (math.isfinite(seats) and seats >= 0.0):
        raise ValueError(f"seats must be finite and >= 0, got {seats!r}")
    if not (math.isfinite(load_factor) and load_factor >= 0.0):
        raise ValueError(f"load_factor must be finite and >= 0, got {load_factor!r}")
    return seats * load_factor * params.passenger_kg


def _interp_index(grid: List[float], x: float):
    """Return (i, t) with grid[i] <= x <= grid[i+1], t in [0, 1]; x is pre-clamped."""
    i = bisect.bisect_right(grid, x) - 1
    i = max(0, min(i, len(grid) - 2))
    span = grid[i + 1] - grid[i]
    return i, ((x - grid[i]) / span if span > 0 else 0.0)


class RangeModel:
    """Payload-range model built from an OpenAP fuel table (see module docstring)."""

    def __init__(self, table: Dict, params: Optional[RangeParams] = None) -> None:
        self.params = params or RangeParams()
        self._R: List[float] = [float(x) for x in table["R_nm"]]
        self._MF: List[float] = [float(x) for x in table["mass_fraction"]]
        if self._R != sorted(self._R) or self._MF != sorted(self._MF):
            raise ValueError("table axes must be increasing")
        self._m: Dict[str, Dict] = table["models"]
        self._reserve_cache: Dict = {}

    @classmethod
    def from_file(cls, path=None, params: Optional[RangeParams] = None) -> "RangeModel":
        p = pathlib.Path(path) if path is not None else DEFAULT_TABLE
        return cls(json.loads(p.read_text()), params)

    def with_params(self, params: RangeParams) -> "RangeModel":
        return RangeModel({"R_nm": self._R, "mass_fraction": self._MF, "models": self._m}, params)

    def models(self) -> List[str]:
        return sorted(self._m)

    def knows(self, model: str) -> bool:
        return model in self._m

    @property
    def max_table_range_nm(self) -> float:
        return self._R[-1]

    def _spec(self, model: str) -> Dict:
        try:
            return self._m[model]
        except KeyError:
            raise KeyError(f"unknown aircraft model {model!r}; known: {self.models()}") from None

    # -- fuel ---------------------------------------------------------------

    def trip_fuel_kg(self, model: str, R_nm: float, mass_fraction: float) -> float:
        """OpenAP per-flight fuel (kg), bilinear in (R, mass/MTOW); mass fraction is clamped to the table."""
        if not (math.isfinite(R_nm) and R_nm >= 0.0):
            raise ValueError(f"R_nm must be finite and >= 0, got {R_nm!r}")
        if R_nm > self._R[-1] + 1e-9:
            raise ValueError(f"R_nm={R_nm} is beyond the table ({self._R[-1]} nm); not extrapolated")
        F = self._spec(model)["fuel_kg"]
        mf = min(max(mass_fraction, self._MF[0]), self._MF[-1])
        i, t = _interp_index(self._R, min(R_nm, self._R[-1]))
        j, u = _interp_index(self._MF, mf)
        lo = F[i][j] * (1 - u) + F[i][j + 1] * u
        hi = F[i + 1][j] * (1 - u) + F[i + 1][j + 1] * u
        return lo * (1 - t) + hi * t

    def _marginal_burn_kg_per_nm(self, model: str, mass_fraction: float) -> float:
        a, b = 500.0, 1000.0
        return (self.trip_fuel_kg(model, b, mass_fraction) - self.trip_fuel_kg(model, a, mass_fraction)) / (b - a)

    def reserve_kg(self, model: str, payload: float) -> float:
        """Reserve fuel V for this payload (fixed point: V is burned at the landing mass OEW+P+V)."""
        key = (model, payload)
        hit = self._reserve_cache.get(key)
        if hit is not None:
            return hit
        s = self._spec(model)
        pr = self.params
        v = 0.0
        for _ in range(60):
            mf = (s["oew_kg"] + payload + v) / s["mtow_kg"]
            alt = self.trip_fuel_kg(model, min(pr.reserve_alternate_nm, self._R[-1]), mf) \
                if pr.reserve_alternate_nm > 0 else 0.0
            hold = (pr.reserve_hold_min / 60.0) * s["cruise_mach"] * SPEED_OF_SOUND_KT \
                * self._marginal_burn_kg_per_nm(model, mf) if pr.reserve_hold_min > 0 else 0.0
            vn = (alt + hold) * (1.0 + pr.contingency_frac)
            if abs(vn - v) < 1e-9:
                v = vn
                break
            v = vn
        self._reserve_cache[key] = v
        return v

    # -- feasibility ----------------------------------------------------------

    def _check(self, model: str, payload: float, R_nm: float) -> bool:
        s = self._spec(model)
        v = self.reserve_kg(model, payload)
        base = s["oew_kg"] + payload + v
        if base > s["mlw_kg"] + 1e-9 or base > s["mtow_kg"] + 1e-9:
            return False
        if R_nm > self._R[-1] + 1e-9:
            return False
        t = self.trip_fuel_kg(model, R_nm, base / s["mtow_kg"])
        for _ in range(60):
            tn = self.trip_fuel_kg(model, R_nm, (base + t / 2.0) / s["mtow_kg"])
            if abs(tn - t) < 1e-7:
                t = tn
                break
            t = tn
        return (base + t <= s["mtow_kg"] + 1e-6) and (t + v <= s["mfc_kg"] + 1e-6)

    @staticmethod
    def _check_inputs(payload: float) -> None:
        if not (math.isfinite(payload) and payload >= 0.0):
            raise ValueError(f"payload must be finite and >= 0 kg, got {payload!r}")

    def feasible(self, model: str, payload: float, R_nm: float) -> bool:
        """True iff ``model`` can fly ``R_nm`` carrying ``payload`` kg plus reserves."""
        self._check_inputs(payload)
        if not (math.isfinite(R_nm) and R_nm >= 0.0):
            raise ValueError(f"R_nm must be finite and >= 0, got {R_nm!r}")
        return self._check(model, payload, R_nm)

    def max_range_nm(self, model: str, payload: float) -> float:
        """Largest stage length (nm, capped at the table's maximum) feasible at ``payload``; 0 if none."""
        self._check_inputs(payload)
        self._spec(model)
        if not self._check(model, payload, 0.0):
            return 0.0
        hi = self._R[-1]
        if self._check(model, payload, hi):
            return hi
        lo = 0.0
        for _ in range(60):
            mid = 0.5 * (lo + hi)
            if self._check(model, payload, mid):
                lo = mid
            else:
                hi = mid
        return lo
