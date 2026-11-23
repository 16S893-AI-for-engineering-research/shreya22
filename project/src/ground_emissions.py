"""
ground_emissions.py - taxi/idle and APU emissions per aircraft movement (NW-55, ADR 0012).

ADR 0012 puts taxi, idle and APU emissions in scope: OpenAP trajectories start at
brake release, so HC, CO and nvPM at the airport (where hub concentration matters most)
were understated.  Ground emissions are a SEPARATE phase, ``GND``, next to the
flight phases LTO and CCD; the flight-phase numbers are not touched.

Movement = one departure (at the origin) or one arrival (at the destination) of one
aircraft.  Per movement:

Taxi / idle
    fuel  = taxi_engine_fraction x n_eng x ff_idle x t_taxi
    mass  = every registered species at the idle certification point (the registry
            rate function evaluated at the idle fuel flow at sea level, so NOx/HC/CO/nvPM
            are the EEDB idle emission indices and SO2/SO4 follow from the fuel-sulfur
            assumption), integrated over t_taxi.
    ff_idle, EIs : ICAO EEDB v32B (data/eedb_engine_ei.csv, the 7 % thrust "Idle"/taxi mode of
            the ICAO reference LTO cycle, Doc 9889 Table 3-A1-1).
    t_taxi : airport-specific mean TaxiOut (departures) / TaxiIn (arrivals) from the BTS On-Time
            Performance database, Q1 2019 (data/taxi_times_2019Q1.csv, built by
            scripts/build_taxi_times.py; Doc 9889 App. 1 to Ch. 3 para 6.24 "option A", measured
            airport taxi times) for airports with >= ``min_taxi_obs`` observations; otherwise the
            ICAO default (Doc 9889 Table 3-A1-1: taxi and ground idle 26 min = 19.0 out + 7.0 in).
    BTS TaxiOut is gate-to-wheels-off (includes pushback, queueing); TaxiIn is wheels-on-to-gate.
    The ICAO cycle assumes all engines at idle; ``taxi_engine_fraction`` < 1 models
    single-engine taxi (Doc 9889 para 3.2 and Section 6 mention it); default 1.0.

APU (per turnaround, split into the departure side and the arrival side)
    Doc 9889 Appendix 1 to Chapter 3, Section 7, "advanced approach":
    kg/h per aircraft group and mode (Tables 3-A1-6 fuel, -7 NOx, -8 HC, -9 CO, -10 tPMmass;
    data/apu_doc9889.csv, built and PDF-verified by scripts/build_apu_table.py), times at load
    from Table 3-A1-5 (two-engine / four-engine aircraft):
        departure : start-up (no load) 3 min + pre-departure normal running (3.6 / 5.3 min)
                    + main-engine start (35 s / 140 s, high load)
        arrival   : disembarkation and shutdown, normal running, 15 min (default)
    Group by seats (table headers): <100, 100-199, 200-299, >=300; groups of 100-199 and
    >=300 seats have 'newer' and 'older' variants: ``apu_vintage`` 'mean' (default) averages
    the two, or choose 'newer' / 'older'.  Seats = midpoint of OpenAP's pax low/high.
    SO2/SO4 from APU fuel and the fuel-sulfur assumption.  nvPM := the table's total
    particulate mass (tPMmass) x ``apu_nvpm_fraction`` (default 1.0): tPMmass includes volatile
    material, so this is an UPPER bound for nvPM and slightly double counts sulfate.

Assumptions / limits (all are parameters or flagged; none is an ADR)
    * the APU burns for the Table 3-A1-5 times at every airport (no gate-power electrification,
      Doc 9889's no-gate-power case is the default 15 min; it is an upper-ish bound);
    * aircraft with 3 engines (MD-11) use the four-engine times;
    * ``no_apu_models`` (default: the c550 light jet) have no APU; turboprops and pistons that
      the fleet table maps onto regional-jet models DO get a regional-jet APU (an over-estimate);
    * the APU groups are not aircraft-specific (Doc 9889: manufacturer data are proprietary);
    * ground emissions sit at the airport coordinates at the surface (no spatial spread);
    * the hub effect is only through the number of movements, not through queueing differences
      beyond what BTS mean taxi times already contain.

Public API: GroundParams, GroundModel, GroundPerf, apu_groups, load_taxi_table, load_apu_table.
"""
from __future__ import annotations

