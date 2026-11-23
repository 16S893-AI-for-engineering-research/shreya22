"""
gridding.py -- put per-segment emissions into 3-D grid cells (NW-42).

What it does
------------
Takes network_perf output (per directed segment, per species, per phase kg;
NW-40/NW-51) and distributes it over a lat / lon / vertical grid:

* LTO phase (trajectory rows at or below 3000 ft, ``flight_emissions.LTO_CEILING_FT``)
  -> the airport's column: take-off / initial-climb mass at the ORIGIN airport,
  approach / landing mass at the DESTINATION airport, each at the altitude of
  the OpenAP trajectory row it came from.
* CCD phase (climb / cruise / descent above 3000 ft) -> along the great-circle
  track from origin to destination, at the along-track fraction
  (distance flown / total distance) and altitude of each trajectory row.
* GND phase (NW-55, ADR 0012; taxi / idle and APU, only when network_perf was run with
  ground emissions) -> the airport's surface cell: the departure side of a segment at
  the ORIGIN, the arrival side at the DESTINATION, in the lowest vertical level (the
  source is on the ground; there is no trajectory to follow).  Flight phases are
  unchanged.

Each species' phase total is distributed in proportion to that species' own
per-row mass in an OpenAP-derived :class:`FlightProfile`.  Weights are
normalised, so the gridded total equals the segment total BY CONSTRUCTION; mass
falling outside the grid domain is kept in an explicit ``outside`` ledger, so
``sum(cells) + outside == total`` for every species and phase.  That identity
is what :func:`check_conservation` verifies (rel. tol. 1e-12).

The grid is a parameter
-----------------------
:class:`GridDef` (lon edges, lat edges, :class:`VerticalAxis` of pressure [hPa,
decreasing] or altitude [m, increasing] edges) is the only thing that knows
about the grid.  The adjoint's real grid is undocumented until NW-41, so NOTHING
here is GEOS-Chem-specific; the standard 4x5 / 2x2.5 and 72-level grids exist
only as test fixtures (tests/gc_grid_fixtures.py).  When NW-41 documents the
adjoint grid, build a GridDef from it and re-run; no code here should change
(unless the adjoint uses a non-rectilinear grid, which GridDef does not model).

MODELLING ASSUMPTIONS (flagged; none is an ADR; all reversible)
---------------------------------------------------------------
A1 Within a phase, a species is distributed in proportion to its own mass per
   trajectory step (so cruise NOx follows cruise NOx emission, not fuel).
A2 One aircraft type per (segment, share): a segment's profile is the
   share-weighted mix of per-aircraft profiles (:func:`mix_profiles`); the
   mixed profile weights are the shares, matching network_perf.
A3 Altitude is pressure altitude in the ISA; a pressure vertical axis is
   compared with ISA pressure at that altitude (:func:`isa_pressure_hpa`).  The
   real surface pressure / terrain of a GEOS-Chem column (and the hybrid
   Ap/Bp level edges for a given Psurf) are NOT modelled: pass the pressure
   edges you want (:func:`hybrid_pressure_edges` builds them for a fixed Psurf).
A4 The synthetic OpenAP trajectory has no taxi and no airport elevation
   (altitude = height above the airport = MSL); taxi / idle / APU emissions are
   a separate GND phase (ground_emissions.py, NW-55) that is put at the airport
   coordinates at altitude 0 m.  LTO rows sit at their trajectory altitude,
   directly above the airport coordinates.
A5 The track is the great circle (spherical Earth, R = 6 371 000 m) and the
   along-track position of a row is s / s_total of the OpenAP trajectory.
A6 Cell areas are spherical (R above) and are provided for the later
   concentration-per-area step; not used for allocation.
A7 Points exactly on a cell edge go to the cell above / east of it (lower edge
   inclusive); the top lat / vertical edge and the last lon edge (regional grid)
   are inclusive.  Longitude is periodic (mod 360 deg), so a regional grid that
   spans < 360 deg flags the rest as outside.
A8 One snapshot, no time dimension (annual or per-quarter totals, as in the
   pipeline).  Emissions are kg per cell per run, not a flux.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

# Trajectory-interval roles.
LTO_DEP, LTO_ARR, CCD = 0, 1, 2
PHASES: Tuple[str, str] = ("LTO", "CCD")
GND = "GND"                       # ground (taxi/idle + APU) phase, placed at the airport (NW-55)
ALL_PHASES: Tuple[str, str, str] = ("LTO", "CCD", GND)
EARTH_RADIUS_M = 6_371_000.0
FUEL = "fuel"
CONSERVATION_RTOL = 1e-12


class ConservationError(RuntimeError):
    """Gridded + outside mass differs from the segment total beyond tolerance."""


# ── grid definition ──────────────────────────────────────────────────────────
@dataclass(frozen=True)
class VerticalAxis:
    """Vertical level edges.  ``pressure_hPa``: strictly decreasing, > 0 (surface
    first).  ``altitude_m``: strictly increasing.  Validated by GridDef."""

    kind: str
    edges: tuple


def _finite_tuple(x, what: str) -> tuple:
    t = tuple(float(v) for v in x)
    if not all(math.isfinite(v) for v in t):
        raise ValueError(f"{what}: non-finite edge")
    if len(t) < 2:
        raise ValueError(f"{what}: need at least 2 edges")
    return t


@dataclass(frozen=True)
class GridDef:
    """Rectilinear lat/lon grid with a 1-D vertical axis (same levels in every column)."""

    lon_edges: tuple
    lat_edges: tuple
    vertical: VerticalAxis
    name: str = ""

    def __post_init__(self):
        lon = _finite_tuple(self.lon_edges, "lon_edges")
        lat = _finite_tuple(self.lat_edges, "lat_edges")
        if np.any(np.diff(lon) <= 0) or lon[-1] - lon[0] > 360.0 + 1e-9:
            raise ValueError("lon_edges must increase strictly and span at most 360 degrees")
        if np.any(np.diff(lat) <= 0) or lat[0] < -90.0 or lat[-1] > 90.0:
            raise ValueError("lat_edges must increase strictly within [-90, 90]")
        v = self.vertical
        if v.kind not in ("pressure_hPa", "altitude_m"):
            raise ValueError(f"vertical.kind must be 'pressure_hPa' or 'altitude_m'; got {v.kind!r}")
        ve = _finite_tuple(v.edges, "vertical.edges")
        if v.kind == "altitude_m" and np.any(np.diff(ve) <= 0):
            raise ValueError("altitude edges must increase strictly")
        if v.kind == "pressure_hPa" and (np.any(np.diff(ve) >= 0) or ve[-1] <= 0):
            raise ValueError("pressure edges must decrease strictly and be positive")
        object.__setattr__(self, "lon_edges", lon)
        object.__setattr__(self, "lat_edges", lat)
        object.__setattr__(self, "vertical", VerticalAxis(v.kind, ve))

    @property
    def shape(self) -> Tuple[int, int, int]:
        """(n_level, n_lat, n_lon)."""
        return (len(self.vertical.edges) - 1, len(self.lat_edges) - 1, len(self.lon_edges) - 1)

    def to_dict(self) -> dict:
        return {"lon_edges": list(self.lon_edges), "lat_edges": list(self.lat_edges),
                "vertical": {"kind": self.vertical.kind, "edges": list(self.vertical.edges)},
                "name": self.name}

    @classmethod
    def from_dict(cls, d: Mapping) -> "GridDef":
        return cls(tuple(d["lon_edges"]), tuple(d["lat_edges"]),
                   VerticalAxis(d["vertical"]["kind"], tuple(d["vertical"]["edges"])), d.get("name", ""))


def hybrid_pressure_edges(ap: Sequence[float], bp: Sequence[float], psurf_hpa: float) -> np.ndarray:
    """Level-edge pressures p = Ap + Bp * Psurf (hPa) of a hybrid sigma-pressure grid."""
    ap, bp = np.asarray(ap, float), np.asarray(bp, float)
    if ap.shape != bp.shape or ap.ndim != 1 or not (math.isfinite(psurf_hpa) and psurf_hpa > 0):
        raise ValueError("Ap, Bp must be 1-D of equal length and Psurf finite and positive")
    return ap + bp * float(psurf_hpa)


def cell_areas_m2(grid: GridDef, radius_m: float = EARTH_RADIUS_M) -> np.ndarray:
    """Spherical cell areas (n_lat, n_lon): R^2 * dlon * (sin lat2 - sin lat1)."""
    s = np.sin(np.radians(np.asarray(grid.lat_edges)))
    dlon = np.radians(np.diff(np.asarray(grid.lon_edges)))
    return radius_m**2 * np.outer(np.diff(s), dlon)


# ── ISA ──────────────────────────────────────────────────────────────────────
_P0, _T0, _G, _RGAS = 1013.25, 288.15, 9.80665, 287.05287
_Z_MIN, _Z_MAX = -5000.0, 32000.0


def isa_pressure_hpa(z_m):
    """ICAO standard-atmosphere pressure (hPa) at geometric/pressure altitude z_m
    (valid -5 km .. 32 km; ValueError outside, or for non-finite input)."""
    z = np.asarray(z_m, dtype=float)
    if not np.all(np.isfinite(z)) or np.any(z < _Z_MIN) or np.any(z > _Z_MAX):
        raise ValueError(f"altitude outside ISA range [{_Z_MIN}, {_Z_MAX}] m or non-finite")
    n = _G / (_RGAS * 0.0065)                      # 5.2559
    p11 = _P0 * (216.65 / _T0) ** n                # 11 km
    p20 = p11 * math.exp(-_G * 9000.0 / (_RGAS * 216.65))
    trop = _P0 * (1.0 - 0.0065 * z / _T0) ** n
    strat1 = p11 * np.exp(-_G * (z - 11000.0) / (_RGAS * 216.65))
    strat2 = p20 * (1.0 + 0.001 * (z - 20000.0) / 216.65) ** (-_G / (_RGAS * 0.001))
    p = np.where(z <= 11000.0, trop, np.where(z <= 20000.0, strat1, strat2))
    return p if p.ndim else float(p)


# ── locating points ──────────────────────────────────────────────────────────
def locate(grid: GridDef, lat, lon, alt_m):
    """Cell indices of points.  Returns (iz, ilat, ilon, inside); indices are -1 where
    outside.  See A7 for edge conventions."""
    lat = np.atleast_1d(np.asarray(lat, float))
    lon = np.atleast_1d(np.asarray(lon, float))
    alt = np.atleast_1d(np.asarray(alt_m, float))
    if not (np.all(np.isfinite(lat)) and np.all(np.isfinite(lon)) and np.all(np.isfinite(alt))):
        raise ValueError("non-finite coordinate")
    nz, nlat, nlon = grid.shape
    # latitude
    le = np.asarray(grid.lat_edges)
    ilat = np.searchsorted(le, lat, side="right") - 1
    ilat = np.where(lat == le[-1], nlat - 1, ilat)
    ok_lat = (lat >= le[0]) & (lat <= le[-1])
    # longitude (periodic)
    xe = np.asarray(grid.lon_edges)
    span = xe[-1] - xe[0]
    x = xe[0] + np.mod(lon - xe[0], 360.0)
    ilon = np.searchsorted(xe, x, side="right") - 1
    ilon = np.where(x == xe[-1], nlon - 1, ilon)
    ok_lon = (x >= xe[0]) & (x <= xe[-1])
    if span >= 360.0 - 1e-9:
        ok_lon = np.ones_like(ok_lon)
        ilon = np.clip(ilon, 0, nlon - 1)
    # vertical
    ve = np.asarray(grid.vertical.edges)
    if grid.vertical.kind == "altitude_m":
        iz = np.searchsorted(ve, alt, side="right") - 1
        iz = np.where(alt == ve[-1], nz - 1, iz)
        ok_z = (alt >= ve[0]) & (alt <= ve[-1])
    else:
        if np.any(alt > _Z_MAX):
            raise ValueError("altitude above ISA range for a pressure-axis grid")
        p = isa_pressure_hpa(np.maximum(alt, _Z_MIN))
        iz = np.searchsorted(-ve, -p, side="right") - 1      # largest k with edge[k] >= p
        iz = np.where(p == ve[-1], nz - 1, iz)
        ok_z = (p <= ve[0]) & (p >= ve[-1])
    inside = ok_lat & ok_lon & ok_z
    iz, ilat, ilon = (np.where(inside, a, -1).astype(np.int64) for a in (iz, ilat, ilon))
    return iz, ilat, ilon, inside


# ── great circle ─────────────────────────────────────────────────────────────
def _unit(lat_deg, lon_deg):
    la, lo = np.radians(lat_deg), np.radians(lon_deg)
    return np.stack([np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la) * np.ones_like(lo)], axis=-1)


def great_circle_points(p1: Tuple[float, float], p2: Tuple[float, float], frac):
    """(lat, lon) in degrees of the points a fraction ``frac`` in [0, 1] of the way along
    the great circle p1 -> p2 (spherical interpolation).  Exactly antipodal endpoints
    raise ValueError (track undefined); identical endpoints return p1."""
    f = np.atleast_1d(np.asarray(frac, float))
    if np.any(~np.isfinite(f)) or np.any(f < 0.0) or np.any(f > 1.0):
        raise ValueError("frac must be in [0, 1]")
    a, b = _unit(p1[0], p1[1]), _unit(p2[0], p2[1])
    omega = math.atan2(float(np.linalg.norm(np.cross(a, b))), float(np.dot(a, b)))
    if omega < 1e-12:
        return np.full(f.shape, float(p1[0])), np.full(f.shape, float(p1[1]))
    if math.pi - omega < 1e-9:
        raise ValueError("antipodal endpoints: great-circle track is undefined")
    so = math.sin(omega)
    v = (np.sin((1.0 - f) * omega) / so)[:, None] * a + (np.sin(f * omega) / so)[:, None] * b
    lat = np.degrees(np.arctan2(v[:, 2], np.hypot(v[:, 0], v[:, 1])))
    lon = np.degrees(np.arctan2(v[:, 1], v[:, 0]))
    return lat, lon


# ── flight profile ───────────────────────────────────────────────────────────
@dataclass(frozen=True)
class FlightProfile:
    """Per-trajectory-interval emission mass of a (mix of) flight(s).

    frac   along-track position in [0, 1] of the interval (only used for CCD)
    alt_m  interval altitude (m)
    role   LTO_DEP / LTO_ARR / CCD
    mass   {species: per-interval mass (any consistent unit; only ratios matter)}
    """

    frac: np.ndarray
    alt_m: np.ndarray
    role: np.ndarray
    mass: Dict[str, np.ndarray]

    def __post_init__(self):
        frac = np.asarray(self.frac, float)
        alt = np.asarray(self.alt_m, float)
        role = np.asarray(self.role)
        n = len(frac)
        if frac.ndim != 1 or len(alt) != n or len(role) != n:
            raise ValueError("frac, alt_m, role must be 1-D arrays of equal length")
        if not (np.all(np.isfinite(frac)) and np.all(np.isfinite(alt))):
            raise ValueError("non-finite frac / alt_m")
        if np.any(frac < 0.0) or np.any(frac > 1.0):
            raise ValueError("frac must be in [0, 1]")
        if not np.all(np.isin(role, (LTO_DEP, LTO_ARR, CCD))):
            raise ValueError("role must be LTO_DEP, LTO_ARR or CCD")
        mass = {}
        for k, m in self.mass.items():
            m = np.asarray(m, float)
            if m.shape != (n,):
                raise ValueError(f"mass[{k!r}] has shape {m.shape}, expected ({n},)")
            if not np.all(np.isfinite(m)) or np.any(m < 0.0):
                raise ValueError(f"mass[{k!r}] must be finite and non-negative")
            mass[k] = m
        object.__setattr__(self, "frac", frac)
        object.__setattr__(self, "alt_m", alt)
        object.__setattr__(self, "role", role.astype(np.int64))
        object.__setattr__(self, "mass", mass)


def mix_profiles(profiles: Sequence[FlightProfile], weights: Sequence[float]) -> FlightProfile:
    """Concatenate profiles, scaling each one's mass by its (normalised) weight (A2)."""
    w = np.asarray(weights, float)
    if len(profiles) != len(w) or len(w) == 0:
        raise ValueError("need one weight per profile")
    if not np.all(np.isfinite(w)) or np.any(w < 0) or w.sum() <= 0:
        raise ValueError("weights must be finite, non-negative, with positive sum")
    w = w / w.sum()
    keys = set(profiles[0].mass)
    if any(set(p.mass) != keys for p in profiles):
        raise ValueError("profiles report different species")
    return FlightProfile(
        frac=np.concatenate([p.frac for p in profiles]),
        alt_m=np.concatenate([p.alt_m for p in profiles]),
        role=np.concatenate([p.role for p in profiles]),
        mass={k: np.concatenate([wi * p.mass[k] for p, wi in zip(profiles, w)]) for k in keys},
    )


