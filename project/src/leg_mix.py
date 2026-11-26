"""
leg_mix.py - an aircraft mix for every routed leg that has no T-100 mix (NW-56).

Problem.  A routed leg (o, d) that no carrier flew nonstop in the T-100 period
(typically a hub<->spoke leg that nearest-hub assignment creates, ADR 0010, or a
connecting leg of the constructed P2P network) has no entry in the T-100 mix.
network_perf then leaves it out (``missing_segments``), so the structure's fuel
is a lower bound.  In the preliminary national Q1 run 13.2 % of hub-and-spoke
passenger-legs were in that state, enough to flip the sign of the fuel ratio.

Rule (the ADR 0009 aircraft-assignment logic applied to every routed leg; it
reuses p2p_rule's pooling, payload-range filter and entry builder, so the two
stay consistent).  For a leg of stage length D nm:

  't100'         the leg is in the mix: returned untouched.
  'origin_band'  the origin's own T-100 departures on segments whose length is in
                 D's stage-length band (p2p_rule.band_index), pooled by type;
                 types that cannot fly D at the payload (seats/departure x the
                 pool's load factor x passenger_kg, plus reserves) are dropped
                 and shares renormalised.
  'fallback'     DOCUMENTED FALLBACK (not an ADR; flagged for review): when the
                 origin has no feasible type in that band, the same pool over
                 ALL origins' T-100 departures in D's band, same filter.
  'unpriced'     still nothing (no departures in the band anywhere, or no
                 verifiable range-feasible type): the leg stays out of the mix,
                 is listed in the report and counted by network_perf as missing.

Caveat.  The pooled entry's ``_total_departures`` is the pool's, not the leg's;
network_perf uses it only to weight the network-level ``unmapped_share``.  The
pooled load factor is capped at 1 and describes the pool, not the leg (NW-57
bounds what it can do to flight counts).

Public API: fill_leg_mixes.
"""
from __future__ import annotations

from typing import Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from p2p_rule import (
    P2PParams, TypeStat, _entry_from, _filter, _lf_of, _origin_band_mixes, band_index,
)
from payload_range import RangeModel

_Seg = Tuple[str, str]
SOURCES = ("t100", "origin_band", "fallback", "unpriced")


def _network_band_pools(ob: Mapping[str, Mapping[int, Mapping[str, TypeStat]]]) -> Dict[int, Dict[str, TypeStat]]:
    out: Dict[int, Dict[str, TypeStat]] = {}
    for bands in ob.values():
        for b, by_code in bands.items():
            acc = out.setdefault(b, {})
            for code, s in by_code.items():
                a = acc.get(code)
                acc[code] = s if a is None else TypeStat(a.deps + s.deps, a.seats + s.seats, a.pax + s.pax)
    return out


def fill_leg_mixes(
    legs: Iterable[_Seg],
    mix: Mapping[_Seg, Dict],
    stats: Mapping[_Seg, Mapping[str, TypeStat]],
    *,
    distance_fn: Callable[[str, str], float],
    range_model: RangeModel,
    params: P2PParams,
    model_for_code: Callable[[str], Optional[str]],
    native_source: Optional[Mapping[_Seg, str]] = None,
    lf_floor: float = 0.0,
    network_fallback: bool = True,
) -> Tuple[Dict[_Seg, Dict], Dict[_Seg, str], Dict]:
    """Return (mix extended to every fillable leg, source per leg, report).

    ``mix``/``stats`` are the T-100 mix and per-type stats (p2p_rule shapes); the
    input is not modified.  ``native_source`` optionally labels legs that are
    already in ``mix`` (default 't100'), e.g. the constructed P2P nonstops.
    ``lf_floor`` (NW-57, lf_guard) floors the pooled load factor.
    ``network_fallback`` False (NW-46 sensitivity 'exclude'): the 'fallback' tier is skipped, so a leg
    the origin's own band pool cannot price stays 'unpriced' (default True = the NW-56 rule).
    """
    legs = sorted(set(legs))
    edges = params.band_edges_nm
    stats_in = {s: v for s, v in stats.items() if s in mix}
    ob = _origin_band_mixes(mix, stats_in, distance_fn, edges)
    net = _network_band_pools(ob)

    filled: Dict[_Seg, Dict] = dict(mix)
    source: Dict[_Seg, str] = {}
    unpriced: List[_Seg] = []
    counts = {s: 0 for s in SOURCES}

    for seg in legs:
        if seg in mix:
            source[seg] = (native_source or {}).get(seg, "t100")
            counts[source[seg]] = counts.get(source[seg], 0) + 1
            continue
        d = distance_fn(seg[0], seg[1])
        b = band_index(d, edges)
        entry = None
        for tier, pool in (("origin_band", ob.get(seg[0], {}).get(b)),
                           ("fallback", net.get(b) if network_fallback else None)):
            if not pool:
                continue
            lf = max(_lf_of(pool), lf_floor)       # NW-57: effective LF (payload of the range test)
            kept, _, _ = _filter(pool, lf, d, range_model, params, model_for_code)
            if kept:
                entry = _entry_from(kept, lf)
                source[seg] = tier
                break
        if entry is None:
            source[seg] = "unpriced"
            unpriced.append(seg)
        else:
            filled[seg] = entry
        counts[source[seg]] += 1

    report = {
        "legs_by_source": counts,
        "unpriced_legs": unpriced,
        "params": params.as_dict(),
        "network_fallback": bool(network_fallback),
    }
    return filled, source, report