import csv
import hashlib
import math
import pathlib
import warnings
from dataclasses import dataclass, asdict, field
from typing import Callable, Dict, Iterable, Mapping, Optional, Tuple

GND = "GND"                       # the phase name
KINDS = ("dep", "arr")
_DATA = pathlib.Path(__file__).resolve().parent.parent / "data"
TAXI_TABLE_PATH = _DATA / "taxi_times_2019Q1.csv"
APU_TABLE_PATH = _DATA / "apu_doc9889.csv"

#: APU species the Doc 9889 tables cover, and the table column behind each.
_APU_COLUMN = {"NOx": "nox_kg_h", "HC": "hc_kg_h", "CO": "co_kg_h", "nvPM": "tpm_kg_h"}
_SULFUR = ("SO2", "SO4")
_VINTAGES = ("mean", "newer", "older")
_TAXI_SOURCES = ("bts", "icao")


def _nonneg(name: str, v) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
        raise ValueError(f"{name} must be finite and >= 0, got {v!r}")
    return float(v)


@dataclass(frozen=True)
class GroundParams:
    """Every field is a sensitivity knob (NW-46)."""

    taxi_source: str = "bts"                 # 'bts' (airport-specific where enough data) | 'icao'
    min_taxi_obs: int = 30                   # observations needed to trust an airport's mean
    taxi_out_default_min: float = 19.0       # ICAO Doc 9889 Table 3-A1-1
    taxi_in_default_min: float = 7.0
    taxi_engine_fraction: float = 1.0        # share of engines running during taxi
    apu: bool = True
    apu_vintage: str = "mean"
    apu_startup_min: float = 3.0             # Table 3-A1-5
    apu_predep_min_2eng: float = 3.6
    apu_predep_min_4eng: float = 5.3
    apu_mes_s_2eng: float = 35.0
    apu_mes_s_4eng: float = 140.0
    apu_postarrival_min: float = 15.0
    apu_nvpm_fraction: float = 1.0
    no_apu_models: Tuple[str, ...] = ("c550",)
    fuel_sulfur_ppm: float = 600.0           # ADR 0012
    s6_fraction: float = 0.02

    def __post_init__(self) -> None:
        if self.taxi_source not in _TAXI_SOURCES:
            raise ValueError(f"taxi_source must be one of {_TAXI_SOURCES}, got {self.taxi_source!r}")
        if self.apu_vintage not in _VINTAGES:
            raise ValueError(f"apu_vintage must be one of {_VINTAGES}, got {self.apu_vintage!r}")
        if isinstance(self.min_taxi_obs, bool) or not isinstance(self.min_taxi_obs, int) or self.min_taxi_obs < 0:
            raise ValueError(f"min_taxi_obs must be an int >= 0, got {self.min_taxi_obs!r}")
        for f in ("taxi_out_default_min", "taxi_in_default_min", "apu_startup_min", "apu_predep_min_2eng",
                  "apu_predep_min_4eng", "apu_mes_s_2eng", "apu_mes_s_4eng", "apu_postarrival_min",
                  "fuel_sulfur_ppm"):
            _nonneg(f, getattr(self, f))
        for f in ("taxi_engine_fraction", "apu_nvpm_fraction", "s6_fraction"):
            v = _nonneg(f, getattr(self, f))
            if v > 1.0:
                raise ValueError(f"{f} must be in [0, 1], got {v!r}")
        if not isinstance(self.apu, bool):
            raise ValueError(f"apu must be a bool, got {self.apu!r}")
        object.__setattr__(self, "no_apu_models", tuple(str(m).lower() for m in self.no_apu_models))

    def as_dict(self) -> Dict:
        d = asdict(self)
        d["no_apu_models"] = list(self.no_apu_models)
        return d