def openap_profile(ac: str, distance_nm: float, mass_fraction: float = 0.8, *,
                   species: Optional[Tuple[str, ...]] = None, **species_kw) -> FlightProfile:
    """Per-interval profile (kg per species + fuel) of one synthetic OpenAP flight.

    Uses exactly the trajectory, fuel flow and species rate functions of
    ``flight_emissions.flight_species`` (a test pins the totals equal), but keeps
    each 10 s interval instead of summing.  Interval k spans rows k..k+1; mass is
    rate[k] * dt[k] (left Riemann, as upstream); altitude and along-track fraction
    are interval midpoints.  LTO = rows with altitude <= 3000 ft; those before the
    highest point are departure (role LTO_DEP), the rest arrival (LTO_ARR).
    """
    import warnings

    import flight_emissions as fe
    import openap_perf as op
    from openap.emission import Emission
    from openap.fuel import FuelFlow  # noqa: F401  (model built via op cache)

    species = tuple(species) if species is not None else fe.DEFAULT_SPECIES
    if distance_nm <= 0:
        raise ValueError(f"distance_nm must be positive; got {distance_nm!r}")
    if not (0.0 < mass_fraction <= 1.0):
        raise ValueError(f"mass_fraction must be in (0, 1]; got {mass_fraction!r}")
    unknown = [s for s in species if s not in fe.SPECIES]
    if unknown:
        raise ValueError(f"unknown species {unknown}; registered: {sorted(fe.SPECIES)}")
    ac_lc = ac.lower()
    df = op.trajectory_for_distance(ac_lc, distance_nm)
    tas = df["groundspeed"].to_numpy(float)
    alt_ft = df["altitude"].to_numpy(float)
    vs = df["vertical_rate"].to_numpy(float)
    t = df["t"].to_numpy(float)
    n = len(t)
    s = df["s"].to_numpy(float) if "s" in df else np.concatenate(
        [[0.0], np.cumsum(0.514444 * 0.5 * (tas[1:] + tas[:-1]) * np.diff(t))])

    mass_kg = mass_fraction * op._mtow(ac_lc)
    try:
        ff_model = op._fuelflow_model(ac_lc, False)
    except (ValueError, FileNotFoundError):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            ff_model = op._fuelflow_model(ac_lc, True)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        ffac = ff_model.enroute(mass=mass_kg, tas=tas, alt=alt_ft, vs=vs)
    nan = np.isnan(ffac)
    if nan.sum() / n > 0.02:
        raise ValueError(f"nan_fraction={nan.sum() / n:.4f} > 0.02 for {ac!r} at {distance_nm} nm")
    if nan.any():
        idx = np.arange(n)
        ffac = np.interp(idx, idx[~nan], ffac[~nan])

    tas_safe = np.where(tas == 0.0, 1.0, tas)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        em = Emission(ac_lc, use_synonym=True)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        ff_sl, _ = em._fl2sl(ffac, tas_safe, alt_ft)
    ctx = fe.Context(
        ffac=ffac, tas=tas_safe, alt=alt_ft, em=em, engine=fe.engine_record_for(ac_lc),
        n_eng=int(em.n_eng), ff_sl=np.asarray(ff_sl, float),
        fuel_sulfur_ppm=float(species_kw.get("fuel_sulfur_ppm", fe.eedb.DEFAULT_FUEL_SULFUR_PPM)),
        s6_fraction=float(species_kw.get("s6_fraction", fe.eedb.DEFAULT_S6_FRACTION)),
    )
    dt = np.diff(t)
    mass: Dict[str, np.ndarray] = {FUEL: ffac[:-1] * dt}
    for name in species:
        rate = np.asarray(fe.SPECIES[name].rate(ctx), float)
        if rate.shape == ():
            rate = np.full(n, float(rate))
        if rate.shape != (n,) or not np.all(np.isfinite(rate)) or np.any(rate < 0.0):
            raise ValueError(f"species {name!r} produced a non-finite/negative/misshaped rate")
        mass[name] = rate[:-1] * dt * 1e-3          # g/s * s -> kg

    if not s[-1] > 0.0:
        raise ValueError("trajectory has zero length")
    frac = np.clip(0.5 * (s[:-1] + s[1:]) / s[-1], 0.0, 1.0)
    alt_m = 0.5 * (alt_ft[:-1] + alt_ft[1:]) * 0.3048
    lto = alt_ft[:-1] <= fe.LTO_CEILING_FT
    peak = int(np.argmax(alt_ft))
    role = np.where(~lto, CCD, np.where(np.arange(n - 1) < peak, LTO_DEP, LTO_ARR))
    return FlightProfile(frac=frac, alt_m=alt_m, role=role, mass=mass)


