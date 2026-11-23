"""
lf_guard.py - guard flight counts against degenerate T-100 load factors (NW-57).

Problem.  network_perf flies  flights = passengers / (seats_per_departure x LF)
with the segment's OBSERVED T-100 load factor.  Tiny-sample segments have an LF
near zero (TTN->PHL, 27Q, 2019 Q1: 5 departures, 62 seats, 2 passengers, LF
0.032) and the demand routed onto them is not what was observed: 82,240 hub-and-
spoke passengers then need 205,600 departures (2.8e8 kg fuel).  Some segments
also have a tiny seats-per-departure (freight/ferry rows with a few seats).  In
the national Q1 run 95 hub-and-spoke and 335 P2P segments exceeded 0.2 flights
per passenger, about 8 % of fuel in each structure.

Rule (a modelling choice, no ADR: PROPOSED, reversible with lf_floor=0 and
min_seats_per_departure=0; both are sensitivity parameters for NW-46):

    effective LF    = max(observed LF, lf_floor)                 default 0.5
    effective seats = max(observed seats/departure, min_seats)   default 10

Rerouted demand on a segment far beyond its observed traffic should not inherit
the observed LF; a floor says "a flight that is flown for this demand is at
least half full".  0.5 is not a measurement: it is below the national mean T-100
LF (~0.8) and above the 5th-percentile segments, so it only touches degenerate
segments (the share touched is reported per run).  The seats floor (10 = the
smallest scheduled commercial type, 9-seat Cessna 208 class) is needed because an
LF floor alone cannot bound flights per passenger when the observed average
aircraft has 1-6 seats; it is a second proposal, flagged for review.

Stated bound.  For every segment, by construction,

    flights per passenger = 1 / (seats x LF) <= B = 1 / (lf_floor x min_seats)

(0.2 with the defaults).  The pipeline reports the realised maximum.  The floor
only RAISES the denominator, so it can only lower flights and fuel; it leaves
shares and _total_departures (the unmapped-share weights) untouched.

Public API: validate_params, floor_mix, guard_report, flights_per_passenger_bound.
"""
from __future__ import annotations

import math
from typing import Dict, Iterable, Mapping, Tuple

DEFAULT_LF_FLOOR = 0.5
DEFAULT_MIN_SEATS = 10.0

_Seg = Tuple[str, str]


def validate_params(lf_floor: float, min_seats: float) -> None:
    if not (isinstance(lf_floor, (int, float)) and math.isfinite(lf_floor) and 0.0 <= lf_floor <= 1.0):
        raise ValueError(f"lf_floor must be finite and in [0, 1], got {lf_floor!r}")
    if not (isinstance(min_seats, (int, float)) and math.isfinite(min_seats) and min_seats >= 0.0):
        raise ValueError(f"min_seats_per_departure must be finite and >= 0, got {min_seats!r}")


def flights_per_passenger_bound(lf_floor: float, min_seats: float) -> float:
    """B = 1 / (lf_floor x min_seats); infinite when either is 0 (guard off)."""
    prod = lf_floor * min_seats
    return math.inf if prod <= 0.0 else 1.0 / prod


def floor_mix(mix: Mapping[_Seg, Dict], *, lf_floor: float = DEFAULT_LF_FLOOR,
              min_seats: float = DEFAULT_MIN_SEATS) -> Tuple[Dict[_Seg, Dict], Dict]:
    """Return (mix with floored load factor / seats per departure, parameter report).

    Entries at or above both floors are returned unchanged (same object); the
    input mapping and its entries are never modified.
    """
    validate_params(lf_floor, min_seats)
    out: Dict[_Seg, Dict] = {}
    n_lf = n_seats = 0
    for seg, e in mix.items():
        lf = float(e["load_factor"])
        spd = float(e["seats_per_departure"])
        new_lf, new_spd = max(lf, lf_floor), max(spd, min_seats)
        if new_lf != lf or new_spd != spd:
            ne = dict(e)
            ne["load_factor"], ne["seats_per_departure"] = new_lf, new_spd
            out[seg] = ne
            n_lf += new_lf != lf
            n_seats += new_spd != spd
        else:
            out[seg] = e
    return out, {
        "lf_floor": float(lf_floor),
        "min_seats_per_departure": float(min_seats),
        "bound_flights_per_passenger": flights_per_passenger_bound(lf_floor, min_seats),
        "segments_lf_floored": n_lf,
        "segments_seats_floored": n_seats,
    }


def floored_segments(mix: Mapping[_Seg, Dict], *, lf_floor: float, min_seats: float):
    """(segments whose observed LF is below lf_floor, segments whose observed seats/dep is below min_seats)."""
    return (frozenset(s for s, e in mix.items() if float(e["load_factor"]) < lf_floor),
            frozenset(s for s, e in mix.items() if float(e["seats_per_departure"]) < min_seats))


def guard_report(routes: Iterable, before: Mapping[_Seg, Dict], after: Mapping[_Seg, Dict],
                 params: Mapping, *, observed_lf_floored: Iterable[_Seg] = (),
                 observed_seats_floored: Iterable[_Seg] = ()) -> Dict:
    """What the guard did on the ROUTED legs of one structure (counted, never silent).

    ``before``/``after`` are the mixes without / with the floors; legs absent from
    ``after`` (unpriced) carry no flights and are skipped.  A mix that was already
    floored before it was handed to the P2P rule / leg filler (so those see the
    effective payload) is flagged through ``observed_*_floored`` (floored_segments
    of the observed T-100 mix).
    """
    obs_lf, obs_st = frozenset(observed_lf_floored), frozenset(observed_seats_floored)
    loads: Dict[_Seg, float] = {}
    for rf in routes:
        p = rf.route
        for i in range(len(p) - 1):
            loads[(p[i], p[i + 1])] = loads.get((p[i], p[i + 1]), 0.0) + rf.passengers
    total = n = n_lf = n_seats = n_any = 0
    pax_floored = 0.0
    worst = 0.0
    for seg, pax in loads.items():
        a = after.get(seg)
        if a is None:
            continue
        n += 1
        total += pax
        b = before.get(seg, a)
        lf_f = seg in obs_lf or a["load_factor"] != b["load_factor"]
        st_f = seg in obs_st or a["seats_per_departure"] != b["seats_per_departure"]
        n_lf += lf_f
        n_seats += st_f
        if lf_f or st_f:
            n_any += 1
            pax_floored += pax
        if pax > 0:
            worst = max(worst, 1.0 / (a["seats_per_departure"] * a["load_factor"]))
    return {
        "lf_floor": params["lf_floor"],
        "min_seats_per_departure": params["min_seats_per_departure"],
        "bound_flights_per_passenger": params["bound_flights_per_passenger"],
        "segments_total": n,
        "segments_lf_floored": n_lf,
        "segments_seats_floored": n_seats,
        "segments_floored": n_any,
        "passenger_legs_floored": pax_floored,
        "passenger_leg_share_floored": (pax_floored / total) if total > 0 else 0.0,
        "max_flights_per_passenger": worst,
    }
