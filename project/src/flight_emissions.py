"""
flight_emissions.py — per-species, per-phase emissions for one synthetic flight (NW-40).

Species registry
----------------
``SPECIES`` maps a species name to a :class:`Species` whose ``rate`` callable
returns the emission RATE in g/s for every trajectory row, given a
:class:`Context` (total fuel flow, speed, altitude, engine record, ...).
Adding a species (e.g. when the GEOS-Chem adjoint's list is confirmed in NW-41)
is one ``register_species(name, rate_fn, basis=..., source=...)`` call; nothing
else (integration, phase split, network aggregation) needs to change.

Default species: NOx, HC, CO, nvPM, SO2, SO4
    NOx, HC, CO   OpenAP ``Emission`` (BFFM2 on the ICAO EEDB certification
                  points), as the existing ``flight_fuel_nox`` already does for NOx.
                  Mass basis: NOx as NO2-equivalent (ICAO EEDB convention);
                  HC and CO as mass of HC / CO.
    nvPM          EEDB measured EImass_SL, or FOA3 from smoke number (see eedb.py).
                  Mass of non-volatile PM (black carbon proxy), NOT number.
    SO2, SO4      fuel-sulfur assumption (see eedb.py); SO4 = particulate sulfate
                  mass as SO4.

The species list MUST eventually match the GEOS-Chem adjoint's emission-species
list (NW-41, still open): species the adjoint has no sensitivity for are
harmless but unused; species the adjoint needs that are missing here (e.g. NH3,
volatile organics, OC) must be registered.  Mapping to adjoint tracer names and
units is NW-41/NW-42's job; this module only produces kg of each species.

Phases
------
``LTO``  trajectory rows with altitude <= LTO_CEILING_FT (3000 ft, ICAO LTO
         ceiling; the synthetic trajectory starts at the surface so MSL ~ AGL).
``CCD``  climb / cruise / descent above it.
Because the synthetic trajectory contains one climb and one descent, ``LTO``
contains take-off, initial climb and final approach/landing; it contains NO
taxi (OpenAP trajectory starts at brake release) — taxi/idle emissions are
therefore omitted (flagged limitation, see docs/emissions-species.md).

Integration is the same left-Riemann sum over the time step used by
``openap_perf.flight_fuel_nox``; a test pins totals equal to it.
"""
from __future__ import annotations

import math
import warnings
from dataclasses import dataclass
from typing import Callable, Dict, Optional, Tuple

import numpy as np
import pandas as pd
from openap import prop
from openap.emission import Emission
from openap.fuel import FuelFlow

import eedb
import openap_perf as _op

PHASES: Tuple[str, str] = ("LTO", "CCD")
#: ICAO LTO cycle ceiling (ft).  Rows at or below this altitude are LTO.
LTO_CEILING_FT = 3000.0


@dataclass(frozen=True)
class Context:
    """Everything a species rate function may use (arrays are per trajectory row)."""

    ffac: np.ndarray          # total fuel flow, all engines, kg/s
    tas: np.ndarray           # true airspeed, kt (ground rows already 1 kt)
    alt: np.ndarray           # altitude, ft
    em: Emission              # OpenAP emission model for the aircraft
    engine: eedb.EngineRecord  # EEDB record of the aircraft's default engine
    n_eng: int
    ff_sl: np.ndarray         # per-engine sea-level-equivalent fuel flow, kg/s
    fuel_sulfur_ppm: float
    s6_fraction: float


@dataclass(frozen=True)
class Species:
    name: str
    rate: Callable[[Context], np.ndarray]   # g/s per row
    basis: str                              # what the mass means (e.g. "as NO2")
    source: str                             # EI provenance


SPECIES: Dict[str, Species] = {}


def register_species(name: str, rate: Callable[[Context], np.ndarray], *, basis: str, source: str) -> None:
    """Add (or replace) a species.  ``rate(ctx)`` must return g/s per trajectory row."""
    if not name or not basis or not source:
        raise ValueError("species needs a name, a mass basis and a source")
    SPECIES[name] = Species(name, rate, basis, source)


def unregister_species(name: str) -> None:
    SPECIES.pop(name, None)