def make_profile_fn(
    mix: Mapping,
    distance_fn: Callable[[str, str], float],
    *,
    bts_to_openap: Optional[Mapping[str, str]] = None,
    species: Optional[Tuple[str, ...]] = None,
    distance_round_nm: float = 10.0,
) -> Callable[[str, str, Mapping], FlightProfile]:
    """Profile callback for :func:`grid_network`: for a segment, mix the OpenAP profiles of
    the segment's mapped aircraft by departure share, at the segment distance rounded
    to ``distance_round_nm`` (same rounding as ``make_species_perf``).  Unmapped
    shares are skipped, like network_perf (their emissions are not in the totals)."""
    if bts_to_openap is None:
        from fleet import BTS_TO_OPENAP as bts_to_openap  # noqa: N811
    cache: Dict[Tuple[str, float], FlightProfile] = {}

    def fn(origin: str, dest: str, seg: Mapping) -> FlightProfile:
        d = max(round(distance_fn(origin, dest) / distance_round_nm) * distance_round_nm, distance_round_nm)
        shares = mix[(origin, dest)]["shares"]
        profs, w = [], []
        for code, share in shares.items():
            ac = bts_to_openap.get(code)
            if ac is None or share <= 0:
                continue
            key = (ac, d)
            if key not in cache:
                cache[key] = openap_profile(ac, d, species=species)
            profs.append(cache[key])
            w.append(share)
        if not profs:
            raise ValueError(f"segment {(origin, dest)}: no mapped aircraft to build a profile from")
        return mix_profiles(profs, w)

    return fn


