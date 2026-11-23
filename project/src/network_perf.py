"""
network_perf.py — Network fuel and NOx from leg flows, real aircraft mix,
and an injected per-flight performance function.

Public API
----------
segment_loads(routes) -> dict[tuple[str,str], float]
    Aggregate passenger flows onto each directional leg of every route.
    Returns {(origin, dest): total_passengers_on_leg, ...}.

network_perf(routes, mix, perf, distance_fn, *, allow_missing=False,
             renormalise=False) -> dict
    Compute per-segment and total fuel (kg) and NOx (kg) from leg-level
    passenger flows, an aircraft mix, and a per-flight performance function.

Design decisions
----------------
Flight count (fluid, no ceiling)
    flights_on_segment = passenger_load / (seats_per_departure * load_factor)
    This is a continuous fluid approximation: fractional flights represent
    capacity equivalents. No ceiling (math.ceil) is applied. Rationale: the
    same fluid model is used in totals.py; the approach is consistent across
    the comparison pipeline.

Unmapped aircraft handling
    If perf(bts_code, distance_nm) returns None, that aircraft code is
    unmapped. Its departure share is *excluded* from the fuel sum and is
    reported per segment as 'unmapped_share' (float, 0..1). The network-
    level 'unmapped_share' is the departure-weighted mean across all segments
    (weights = _total_departures from each segment's mix entry).
    The remaining mapped shares are NOT renormalised by default (renormalise
    defaults to False). This means the computed fuel is less than it would
    be with 100% coverage, which is the honest representation of the gap.
    To renormalise: pass renormalise=True; the mapped shares are scaled to
    sum to 1.0 before computing fuel.

By-class breakdown (NW-37)
    Every departure is attributed to exactly one class in
    {'exact','proxy','fallback','unmapped'} via an optional ``classify(code)``
    callable (default: any code for which perf returns numbers is 'exact',
    perf -> None is 'unmapped').  result['by_class'][cls] holds the fluid
    flights, fuel_kg and nox_kg of that class, and the three always sum to the
    network totals (flights include the unmapped class, which has fuel = 0).
    If perf returns None the departures are 'unmapped' whatever classify says
    (they are counted, never dropped); if perf returns numbers for a code that
    classify calls 'unmapped' the call raises ValueError (inconsistent layers).

Ground emissions (NW-55)
    With ``ground=callable(bts_code, airport, kind) -> movement dict or None`` every
    flight of a mapped aircraft share also carries one DEPARTURE movement at the segment's
    origin and one ARRIVAL movement at its destination (taxi/idle + APU, ground_emissions.py,
    phase 'GND').  They are reported separately: per segment ('ground': {'dep','arr'}),
    per airport ('ground_by_airport') and in total ('total_ground').  Flight numbers (fuel_kg,
    nox_kg, LTO/CCD, flights, by_class) are NOT changed by it.  A mapped aircraft whose ground
    function returns None is an error (never a silent zero); unmapped shares carry no ground
    (their flights have no aircraft model), the same as their fuel.

Missing segments
    If a segment appears in routes but is absent from mix, the default
    behaviour is to raise ValueError naming all missing segments (a list is
    collected before raising so all are reported at once). If allow_missing=True,
    missing segments are instead recorded under result['missing_segments'] and
    their fuel contribution is left out (never a silent zero).

Degenerate mix data
    load_factor that is NaN or <= 0, or seats_per_departure <= 0, causes
    ValueError to be raised before any computation on that segment. These
    conditions produce infinite or meaningless flight counts.
"""
from __future__ import annotations

import math
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from networks import RouteFlow

# Type aliases
_Seg = Tuple[str, str]
_Mix = Dict[_Seg, Dict]
_PerfFn = Callable[[str, float], Optional[Dict]]
_DistFn = Callable[[str, str], float]
_ClassFn = Callable[[str], str]

CLASSES = ("exact", "proxy", "fallback", "unmapped")


def _default_classify(code: str) -> str:
    return "exact"


def _g_zero() -> Dict:
    return {"fuel_kg": 0.0, "species_kg": {},
            "taxi": {"fuel_kg": 0.0, "species_kg": {}}, "apu": {"fuel_kg": 0.0, "species_kg": {}}}


def _g_add(acc: Dict, mv: Dict, w: float) -> None:
    """acc += w x mv for fuel, species and the taxi / apu split (mv may lack the split)."""
    acc["fuel_kg"] += w * mv["fuel_kg"]
    for s_, v in mv["species_kg"].items():
        acc["species_kg"][s_] = acc["species_kg"].get(s_, 0.0) + w * v
    for part in ("taxi", "apu"):
        if part in mv:
            acc[part]["fuel_kg"] += w * mv[part]["fuel_kg"]
            for s_, v in mv[part]["species_kg"].items():
                acc[part]["species_kg"][s_] = acc[part]["species_kg"].get(s_, 0.0) + w * v