# ── default species ──────────────────────────────────────────────────────────
register_species(
    "NOx", lambda c: np.asarray(c.em.nox(ffac=c.ffac, tas=c.tas, alt=c.alt), dtype=float),
    basis="NOx as NO2-equivalent (ICAO EEDB convention)",
    source="ICAO EEDB v32B gaseous EI via OpenAP BFFM2 (DuBois & Paynter 2006)",
)
register_species(
    "HC", lambda c: np.asarray(c.em.hc(ffac=c.ffac, tas=c.tas, alt=c.alt), dtype=float),
    basis="total hydrocarbons, mass of HC",
    source="ICAO EEDB v32B gaseous EI via OpenAP BFFM2",
)
register_species(
    "CO", lambda c: np.asarray(c.em.co(ffac=c.ffac, tas=c.tas, alt=c.alt), dtype=float),
    basis="mass of CO",
    source="ICAO EEDB v32B gaseous EI via OpenAP BFFM2",
)
register_species(
    "nvPM", lambda c: np.asarray(eedb.nvpm_ei_g_per_kg(c.engine, c.ff_sl), dtype=float) * c.ffac,
    basis="non-volatile PM mass (black-carbon proxy), not number",
    source="ICAO EEDB v32B measured nvPM EImass_SL, else FOA3 from smoke number "
           "(Wayson et al. 2009); flow-interpolated at sea-level-equivalent fuel flow, "
           "no altitude correction",
)
register_species(
    "SO2", lambda c: eedb.sulfur_eis_g_per_kg(c.fuel_sulfur_ppm, c.s6_fraction)["SO2"] * c.ffac,
    basis="SO2",
    source="fuel-sulfur assumption (default 600 ppm, ASSUMPTION; Barrett et al. 2010)",
)
register_species(
    "SO4", lambda c: eedb.sulfur_eis_g_per_kg(c.fuel_sulfur_ppm, c.s6_fraction)["SO4"] * c.ffac,
    basis="particulate sulfate as SO4",
    source="fuel-sulfur assumption (default 600 ppm, 2 % S(VI), ASSUMPTIONS)",
)

DEFAULT_SPECIES: Tuple[str, ...] = ("NOx", "HC", "CO", "nvPM", "SO2", "SO4")


def engine_record_for(ac: str) -> eedb.EngineRecord:
    """EEDB record of the aircraft's OpenAP default engine; KeyError names the gap."""
    name = prop.aircraft(ac.lower(), use_synonym=True)["engine"]["default"]
    table = eedb.load_engine_table()
    if name not in table:
        raise KeyError(
            f"engine {name!r} (default of {ac!r}) is not in data/eedb_engine_ei.csv; "
            "rebuild with scripts/build_eedb_extract.py"
        )
    return table[name]


def integrate_species(
    ac: str,
    t: np.ndarray,
    tas: np.ndarray,
    alt: np.ndarray,
    ffac: np.ndarray,
    *,
    species: Tuple[str, ...] = DEFAULT_SPECIES,
    fuel_sulfur_ppm: float = eedb.DEFAULT_FUEL_SULFUR_PPM,
    s6_fraction: float = eedb.DEFAULT_S6_FRACTION,
) -> Dict[str, Dict]:
    """Integrate fuel and each species over a trajectory, split LTO / CCD.

    Parameters are per-row arrays: t (s), tas (kt), alt (ft), ffac (kg/s, all
    engines).  Left-Riemann sum over np.diff(t); the last row only closes the
    final interval.  Returns
    ``{"fuel_kg": {"LTO","CCD"}, "species_kg": {name: {"LTO","CCD"}}}`` in kg.
    """
    t, tas, alt, ffac = (np.asarray(x, dtype=float) for x in (t, tas, alt, ffac))
    n = len(t)
    if not (len(tas) == len(alt) == len(ffac) == n) or n < 2:
        raise ValueError("t, tas, alt, ffac must have equal length >= 2")
    if not (np.all(np.isfinite(t)) and np.all(np.isfinite(alt)) and np.all(np.isfinite(ffac))):
        raise ValueError("trajectory contains non-finite values")
    unknown = [s for s in species if s not in SPECIES]
    if unknown:
        raise ValueError(f"unknown species {unknown}; registered: {sorted(SPECIES)}")

    ac_lc = ac.lower()
    tas_safe = np.where(tas == 0.0, 1.0, tas)  # as openap_perf: avoid /0 on ground-roll row
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        em = Emission(ac_lc, use_synonym=True)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        ff_sl, _ratio = em._fl2sl(ffac, tas_safe, alt)
    ctx = Context(
        ffac=ffac, tas=tas_safe, alt=alt, em=em, engine=engine_record_for(ac_lc),
        n_eng=int(em.n_eng), ff_sl=np.asarray(ff_sl, dtype=float),
        fuel_sulfur_ppm=float(fuel_sulfur_ppm), s6_fraction=float(s6_fraction),
    )

    dt = np.diff(t)
    lto = alt[:-1] <= LTO_CEILING_FT

    def split(rate_per_row: np.ndarray, scale: float) -> Dict[str, float]:
        mass = np.asarray(rate_per_row, dtype=float)[:-1] * dt * scale
        return {"LTO": float(mass[lto].sum()), "CCD": float(mass[~lto].sum())}

    out: Dict[str, Dict] = {"fuel_kg": split(ffac, 1.0), "species_kg": {}}
    for name in species:
        rate = np.asarray(SPECIES[name].rate(ctx), dtype=float)
        if rate.shape == ():
            rate = np.full(n, float(rate))
        if rate.shape != (n,) or not np.all(np.isfinite(rate)) or np.any(rate < 0.0):
            raise ValueError(f"species {name!r} produced a non-finite/negative/misshaped rate")
        out["species_kg"][name] = split(rate, 1e-3)  # g -> kg
    return out