# ── gridded result ───────────────────────────────────────────────────────────
@dataclass
class GriddedEmissions:
    """kg per cell: ``fields[species][phase]`` has shape ``grid.shape``;
    ``outside[species][phase]`` is the kg that fell outside the grid domain."""

    grid: GridDef
    fields: Dict[str, Dict[str, np.ndarray]] = field(default_factory=dict)
    outside: Dict[str, Dict[str, float]] = field(default_factory=dict)

    @classmethod
    def empty(cls, grid: GridDef) -> "GriddedEmissions":
        return cls(grid)

    def _cell(self, species: str, phase: str) -> np.ndarray:
        arr = self.fields.setdefault(species, {}).get(phase)
        if arr is None:
            arr = self.fields[species][phase] = np.zeros(self.grid.shape)
            self.outside.setdefault(species, {}).setdefault(phase, 0.0)
        return arr

    def total_kg(self, species: str, phase: Optional[str] = None) -> float:
        ph = self.fields.get(species, {})
        return float(sum(a.sum() for p, a in ph.items() if phase in (None, p)))

    def outside_kg(self, species: str, phase: Optional[str] = None) -> float:
        ph = self.outside.get(species, {})
        return float(sum(v for p, v in ph.items() if phase in (None, p)))

    def field(self, species: str, phase: Optional[str] = None) -> np.ndarray:
        """Cell array for a species (summed over phases unless ``phase`` is given)."""
        ph = self.fields.get(species, {})
        out = np.zeros(self.grid.shape)
        for p, a in ph.items():
            if phase in (None, p):
                out = out + a
        return out

    def to_npz(self, path) -> None:
        arrays = {}
        for sp, ph in self.fields.items():
            for p, a in ph.items():
                arrays[f"f|{sp}|{p}"] = a
        meta = {"grid": self.grid.to_dict(),
                "outside": {sp: dict(ph) for sp, ph in self.outside.items()}}
        np.savez_compressed(path, _meta=np.array(json.dumps(meta)), **arrays)

    @classmethod
    def from_npz(cls, path) -> "GriddedEmissions":
        with np.load(path, allow_pickle=False) as z:
            meta = json.loads(str(z["_meta"]))
            out = cls(GridDef.from_dict(meta["grid"]))
            for key in z.files:
                if key.startswith("f|"):
                    _, sp, p = key.split("|")
                    out.fields.setdefault(sp, {})[p] = z[key].copy()
        out.outside = {sp: {p: float(v) for p, v in ph.items()} for sp, ph in meta["outside"].items()}
        return out