# ── data ─────────────────────────────────────────────────────────────────────────────────
def load_taxi_table(path=None) -> Dict[str, Tuple[int, Optional[float], int, Optional[float]]]:
    """{airport: (n_taxi_out, mean_taxi_out_min, n_taxi_in, mean_taxi_in_min)}."""
    out: Dict[str, Tuple] = {}
    with open(path or TAXI_TABLE_PATH, newline="") as fh:
        for r in csv.DictReader(fh):
            out[r["airport"]] = (int(r["n_taxi_out"]),
                                 float(r["mean_taxi_out_min"]) if r["mean_taxi_out_min"] else None,
                                 int(r["n_taxi_in"]),
                                 float(r["mean_taxi_in_min"]) if r["mean_taxi_in_min"] else None)
    return out


def load_apu_table(path=None) -> Dict[Tuple[str, str], Dict[str, float]]:
    """{(group, mode): {fuel_kg_h, nox_kg_h, hc_kg_h, co_kg_h, tpm_kg_h}} from Doc 9889."""
    with open(path or APU_TABLE_PATH, newline="") as fh:
        return {(r["group"], r["mode"]): {k: float(v) for k, v in r.items() if k.endswith("_kg_h")}
                for r in csv.DictReader(fh)}


def file_sha256(path) -> str:
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def apu_groups(seats: float, vintage: str = "mean") -> Dict[str, float]:
    """Doc 9889 APU group(s) and weights for an aircraft with ``seats`` seats (Table 3-A1-6 headers)."""
    if vintage not in _VINTAGES:
        raise ValueError(f"apu_vintage must be one of {_VINTAGES}, got {vintage!r}")
    if not (isinstance(seats, (int, float)) and math.isfinite(seats) and seats > 0):
        raise ValueError(f"seats must be finite and > 0, got {seats!r}")
    if seats < 100:
        return {"regional_lt100": 1.0}
    if seats < 200:
        base = "narrow_100_200"
    elif seats < 300:
        return {"mid_200_300": 1.0}
    else:
        base = "large_ge300"
    if vintage == "mean":
        return {f"{base}_newer": 0.5, f"{base}_older": 0.5}
    return {f"{base}_{vintage}": 1.0}


# ── default aircraft data (OpenAP + EEDB) ───────────────────────────────────────────────
def _openap_seats(model: str) -> float:
    from openap import prop
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        pax = prop.aircraft(model.lower(), use_synonym=True)["pax"]
    return 0.5 * (float(pax["low"]) + float(pax["high"]))


def _make_default_idle(species: Tuple[str, ...], params: GroundParams) -> Callable[[str], Tuple[int, Dict]]:
    """idle_fn(model) -> (n_engines, {'fuel': kg/s, <species>: kg/s}) at the EEDB idle point.

    The species rate functions of flight_emissions.SPECIES are evaluated (via integrate_species)
    for one second at sea level with the total idle fuel flow, so ground emissions use exactly the
    emission indices of the flight phases, and every registered species is covered."""
    cache: Dict[str, Tuple[int, Dict]] = {}

    def idle(model: str):
        key = model.lower()
        if key not in cache:
            import numpy as np
            import flight_emissions as fe
            from openap.emission import Emission
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                n = int(Emission(key, use_synonym=True).n_eng)
            rec = fe.engine_record_for(key)
            ff = n * rec.ff_kg_s[3]                      # EEDB idle (7 % thrust), all engines
            r = fe.integrate_species(
                key, np.array([0.0, 1.0]), np.array([1.0, 1.0]), np.array([0.0, 0.0]),
                np.array([ff, ff]), species=species,
                fuel_sulfur_ppm=params.fuel_sulfur_ppm, s6_fraction=params.s6_fraction)
            rates = {"fuel": r["fuel_kg"]["LTO"]}
            rates.update({s: r["species_kg"][s]["LTO"] for s in species})
            cache[key] = (n, rates)
        return cache[key]
    return idle


