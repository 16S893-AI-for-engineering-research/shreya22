"""
exposure.py — apply adjoint sensitivities to gridded emissions and
population-weight the result (NW-43; ADR 0003).

    delta C_r(cell) = sum_species sum_levels  E_s(level, cell) * S_{s,r}(level, cell)

with explicit units on every array, then

    pop_weighted_r = sum(pop * delta C_r) / sum(pop)        [units of C_r]
    exposure_r     = sum(pop * delta C_r)                   [person * units of C_r]

Linear in emissions by construction (the adjoint sensitivities are the local
linearisation around the base state, ADR 0003); no nonlinearity is added or
hidden here.

ASSUMPTIONS (flagged; NW-41 must confirm before results are used)
------------------------------------------------------------------
A1. The sensitivity array is the *raw* d(concentration)/d(emission) of the
    receptor-cell concentration to emission in the SAME cell (ADR 0006).  If
    the adjoint cost function is already population-weighted, population
    weighting here would double count and this step must be bypassed.
A2. How the real adjoint file maps onto a "receptor concentration" per
    emission cell (receptor definition, averaging period, aggregation over
    receptors) is NOT known yet (NW-41); the function takes an already
    receptor-resolved sensitivity array as input.
A3. Population is on the same grid (or regridded conservatively onto it);
    population outside the population dataset's coverage counts as zero.

Units
-----
Emissions: kg, g, t, Gg.  Sensitivity: <concentration unit> per <mass unit>
of the emitted species.  Responses: "O3" must be a mixing ratio (ppbv, pptv,
ppmv) and is reported in ppbv; "PM2.5" must be a mass concentration (ug/m3,
ng/m3, mg/m3) and is reported in ug/m3.  ppbv <-> ug/m3 is never converted.

Array layout: (lat, lon) or (level, lat, lon), emissions and the sensitivity
for a species must have identical shape; levels are summed.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from population import Grid, PopulationGrid, regrid_counts

MASS_TO_KG = {"kg": 1.0, "g": 1e-3, "t": 1e3, "Gg": 1e6}
RESPONSES = {
    # response -> (reporting unit, {accepted unit: factor to reporting unit})
    "O3": ("ppbv", {"ppbv": 1.0, "pptv": 1e-3, "ppmv": 1e3}),
    "PM2.5": ("ug/m3", {"ug/m3": 1.0, "ng/m3": 1e-3, "mg/m3": 1e3}),
}


class ExposureError(ValueError):
    """Invalid input to the exposure step (never silently coerced)."""


@dataclass(frozen=True)
class EmissionField:
    species: str
    values: np.ndarray        # (lat, lon) or (level, lat, lon)
    units: str                # mass per grid cell over the accounting period


@dataclass(frozen=True)
class Sensitivity:
    species: str              # emitted species this sensitivity applies to
    response: str             # "O3" or "PM2.5"
    values: np.ndarray        # same shape as the emission field
    conc_units: str           # e.g. "ppbv", "ug/m3"
    per_mass_units: str       # e.g. "kg": conc_units per per_mass_units emitted


@dataclass
class ExposureResult:
    delta_conc: dict          # response -> (lat, lon) array in `units`
    units: dict               # response -> reporting unit
    pop_weighted: dict        # response -> float, in `units`
    exposure: dict            # response -> float, person * `units`
    population_total: float   # persons on the grid
    population_on_grid: np.ndarray
    by_species: dict = field(default_factory=dict)   # (species, response) -> (lat, lon)


def _finite(name: str, a: np.ndarray) -> np.ndarray:
    a = np.asarray(a, dtype=float)
    if not np.all(np.isfinite(a)):
        raise ExposureError(f"{name} contains non-finite values; all inputs must be finite")
    return a


def _population_on(grid: Grid, pop: PopulationGrid) -> np.ndarray:
    counts = _finite("population", pop.counts)
    if (counts < 0).any():
        raise ExposureError("population counts must be non-negative")
    if counts.shape != (len(pop.lat_edges) - 1, len(pop.lon_edges) - 1):
        raise ExposureError("population counts shape does not match its edges")
    same = (np.array_equal(pop.lat_edges, grid.lat_edges)
            and np.array_equal(pop.lon_edges, grid.lon_edges))
    if same:
        out = counts
    else:
        out = regrid_counts(counts, pop.lat_edges, pop.lon_edges, grid.lat_edges, grid.lon_edges)
    if not out.sum() > 0:
        raise ExposureError("no population falls on the exposure grid (total population is zero)")
    return out


def apply_sensitivities(grid: Grid, emissions, sensitivities, population: PopulationGrid
                        ) -> ExposureResult:
    """Return delta concentration and population-weighted delta concentration.

    `emissions`: iterable of EmissionField (one per species, no duplicates).
    `sensitivities`: iterable of Sensitivity; every emitted species needs at
    least one.  Sensitivities for species with no emission field are ignored.
    """
    emissions, sensitivities = list(emissions), list(sensitivities)
    seen = set()
    for e in emissions:
        if e.species in seen:
            raise ExposureError(f"duplicate emission field for species {e.species!r}")
        seen.add(e.species)
    if not emissions:
        raise ExposureError("no emission fields given")
    pop_grid = _population_on(grid, population)

    by_pair: dict[tuple[str, str], Sensitivity] = {}
    for s in sensitivities:
        if s.response not in RESPONSES:
            raise ExposureError(f"unknown response {s.response!r}; expected one of {sorted(RESPONSES)}")
        key = (s.species, s.response)
        if key in by_pair:
            raise ExposureError(f"duplicate sensitivity for {key}")
        by_pair[key] = s

    delta: dict[str, np.ndarray] = {}
    by_species: dict[tuple[str, str], np.ndarray] = {}
    for e in emissions:
        if e.units not in MASS_TO_KG:
            raise ExposureError(f"unknown emission unit {e.units!r}; expected one of {sorted(MASS_TO_KG)}")
        ev = _finite(f"emission[{e.species}]", e.values)
        if ev.ndim not in (2, 3) or ev.shape[-2:] != grid.shape:
            raise ExposureError(f"emission[{e.species}] shape {ev.shape} does not match grid {grid.shape} "
                                "(expected (lat, lon) or (level, lat, lon))")
        pairs = [k for k in by_pair if k[0] == e.species]
        if not pairs:
            raise ExposureError(f"no sensitivity supplied for emitted species {e.species!r}")
        for key in pairs:
            s = by_pair[key]
            unit_out, accepted = RESPONSES[s.response]
            if s.conc_units not in accepted:
                raise ExposureError(f"unit {s.conc_units!r} is not a valid concentration unit for "
                                    f"{s.response} (expected one of {sorted(accepted)}); "
                                    "mixing ratio <-> mass concentration is never converted silently")
            if s.per_mass_units not in MASS_TO_KG:
                raise ExposureError(f"unknown per-mass unit {s.per_mass_units!r} for sensitivity {key}; "
                                    f"expected one of {sorted(MASS_TO_KG)}")
            sv = _finite(f"sensitivity[{key}]", s.values)
            if sv.shape != ev.shape:
                raise ExposureError(f"shape mismatch for {key}: emission {ev.shape} vs sensitivity {sv.shape}")
            # E [mass unit] -> kg;  S [conc/per_mass] -> reporting-unit per kg
            e_kg = ev * MASS_TO_KG[e.units]
            s_per_kg = sv * accepted[s.conc_units] / MASS_TO_KG[s.per_mass_units]
            contrib = (e_kg * s_per_kg)
            if contrib.ndim == 3:
                contrib = contrib.sum(axis=0)
            by_species[key] = contrib
            delta[s.response] = delta.get(s.response, 0.0) + contrib

    pop_total = float(pop_grid.sum())
    units = {r: RESPONSES[r][0] for r in delta}
    exposure = {r: float((pop_grid * d).sum()) for r, d in delta.items()}
    pop_weighted = {r: x / pop_total for r, x in exposure.items()}
    return ExposureResult(delta_conc=delta, units=units, pop_weighted=pop_weighted,
                          exposure=exposure, population_total=pop_total,
                          population_on_grid=pop_grid, by_species=by_species)