def _check_total(species: str, phase: str, kg) -> float:
    if phase not in ALL_PHASES:
        raise ValueError(f"unknown phase {phase!r} for {species!r}; expected one of {ALL_PHASES}")
    kg = float(kg)
    if not math.isfinite(kg) or kg < 0.0:
        raise ValueError(f"{species}/{phase}: kg must be finite and non-negative (negative or non-finite: {kg!r})")
    return kg


def grid_segment(
    out: GriddedEmissions,
    profile: FlightProfile,
    origin: Tuple[float, float],
    dest: Tuple[float, float],
    totals: Mapping[str, Mapping[str, float]],
) -> None:
    """Add one segment's emissions to ``out``.

    ``totals`` = {species: {"LTO": kg, "CCD": kg}} for the whole segment (all flights).
    Weights per species come from ``profile.mass[species]``.  Raises ValueError for an
    unknown phase, negative/non-finite kg, or a positive target with no weight (e.g. CCD
    mass but no CCD intervals); KeyError if the profile lacks a species.
    """
    nz, nlat, nlon = out.grid.shape
    lto_dep = profile.role == LTO_DEP
    lto_arr = profile.role == LTO_ARR
    ccd = profile.role == CCD

    # positions of every interval (computed once per segment)
    lat = np.empty(len(profile.frac))
    lon = np.empty(len(profile.frac))
    lat[lto_dep], lon[lto_dep] = origin
    lat[lto_arr], lon[lto_arr] = dest
    if ccd.any():
        lat[ccd], lon[ccd] = great_circle_points(origin, dest, profile.frac[ccd])
    iz, ilat, ilon, inside = locate(out.grid, lat, lon, profile.alt_m)
    flat = np.where(inside, (iz * nlat + ilat) * nlon + ilon, 0)

    for sp, phases in totals.items():
        if sp not in profile.mass:
            raise KeyError(f"profile has no mass for species {sp!r} (has {sorted(profile.mass)})")
        m = profile.mass[sp]
        for ph, kg in phases.items():
            kg = _check_total(sp, ph, kg)
            if ph == GND:
                raise ValueError("GND mass is placed with grid_ground, not grid_segment")
            sel = (lto_dep | lto_arr) if ph == "LTO" else ccd
            w = np.where(sel, m, 0.0)
            wsum = w.sum()
            if kg == 0.0:
                continue
            if not wsum > 0.0:
                raise ValueError(f"{sp}/{ph}: {kg} kg to place but the profile has no {ph} weight")
            placed = w * (kg / wsum)
            arr = out._cell(sp, ph)
            arr.reshape(-1)[:] += np.bincount(flat[inside], weights=placed[inside], minlength=arr.size)
            out.outside[sp][ph] = out.outside[sp].get(ph, 0.0) + float(placed[~inside].sum())