def flight_species(
    ac: str,
    distance_nm: float,
    mass_fraction: float = 0.8,
    *,
    species: Tuple[str, ...] = DEFAULT_SPECIES,
    fuel_sulfur_ppm: float = eedb.DEFAULT_FUEL_SULFUR_PPM,
    s6_fraction: float = eedb.DEFAULT_S6_FRACTION,
) -> Dict[str, Dict]:
    """Per-species, per-phase emissions of one synthetic flight (same trajectory
    and fuel flow as ``openap_perf.flight_fuel_nox``).  Masses in kg."""
    if distance_nm <= 0:
        raise ValueError(f"distance_nm must be positive; got {distance_nm!r}")
    if not (0.0 < mass_fraction <= 1.0):
        raise ValueError(f"mass_fraction must be in (0, 1]; got {mass_fraction!r}")
    ac_lc = ac.lower()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        mtow = float(prop.aircraft(ac_lc, use_synonym=True)["limits"]["MTOW"])
    mass = mass_fraction * mtow

    try:
        climb_m, descent_m = _op._climb_descent_distances(ac_lc, use_synonym=False)
    except ValueError:
        climb_m, descent_m = _op._climb_descent_distances(ac_lc, use_synonym=True)
    cruise_m = max(distance_nm * 1852.0 - climb_m - descent_m, _op._MIN_CRUISE_M)
    try:
        df: pd.DataFrame = _op._get_trajectory(ac_lc, cruise_m, use_synonym=False)
    except ValueError:
        df = _op._get_trajectory(ac_lc, cruise_m, use_synonym=True)

    n_points = len(df)
    tas = df["groundspeed"].values.astype(float)
    alt = df["altitude"].values.astype(float)
    vs = df["vertical_rate"].values.astype(float)
    t = df["t"].values.astype(float)

    try:
        ff_model = FuelFlow(ac_lc, use_synonym=False)
    except (ValueError, FileNotFoundError):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            ff_model = FuelFlow(ac_lc, use_synonym=True)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        fuelflow = ff_model.enroute(mass=mass, tas=tas, alt=alt, vs=vs)

    nan_mask = np.isnan(fuelflow)
    if nan_mask.sum() / n_points > 0.02:
        raise ValueError(
            f"nan_fraction={nan_mask.sum() / n_points:.4f} > 0.02 for {ac!r} at {distance_nm} nm"
        )
    if nan_mask.any():
        idx = np.arange(n_points)
        fuelflow = np.interp(idx, idx[~nan_mask], fuelflow[~nan_mask])

    return integrate_species(
        ac_lc, t, tas, alt, fuelflow, species=species,
        fuel_sulfur_ppm=fuel_sulfur_ppm, s6_fraction=s6_fraction,
    )


def make_species_perf(
    *,
    species: Tuple[str, ...] = DEFAULT_SPECIES,
    fuel_sulfur_ppm: float = eedb.DEFAULT_FUEL_SULFUR_PPM,
    s6_fraction: float = eedb.DEFAULT_S6_FRACTION,
    distance_round_nm: float = 10.0,
) -> Callable[[str, float], Optional[Dict]]:
    """Memoised ``perf(bts_code, distance_nm)`` for ``network_perf``.

    Same contract as the existing OpenAP perf function (fuel_kg, nox_kg per
    flight; None for unmapped aircraft; distance rounded to ``distance_round_nm``)
    plus ``fuel_phase_kg`` and ``species_kg`` ({name: {"LTO","CCD"}}) so that
    network_perf can aggregate every species and phase.  Wiring this into
    pipeline.py/cli.py is left to after NW-36 lands.
    """
    from fleet import BTS_TO_OPENAP
    cache: Dict[Tuple[str, float], Dict] = {}

    def perf(bts_code: str, distance_nm: float) -> Optional[Dict]:
        ac = BTS_TO_OPENAP.get(bts_code)
        if ac is None:
            return None
        d = round(distance_nm / distance_round_nm) * distance_round_nm
        key = (ac, d)
        if key not in cache:
            r = flight_species(ac, d, species=species, fuel_sulfur_ppm=fuel_sulfur_ppm,
                               s6_fraction=s6_fraction)
            fuel = r["fuel_kg"]
            entry = {
                "fuel_kg": fuel["LTO"] + fuel["CCD"],
                "fuel_phase_kg": dict(fuel),
                "species_kg": r["species_kg"],
            }
            if "NOx" in r["species_kg"]:
                nox = r["species_kg"]["NOx"]
                entry["nox_kg"] = nox["LTO"] + nox["CCD"]
            cache[key] = entry
        return cache[key]

    return perf


def species_rows(perf_result: Dict) -> list:
    """Flatten ``network_perf`` output into long-format rows
    ``(origin, dest, species, phase, kg)`` (``species='fuel'`` for fuel).
    Deterministic order (segments sorted).  Empty list if no species data."""
    rows = []
    for (o, d), seg in sorted(perf_result["segments"].items()):
        for ph in PHASES:
            if "fuel_phase_kg" in seg:
                rows.append((o, d, "fuel", ph, seg["fuel_phase_kg"][ph]))
        for sp, phases in sorted(seg.get("species_kg", {}).items()):
            for ph in PHASES:
                rows.append((o, d, sp, ph, phases[ph]))
    return rows