# ── the model ────────────────────────────────────────────────────────────────────────────
def _zero(species: Iterable[str]) -> Dict:
    return {"fuel_kg": 0.0, "species_kg": {s: 0.0 for s in species}}


def _add(a: Dict, b: Dict, w: float = 1.0) -> None:
    a["fuel_kg"] += w * b["fuel_kg"]
    for s, v in b["species_kg"].items():
        a["species_kg"][s] += w * v


class GroundModel:
    """taxi / APU emissions of one movement.  Dependencies (``seats_fn``, ``idle_fn``) are
    injectable so the arithmetic is tested against hand values."""

    def __init__(
        self,
        species: Iterable[str],
        params: Optional[GroundParams] = None,
        *,
        taxi_table: Optional[Mapping] = None,
        apu_table: Optional[Mapping] = None,
        seats_fn: Optional[Callable[[str], float]] = None,
        idle_fn: Optional[Callable[[str], Tuple[int, Dict]]] = None,
    ) -> None:
        self.species = tuple(species)
        self.params = params or GroundParams()
        self.taxi_table = load_taxi_table() if taxi_table is None else dict(taxi_table)
        self.apu_table = load_apu_table() if apu_table is None else dict(apu_table)
        self._seats = seats_fn or _openap_seats
        self._idle = idle_fn or _make_default_idle(self.species, self.params)
        if self.params.apu:
            bad = [s for s in self.species if s not in _APU_COLUMN and s not in _SULFUR]
            if bad:
                raise ValueError(
                    f"no APU emission rule for species {bad}: Doc 9889 gives APU rates for "
                    f"{sorted(_APU_COLUMN)} only (SO2/SO4 follow from fuel sulfur); add a rule in "
                    "ground_emissions or run with apu=False")

    # -- taxi ----------------------------------------------------------------------------
    def taxi_minutes(self, airport: str, kind: str) -> Tuple[float, str]:
        """(minutes, source) with source 'bts_otp' or 'icao_default'."""
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}, got {kind!r}")
        p = self.params
        default = p.taxi_out_default_min if kind == "dep" else p.taxi_in_default_min
        if p.taxi_source == "icao":
            return default, "icao_default"
        row = self.taxi_table.get(airport)
        if row is None:
            return default, "icao_default"
        n, mean = (row[0], row[1]) if kind == "dep" else (row[2], row[3])
        if mean is None or n < max(p.min_taxi_obs, 1):
            return default, "icao_default"
        return float(mean), "bts_otp"

    def taxi(self, model: str, airport: str, kind: str) -> Dict:
        minutes, _ = self.taxi_minutes(airport, kind)
        n, rates = self._idle(model)
        sec = minutes * 60.0 * self.params.taxi_engine_fraction
        out = _zero(self.species)
        out["fuel_kg"] = rates["fuel"] * sec
        for s in self.species:
            out["species_kg"][s] = rates[s] * sec
        return out

    # -- APU -----------------------------------------------------------------------------
    def _apu_times_h(self, n_eng: int, kind: str) -> Dict[str, float]:
        p = self.params
        if kind == "arr":
            return {"normal": p.apu_postarrival_min / 60.0}
        four = n_eng >= 3
        return {"startup": p.apu_startup_min / 60.0,
                "normal": (p.apu_predep_min_4eng if four else p.apu_predep_min_2eng) / 60.0,
                "high": (p.apu_mes_s_4eng if four else p.apu_mes_s_2eng) / 3600.0}

    def apu(self, model: str, kind: str) -> Dict:
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}, got {kind!r}")
        out = _zero(self.species)
        if not self.params.apu or model.lower() in self.params.no_apu_models:
            return out
        n_eng, _ = self._idle(model)
        times = self._apu_times_h(n_eng, kind)
        seats = self._seats(model)
        sulfur = None
        for group, w in apu_groups(seats, self.params.apu_vintage).items():
            fuel = sum(self.apu_table[(group, m)]["fuel_kg_h"] * t for m, t in times.items())
            out["fuel_kg"] += w * fuel
            for s in self.species:
                if s in _APU_COLUMN:
                    col = _APU_COLUMN[s]
                    kg = sum(self.apu_table[(group, m)][col] * t for m, t in times.items())
                    if s == "nvPM":
                        kg *= self.params.apu_nvpm_fraction
                    out["species_kg"][s] += w * kg
        if any(s in _SULFUR for s in self.species):
            import eedb
            sulfur = eedb.sulfur_eis_g_per_kg(self.params.fuel_sulfur_ppm, self.params.s6_fraction)
            for s in self.species:
                if s in _SULFUR:
                    out["species_kg"][s] = out["fuel_kg"] * sulfur[s] / 1000.0
        return out

    def movement(self, model: str, airport: str, kind: str) -> Dict:
        """taxi + APU of one departure ('dep') or arrival ('arr') of ``model`` at ``airport``.

        Returns {'fuel_kg', 'species_kg', 'taxi': {...}, 'apu': {...}} (taxi/apu have the same shape)."""
        t, a = self.taxi(model, airport, kind), self.apu(model, kind)
        tot = _zero(self.species)
        _add(tot, t)
        _add(tot, a)
        tot["taxi"], tot["apu"] = t, a
        return tot