def grid_ground(
    out: GriddedEmissions,
    airport: Tuple[float, float],
    masses: Mapping[str, float],
) -> None:
    """Add ground-phase (GND) mass {species: kg} at one airport's surface cell (lowest level).

    Outside-domain mass goes to the explicit ``outside`` ledger like every other phase."""
    lat, lon = airport
    iz, ilat, ilon, inside = locate(out.grid, [lat], [lon], [0.0])
    for sp, kg in masses.items():
        kg = _check_total(sp, GND, kg)
        arr = out._cell(sp, GND)
        if kg == 0.0:
            continue
        if bool(inside[0]):
            arr[int(iz[0]), int(ilat[0]), int(ilon[0])] += kg
        else:
            out.outside[sp][GND] = out.outside[sp].get(GND, 0.0) + kg


# ── network level ────────────────────────────────────────────────────────────
def _seg_totals(seg: Mapping) -> Dict[str, Dict[str, float]]:
    tot = {sp: dict(ph) for sp, ph in (seg.get("species_kg") or {}).items()}
    if seg.get("fuel_phase_kg"):
        tot[FUEL] = dict(seg["fuel_phase_kg"])
    return tot


def _ground_masses(seg: Mapping, side: str) -> Dict[str, float]:
    """{species or 'fuel': kg} of one side ('dep' / 'arr') of a segment's ground emissions."""
    gnd = seg.get("ground")
    if not gnd:
        return {}
    mv = gnd[side]
    out = {sp: kg for sp, kg in mv["species_kg"].items()}
    out[FUEL] = mv["fuel_kg"]
    return out