def segment_loads(routes: Iterable[RouteFlow]) -> Dict[_Seg, float]:
    """Aggregate passenger flows onto each directional leg of every route.

    For each RouteFlow, iterates over consecutive pairs of nodes in the route
    and adds the route's passengers to the corresponding directed segment.

    Parameters
    ----------
    routes:
        Iterable of RouteFlow records.

    Returns
    -------
    dict keyed by (origin, dest) tuples (str, str).
    Each value is the total passenger load on that directed segment,
    summed across all routes that traverse it.

    Notes
    -----
    An empty route list returns an empty dict.
    A RouteFlow with a 1-node route has no legs and contributes nothing.
    """
    loads: Dict[_Seg, float] = {}
    for rf in routes:
        path = rf.route
        for i in range(len(path) - 1):
            seg = (path[i], path[i + 1])
            loads[seg] = loads.get(seg, 0.0) + rf.passengers
    return loads


def network_perf(
    routes: Iterable[RouteFlow],
    mix: _Mix,
    perf: _PerfFn,
    distance_fn: _DistFn,
    *,
    allow_missing: bool = False,
    renormalise: bool = False,
    classify: Optional[_ClassFn] = None,
    ground: Optional[Callable[[str, str, str], Optional[Dict]]] = None,
) -> Dict:
    """Compute per-segment and network-level fuel and NOx from leg flows.

    Parameters
    ----------
    routes:
        Iterable of RouteFlow records.
    mix:
        Aircraft mix dict, shape as returned by fleet.aircraft_mix():
          {(origin, dest): {
            "shares": {bts_code: share, ...},   # departure-weighted; sum=1.0
            "seats_per_departure": float,
            "load_factor": float,
            "_total_departures": float,
          }, ...}
    perf:
        Callable (bts_code: str, distance_nm: float) -> dict or None.
        Return dict must have keys 'fuel_kg' and 'nox_kg' (per flight).
        Optionally (NW-40) also 'fuel_phase_kg' {"LTO","CCD"} and
        'species_kg' {species: {"LTO","CCD"}} (kg per flight); when present,
        every species/phase is aggregated exactly like fuel and NOx
        (flights x departure-share weighted, additive over segments).  All
        mapped aircraft on a segment must report the same species set
        (ValueError otherwise: a silent partial sum would understate it).
        Return None if the aircraft is unmapped; the share will be excluded
        from fuel and reported as unmapped_share.
    distance_fn:
        Callable (airport_a: str, airport_b: str) -> float (nautical miles).
    allow_missing:
        If False (default), raise ValueError listing all segments that appear
        in routes but are absent from mix. If True, record them in
        result['missing_segments'] and continue without computing their fuel.
    renormalise:
        If False (default), unmapped aircraft shares are excluded from fuel
        computation but the remaining mapped shares are NOT rescaled.
        If True, the mapped shares are normalised to sum to 1.0 before
        computing fuel, distributing the unmapped capacity to mapped aircraft.
    classify:
        Optional callable bts_code -> one of CLASSES, used only for the
        ``by_class`` breakdown (see module docstring).  Does not change fuel.
    ground:
        NW-55.  Optional callable (bts_code, airport, 'dep'|'arr') -> {'fuel_kg',
        'species_kg': {s: kg}, 'taxi': {...}, 'apu': {...}} per movement, or None for
        an aircraft with no model.  See the module docstring.

    Returns
    -------
    dict with keys:
        "segments": dict {(o,d): {
            "passengers": float,
            "flights": float,
            "fuel_kg": float,
            "nox_kg": float,
            "unmapped_share": float,  # 0..1; share of departures unmapped
            # present only if perf() returns them (NW-40):
            "fuel_phase_kg": {"LTO": float, "CCD": float},
            "species_kg": {species: {"LTO": float, "CCD": float}},
          }, ...}
        "total_fuel_kg": float
        "total_nox_kg": float
        "total_species_kg": {species: {"LTO": float, "CCD": float}}   # NW-40
        "total_fuel_phase_kg": {"LTO": float, "CCD": float}           # NW-40
        "total_flights": float
        "unmapped_share": float   # departure-weighted network average
        "by_class": {cls: {"flights", "fuel_kg", "nox_kg"} for cls in CLASSES}
        "missing_segments": list  # only present when allow_missing=True
        "missing_segment_passengers": float  # passengers on missing segments
        # only when ``ground`` is given (NW-55):
        "segments"[seg]["ground"]: {"dep": M, "arr": M} with M = {"fuel_kg", "species_kg",
            "taxi": {"fuel_kg","species_kg"}, "apu": {...}} summed over all flights of the segment
        "ground_by_airport": {airport: {"departures","arrivals","fuel_kg","species_kg","taxi","apu"}}
        "total_ground": {"fuel_kg","species_kg","taxi","apu"}  # = sum over airports = sum over segments

    Raises
    ------
    ValueError
        If mix data is degenerate (load_factor NaN/<=0, seats_per_departure<=0).
        If allow_missing=False and any segment in routes is absent from mix.
    """
    # ── Build segment loads ────────────────────────────────────────────────
    loads = segment_loads(routes)

    # ── Check for missing segments ─────────────────────────────────────────
    missing_segs: List[_Seg] = [seg for seg in loads if seg not in mix]
    if missing_segs:
        if not allow_missing:
            raise ValueError(
                f"Segment(s) present in routes but absent from mix: "
                f"{sorted(missing_segs)}.  "
                f"Pass allow_missing=True to record them and continue."
            )

    # ── Per-segment computation ────────────────────────────────────────────
    seg_results: Dict[_Seg, Dict] = {}
    total_fuel = 0.0
    total_nox = 0.0
    total_flights = 0.0
    total_species: Dict[str, Dict[str, float]] = {}
    total_fuel_phase: Dict[str, float] = {}
    # For departure-weighted unmapped_share at network level
    weighted_unmapped = 0.0
    total_dep_weight = 0.0
    classify_fn = classify if classify is not None else _default_classify
    by_class: Dict[str, Dict[str, float]] = {
        c: {"flights": 0.0, "fuel_kg": 0.0, "nox_kg": 0.0} for c in CLASSES
    }

    total_ground = _g_zero() if ground is not None else None
    by_airport: Dict[str, Dict] = {}

    for seg, pax_load in loads.items():
        if seg in missing_segs:
            # allow_missing=True path: skip fuel computation for this seg
            continue

        seg_data = mix[seg]
        spd: float = float(seg_data["seats_per_departure"])
        lf: float = float(seg_data["load_factor"])
        shares: Dict[str, float] = seg_data["shares"]
        dep_total: float = float(seg_data.get("_total_departures", 1.0))

        # ── Validate mix data ──────────────────────────────────────────────
        if math.isnan(lf):
            raise ValueError(
                f"Segment {seg}: load_factor is NaN; cannot compute flights. "
                "Check T-100 data for zero-seat rows on this segment."
            )
        if lf <= 0:
            raise ValueError(
                f"Segment {seg}: load_factor = {lf} <= 0; cannot compute flights."
            )
        if spd <= 0:
            raise ValueError(
                f"Segment {seg}: seats_per_departure = {spd} <= 0; "
                "cannot compute flights."
            )

        # ── Compute flights (fluid, no ceiling) ───────────────────────────
        # flights = passenger_load / (seats_per_departure * load_factor)
        flights: float = pax_load / (spd * lf)

        # ── Per-aircraft contributions ────────────────────────────────────
        dist_nm: float = distance_fn(seg[0], seg[1])

        seg_fuel = 0.0
        seg_nox = 0.0
        seg_unmapped = 0.0

        # Collect mapped shares (for renormalisation if requested)
        mapped_shares: Dict[str, float] = {}
        unmapped_share_total: float = 0.0
        code_class: Dict[str, str] = {}
        for bts_code, share in shares.items():
            p = perf(bts_code, dist_nm)
            if p is None:
                unmapped_share_total += share
                code_class[bts_code] = "unmapped"
            else:
                mapped_shares[bts_code] = share
                cls = classify_fn(bts_code)
                if cls not in CLASSES or cls == "unmapped":
                    raise ValueError(
                        f"Segment {seg}: perf returned numbers for code "
                        f"{bts_code!r} but classify() says {cls!r} "
                        f"(must be one of exact/proxy/fallback)."
                    )
                code_class[bts_code] = cls

        # Flights per class use the ORIGINAL (un-renormalised) shares so the
        # class flights always sum to the segment flights.
        for bts_code, share in shares.items():
            by_class[code_class[bts_code]]["flights"] += share * flights

        # Optionally renormalise mapped shares
        if renormalise and unmapped_share_total > 0.0:
            mapped_sum = sum(mapped_shares.values())
            if mapped_sum > 0.0:
                mapped_shares = {
                    code: s / mapped_sum
                    for code, s in mapped_shares.items()
                }

        # Compute fuel and NOx using (possibly renormalised) mapped shares
        seg_species: Dict[str, Dict[str, float]] = {}
        seg_fuel_phase: Dict[str, float] = {}
        species_sets = set()
        for bts_code, share in mapped_shares.items():
            p = perf(bts_code, dist_nm)
            assert p is not None  # guaranteed by mapped_shares construction
            seg_fuel += share * p["fuel_kg"]
            seg_nox += share * p["nox_kg"]
            by_class[code_class[bts_code]]["fuel_kg"] += share * p["fuel_kg"] * flights
            by_class[code_class[bts_code]]["nox_kg"] += share * p["nox_kg"] * flights
            # NW-40: optional per-species / per-phase masses
            sp_kg = p.get("species_kg")
            species_sets.add(frozenset(sp_kg) if sp_kg else frozenset())
            if sp_kg:
                for sp, phases in sp_kg.items():
                    acc = seg_species.setdefault(sp, {})
                    for ph, kg in phases.items():
                        acc[ph] = acc.get(ph, 0.0) + share * kg
            fp = p.get("fuel_phase_kg")
            if fp:
                for ph, kg in fp.items():
                    seg_fuel_phase[ph] = seg_fuel_phase.get(ph, 0.0) + share * kg
        if len(species_sets) > 1:
            raise ValueError(
                f"Segment {seg}: aircraft report inconsistent species sets "
                f"{sorted(sorted(x) for x in species_sets)}; every aircraft must "
                "report the same species."
            )

        seg_fuel *= flights
        seg_nox *= flights
        for acc in seg_species.values():
            for ph in acc:
                acc[ph] *= flights
        for ph in seg_fuel_phase:
            seg_fuel_phase[ph] *= flights
        seg_unmapped = unmapped_share_total

        seg_ground = None
        if ground is not None:
            seg_ground = {"dep": _g_zero(), "arr": _g_zero()}
            for bts_code, share in mapped_shares.items():
                for kind, airport in (("dep", seg[0]), ("arr", seg[1])):
                    mv = ground(bts_code, airport, kind)
                    if mv is None:
                        raise ValueError(
                            f"Segment {seg}: ground function returned None for mapped code "
                            f"{bts_code!r} at {airport}; ground emissions must not be silently zero.")
                    _g_add(seg_ground[kind], mv, share * flights)
            for kind, airport in (("dep", seg[0]), ("arr", seg[1])):
                a = by_airport.setdefault(airport, dict(_g_zero(), departures=0.0, arrivals=0.0))
                _g_add(a, seg_ground[kind], 1.0)
                a["departures" if kind == "dep" else "arrivals"] += flights
                _g_add(total_ground, seg_ground[kind], 1.0)

        seg_results[seg] = {
            "passengers": pax_load,
            "flights": flights,
            "fuel_kg": seg_fuel,
            "nox_kg": seg_nox,
            "unmapped_share": seg_unmapped,
        }
        if seg_species:
            seg_results[seg]["species_kg"] = seg_species
            for sp, acc in seg_species.items():
                tacc = total_species.setdefault(sp, {})
                for ph, kg in acc.items():
                    tacc[ph] = tacc.get(ph, 0.0) + kg
        if seg_fuel_phase:
            seg_results[seg]["fuel_phase_kg"] = seg_fuel_phase
            for ph, kg in seg_fuel_phase.items():
                total_fuel_phase[ph] = total_fuel_phase.get(ph, 0.0) + kg

        if seg_ground is not None:
            seg_results[seg]["ground"] = seg_ground

        total_fuel += seg_fuel
        total_nox += seg_nox
        total_flights += flights
        weighted_unmapped += seg_unmapped * dep_total
        total_dep_weight += dep_total

    # ── Network-level unmapped_share (departure-weighted) ─────────────────
    net_unmapped = (weighted_unmapped / total_dep_weight
                    if total_dep_weight > 0.0 else 0.0)

    result: Dict = {
        "segments": seg_results,
        "total_fuel_kg": total_fuel,
        "total_nox_kg": total_nox,
        "total_flights": total_flights,
        "unmapped_share": net_unmapped,
        "total_species_kg": total_species,
        "total_fuel_phase_kg": total_fuel_phase,
        "by_class": by_class,
    }

    if ground is not None:
        result["ground_by_airport"] = dict(sorted(by_airport.items()))
        result["total_ground"] = total_ground

    if allow_missing:
        result["missing_segments"] = missing_segs
        result["missing_segment_passengers"] = sum(loads[s] for s in missing_segs)

    return result