class GroundPerf:
    """Callable ``ground(bts_code, airport, kind)`` for network_perf: resolves the BTS code to an OpenAP
    model like the flight perf function (fleet.openap_code(code, treatment)); None for unmapped codes.
    Results are memoised per (model, airport, kind)."""

    def __init__(self, species: Iterable[str], params: Optional[GroundParams] = None, *,
                 treatment: str = "size_class", model: Optional[GroundModel] = None) -> None:
        self.model = model or GroundModel(species, params)
        self.species = self.model.species
        self.params = self.model.params
        self.treatment = treatment
        self._cache: Dict[Tuple[str, str, str], Dict] = {}

    def __call__(self, bts_code: str, airport: str, kind: str) -> Optional[Dict]:
        from fleet import openap_code
        ac = openap_code(bts_code, self.treatment)
        if ac is None:
            return None
        key = (ac, airport, kind)
        if key not in self._cache:
            self._cache[key] = self.model.movement(ac, airport, kind)
        return self._cache[key]

    def config(self) -> Dict:
        """Parameters and input-file provenance for manifest.json."""
        return {
            "params": self.params.as_dict(),
            "species": list(self.species),
            "taxi_times": {"path": "data/taxi_times_2019Q1.csv",
                           "sha256": file_sha256(TAXI_TABLE_PATH) if TAXI_TABLE_PATH.exists() else None,
                           "source": "BTS On-Time Performance (Reporting Carrier) TaxiOut/TaxiIn, 2019 Q1; "
                                     "see data/taxi_times_2019Q1.sources.json for input sha256"},
            "apu_table": {"path": "data/apu_doc9889.csv",
                          "sha256": file_sha256(APU_TABLE_PATH) if APU_TABLE_PATH.exists() else None,
                          "source": "ICAO Doc 9889 Airport Air Quality Manual, 2nd ed. (2020), App. 1 to Ch. 3, "
                                    "Tables 3-A1-5 (time at load), 3-A1-6..3-A1-10 (rates)"},
            "taxi_default_source": "ICAO Doc 9889 Table 3-A1-1: taxi and ground idle 26 min = 19.0 out + 7.0 in",
            "idle_emission_source": "ICAO EEDB v32B idle (7 % thrust) fuel flow and EIs via the species registry",
        }

    def taxi_minutes(self, airport: str, kind: str) -> Tuple[float, str]:
        return self.model.taxi_minutes(airport, kind)