def expected_totals(perf_result: Mapping) -> Dict[str, Dict[str, float]]:
    """Per-species, per-phase kg summed from the segment rows of a network_perf result
    (fuel under the key 'fuel').  Independent of any gridding."""
    acc: Dict[str, Dict[str, float]] = {}
    for seg in perf_result["segments"].values():
        for sp, ph in _seg_totals(seg).items():
            for p, kg in ph.items():
                acc.setdefault(sp, {})[p] = acc.get(sp, {}).get(p, 0.0) + kg
        for side in ("dep", "arr"):                         # NW-55: ground phase
            for sp, kg in _ground_masses(seg, side).items():
                acc.setdefault(sp, {})[GND] = acc.get(sp, {}).get(GND, 0.0) + kg
    return acc


def conservation_report(out: GriddedEmissions, perf_result: Mapping) -> Dict[str, float]:
    """Worst relative error per species of (cells + outside) vs the segment total, over phases."""
    exp = expected_totals(perf_result)
    if "total_species_kg" in perf_result:                 # network_perf's own roll-up must agree
        for sp, ph in perf_result["total_species_kg"].items():
            for p, kg in ph.items():
                e = exp.get(sp, {}).get(p, 0.0)
                if abs(e - kg) > CONSERVATION_RTOL * max(abs(kg), 1e-300) + 1e-300:
                    raise ConservationError(
                        f"{sp}/{p}: sum of segments {e!r} != total_species_kg {kg!r}")
    rep: Dict[str, float] = {}
    for sp in set(exp) | set(out.fields):
        worst = 0.0
        for p in ALL_PHASES:
            e = exp.get(sp, {}).get(p, 0.0)
            got = out.total_kg(sp, p) + out.outside_kg(sp, p)
            scale = max(abs(e), abs(got), 1e-300)
            worst = max(worst, abs(got - e) / scale)
        rep[sp] = worst
    return rep


