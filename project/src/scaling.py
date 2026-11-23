"""
scaling.py — accounting helpers for the national (all-US-airport) run (NW-36).

Nothing here changes the model.  Every helper either removes inputs that the
model cannot process or measures a coverage gap; each returns a report so the
removal/gap is counted and written to ``coverage.json`` instead of being
dropped silently.

split_by_coordinates(demand, coords) -> (kept, report)
    OD pairs with an endpoint lacking airport coordinates cannot be routed
    (distances are great-circle).  They are excluded and reported:
    airports, OD pairs, passengers, and a per-airport breakdown.
    Identity: input == kept + excluded (OD pairs and passengers).

drop_degenerate_segments(mix) -> (clean_mix, report)
    T-100 segments whose passenger load factor is NaN or <= 0 (e.g. ferry /
    positioning flights with zero passengers) or whose seats per departure is
    <= 0 cannot define a flight count; network_perf rejects them.  Dropping
    them from the mix means they are NOT an "observed" nonstop service.  They
    are listed by name with their departures.

fleet_coverage(demand, mix) -> report
    Demand airports that have no T-100 passenger segment at all ("no fleet
    data"), and the OD pairs / passengers touching them.

leg_coverage(routes, mix) -> report
    Share of passenger-legs that traverse a segment absent from the mix
    (those legs contribute no fuel; network_perf lists them as missing).
"""
from __future__ import annotations

import math
from typing import Dict, Iterable, List, Mapping, Sequence, Set, Tuple

from networks import ODDemand, RouteFlow


def split_by_coordinates(
    demand: Sequence[ODDemand],
    coords: Mapping[str, Tuple[float, float]],
) -> Tuple[List[ODDemand], Dict]:
    kept: List[ODDemand] = []
    by_airport: Dict[str, Dict[str, float]] = {}
    unknown: Set[str] = set()
    input_pax = 0.0
    kept_pax = 0.0
    excluded_pax = 0.0
    excluded_n = 0
    for rec in demand:
        input_pax += rec.passengers
        missing = [a for a in (rec.origin, rec.destination) if a not in coords]
        if not missing:
            kept.append(rec)
            kept_pax += rec.passengers
            continue
        excluded_n += 1
        excluded_pax += rec.passengers
        for a in set(missing):
            unknown.add(a)
            e = by_airport.setdefault(a, {"od_pairs": 0, "passengers": 0.0})
            e["od_pairs"] += 1
            e["passengers"] += rec.passengers
    report = {
        "airports_without_coordinates": sorted(unknown),
        "by_airport": {a: by_airport[a] for a in sorted(by_airport)},
        "input_od_pairs": len(demand),
        "input_passengers": input_pax,
        "kept_od_pairs": len(kept),
        "kept_passengers": kept_pax,
        "excluded_od_pairs": excluded_n,
        "excluded_passengers": excluded_pax,
    }
    return kept, report


def _is_degenerate(entry: Mapping) -> bool:
    lf = float(entry["load_factor"])
    spd = float(entry["seats_per_departure"])
    return math.isnan(lf) or lf <= 0 or spd <= 0


def drop_degenerate_segments(mix: Mapping[Tuple[str, str], Dict]) -> Tuple[Dict, Dict]:
    clean: Dict[Tuple[str, str], Dict] = {}
    bad: List[Tuple[str, str]] = []
    bad_deps = 0.0
    total_deps = 0.0
    for seg, entry in mix.items():
        total_deps += float(entry.get("_total_departures", 0.0))
        if _is_degenerate(entry):
            bad.append(seg)
            bad_deps += float(entry.get("_total_departures", 0.0))
        else:
            clean[seg] = entry
    bad.sort()
    report = {
        "degenerate_segment_count": len(bad),
        "degenerate_departures": bad_deps,
        "degenerate_departure_share": (bad_deps / total_deps) if total_deps > 0 else 0.0,
        "segments_before": len(mix),
        "segments_after": len(clean),
        "degenerate_segments": [list(s) for s in bad],
    }
    return clean, report


def fleet_coverage(demand: Iterable[ODDemand], mix: Mapping[Tuple[str, str], Dict]) -> Dict:
    served: Set[str] = set()
    for o, d in mix:
        served.add(o)
        served.add(d)
    demand_airports: Set[str] = set()
    touching_n = 0
    touching_pax = 0.0
    total_pax = 0.0
    n = 0
    for rec in demand:
        n += 1
        total_pax += rec.passengers
        demand_airports.add(rec.origin)
        demand_airports.add(rec.destination)
        if rec.origin not in served or rec.destination not in served:
            touching_n += 1
            touching_pax += rec.passengers
    no_fleet = sorted(demand_airports - served)
    return {
        "demand_airports": len(demand_airports),
        "airports_with_fleet_data": len(demand_airports & served),
        "airports_without_fleet_data": no_fleet,
        "od_pairs": n,
        "od_pairs_touching_no_fleet_airports": touching_n,
        "passengers_total": total_pax,
        "passengers_touching_no_fleet_airports": touching_pax,
    }


def leg_coverage(routes: Iterable[RouteFlow], mix: Mapping[Tuple[str, str], Dict]) -> Dict:
    loads: Dict[Tuple[str, str], float] = {}
    for rf in routes:
        p = rf.route
        for i in range(len(p) - 1):
            seg = (p[i], p[i + 1])
            loads[seg] = loads.get(seg, 0.0) + rf.passengers
    total = sum(loads.values())
    missing = sum(v for s, v in loads.items() if s not in mix)
    return {
        "segments_total": len(loads),
        "segments_missing": sum(1 for s in loads if s not in mix),
        "passenger_legs_total": total,
        "passenger_legs_on_missing_segments": missing,
        "missing_leg_share": (missing / total) if total > 0 else 0.0,
    }


def needed_perf_pairs(
    routes: Iterable[RouteFlow],
    mix: Mapping[Tuple[str, str], Dict],
    distance_fn,
) -> List[Tuple[str, float]]:
    """Distinct ``(bts_code, distance_nm)`` pairs ``network_perf`` will request.

    Mirrors network_perf: one request per aircraft share on every routed
    segment that is present in *mix* (segments absent from the mix are skipped
    there too).  Used to pre-compute the OpenAP evaluations in parallel.
    """
    segs: Set[Tuple[str, str]] = set()
    for rf in routes:
        p = rf.route
        for i in range(len(p) - 1):
            segs.add((p[i], p[i + 1]))
    pairs: Set[Tuple[str, float]] = set()
    for seg in segs:
        entry = mix.get(seg)
        if entry is None:
            continue
        d = distance_fn(seg[0], seg[1])
        for code in entry["shares"]:
            pairs.add((code, d))
    return sorted(pairs)