def check_conservation(out: GriddedEmissions, perf_result: Mapping, rtol: float = CONSERVATION_RTOL) -> Dict[str, float]:
    """Raise ConservationError unless, for every species and phase,
    sum(cells) + outside equals the segment total to ``rtol`` (relative)."""
    rep = conservation_report(out, perf_result)
    bad = {sp: r for sp, r in rep.items() if not r <= rtol}
    if bad:
        raise ConservationError(f"mass not conserved (relative error > {rtol}): {bad}")
    return rep


def grid_network(
    grid: GridDef,
    perf_result: Mapping,
    profile_fn: Callable[[str, str, Mapping], FlightProfile],
    coords: Mapping[str, Tuple[float, float]],
    *,
    check: bool = True,
) -> GriddedEmissions:
    """Grid every segment of a network_perf result.  ``coords``: airport -> (lat, lon);
    ``profile_fn(origin, dest, segment_row)`` -> FlightProfile (see make_profile_fn).
    Segments are processed in sorted order (deterministic).  With ``check`` the
    mass-conservation identity is enforced before returning."""
    out = GriddedEmissions.empty(grid)
    for (o, d), seg in sorted(perf_result["segments"].items()):
        for code in (o, d):
            if code not in coords:
                raise KeyError(f"no coordinates for airport {code!r} (segment {(o, d)})")
        totals = _seg_totals(seg)
        if not totals:
            raise ValueError(f"segment {(o, d)} has no species_kg / fuel_phase_kg to grid")
        grid_segment(out, profile_fn(o, d, seg), coords[o], coords[d], totals)
        if seg.get("ground"):                                # NW-55: at the airports, on the ground
            grid_ground(out, coords[o], _ground_masses(seg, "dep"))
            grid_ground(out, coords[d], _ground_masses(seg, "arr"))
    if check:
        check_conservation(out, perf_result)
    return out
