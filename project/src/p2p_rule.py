"""
p2p_rule.py - the constructed point-to-point network (NW-33; ADR 0007, ADR 0009).

Replaces the 'observed' proxy (P2P = today's T-100 nonstops) by a rule that
builds P2P from demand.  For every directed OD pair with demand q in a period
of ``period_days`` days and stage length d (great-circle nm):

1. q / period_days below ``floor_pax_per_day``  -> CONNECTING ('below_floor').
2. Aircraft mix.  If the OD's own segment is in T-100 its own mix is the
   starting point ('observed').  Otherwise the origin's T-100 mix in the same
   stage-length band ('origin_band'): all T-100 departures from that origin on
   segments whose length falls in d's band, pooled by type.  None ->
   CONNECTING ('no_origin_mix').
3. Payload-range feasibility per type (payload_range.RangeModel): a type is
   kept only if it can fly d at payload = seats per departure x load factor x
   passenger_kg plus reserves.  Dropped types' shares are removed and the rest
   renormalised.  None left -> CONNECTING ('no_feasible_type').
   The check also applies to observed segments, so 'every nonstop leg is
   within the range of every aircraft type assigned to it' holds everywhere.
4. Otherwise NONSTOP with the filtered mix.

Connecting pairs are routed by the caller (one hub, networks.build_routes_hub_spoke
with require_hub_stop=True).

Payload convention.  ADR 0009: "route demand converted to passengers per
departure".  The pipeline's fluid model flies flights = pax / (seats_per_dep x
load_factor), so passengers per departure on a segment IS seats_per_dep x load
factor; every type on a segment carries the segment's load factor (override:
``payload_load_factor``).  Load factor is capped at 1.

Types with no OpenAP model cannot be checked ('unverifiable'): they are dropped
from nonstop mixes (never assumed feasible) and their departure share is
reported.  model_for_code should therefore resolve through the size-class
fallback models even when fuel treatment is 'exclude' (feasibility needs
aircraft size, not the fuel decision).

Parameters (all in P2PParams; every one is a sensitivity knob for NW-46):
band_edges_nm, floor_pax_per_day, period_days, payload_load_factor and the
RangeParams of payload_range (passenger_kg, reserves).

Pooling variants (NW-63; OFF by default, the default is exactly the ADR 0009 pool above).
The NW-62 band-edge scan found that the ADR 0009 pool of a thin (origin, band) can be a
handful of departures of one rare type (e.g. business jets), which changes the aircraft of
every leg just over a band edge.  Two independent, optional remedies, both PROPOSED and
not accepted by any ADR:
  pool_prior_departures = N0 > 0   shrinkage: origin pool + the network pool of the same
                                   band scaled to N0 departures (origins without a pool
                                   still get none).
  pool_halfwidth_nm = h > 0        overlapping bands: the pool of a leg of length d is the
                                   origin's segments within h nm of d, with triangular
                                   weight 1 - |dist - d| / h on departures, seats, passengers
                                   (band edges no longer decide the pool; the network
                                   fallback uses the same window).

Public API: TypeStat, P2PParams, band_index, type_stats_from_t100, plan_p2p,
validate_against_t100, build_p2p_adr0009.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, asdict
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from networks import ODDemand
from payload_range import RangeModel, RangeParams, payload_kg

_Seg = Tuple[str, str]
_DistFn = Callable[[str, str], float]

# Eight stage-length bands: <250, 250-500, 500-750, 750-1000, 1000-1500, 1500-2000,
# 2000-2500, 2500-3500, >=3500 nm.  Edges are chosen so that regional-jet
# (~<1500 nm), narrowbody (~<3000 nm) and widebody regimes fall in different
# bands while each band still holds many origin segments for large airports.
DEFAULT_BAND_EDGES_NM: Tuple[float, ...] = (250.0, 500.0, 750.0, 1000.0, 1500.0, 2000.0, 2500.0, 3500.0)


@dataclass(frozen=True)
class TypeStat:
    """T-100 totals of one aircraft type on one segment (or pooled over segments)."""

    deps: float
    seats: float
    pax: float


@dataclass(frozen=True)
class P2PParams:
    band_edges_nm: Tuple[float, ...] = DEFAULT_BAND_EDGES_NM
    floor_pax_per_day: float = 1.0        # ADR 0009: about 1 passenger per day each way
    period_days: float = 90.0             # Q1 2019 (Jan-Mar = 90 days)
    payload_load_factor: Optional[float] = None
    range_params: RangeParams = field(default_factory=RangeParams)
    pool_prior_departures: float = 0.0    # NW-63, off (0) = ADR 0009
    pool_halfwidth_nm: float = 0.0        # NW-63, off (0) = ADR 0009 stage-length bands

    def __post_init__(self) -> None:
        e = tuple(float(x) for x in self.band_edges_nm)
        if not e or any(not math.isfinite(x) or x <= 0 for x in e) or any(b <= a for a, b in zip(e, e[1:])):
            raise ValueError(f"band_edges_nm must be positive and strictly increasing, got {self.band_edges_nm!r}")
        object.__setattr__(self, "band_edges_nm", e)
        if not (math.isfinite(self.floor_pax_per_day) and self.floor_pax_per_day >= 0.0):
            raise ValueError(f"floor_pax_per_day must be finite and >= 0, got {self.floor_pax_per_day!r}")
        if not (math.isfinite(self.period_days) and self.period_days > 0.0):
            raise ValueError(f"period_days must be finite and > 0, got {self.period_days!r}")
        if self.payload_load_factor is not None and not (
                math.isfinite(self.payload_load_factor) and 0.0 < self.payload_load_factor <= 1.0):
            raise ValueError(f"payload_load_factor must be in (0, 1], got {self.payload_load_factor!r}")

        for name in ("pool_prior_departures", "pool_halfwidth_nm"):
            v = getattr(self, name)
            if not (isinstance(v, (int, float)) and math.isfinite(v) and v >= 0.0):
                raise ValueError(f"{name} must be finite and >= 0, got {v!r}")

    def as_dict(self) -> Dict:
        d = asdict(self)
        d["band_edges_nm"] = list(self.band_edges_nm)
        for name in ("pool_prior_departures", "pool_halfwidth_nm"):    # recorded only when used: default output unchanged
            if d[name] == 0.0:
                del d[name]
        return d


@dataclass
class P2PPlan:
    nonstop: Dict[_Seg, Dict]                       # (o, d) -> mix entry (network_perf shape)
    connecting: List[Tuple[ODDemand, str]]          # (demand record, reason)
    report: Dict
    nonstop_source: Dict[_Seg, str] = field(default_factory=dict)   # (o, d) -> 'observed' | 'origin_band'


def band_index(d_nm: float, edges: Sequence[float]) -> int:
    """Index of the half-open band [edge[i-1], edge[i]) containing d_nm (0 = below edge[0])."""
    if not (math.isfinite(d_nm) and d_nm >= 0.0):
        raise ValueError(f"distance must be finite and >= 0, got {d_nm!r}")
    i = 0
    for e in edges:
        if d_nm >= e:
            i += 1
        else:
            break
    return i


def type_stats_from_t100(t100, region: Iterable[str]) -> Dict[_Seg, Dict[str, TypeStat]]:
    """Per (origin, dest, BTS aircraft code) departures, seats and passengers from load_t100's frame."""
    region_set = frozenset(str(a).upper() for a in region)
    df = t100[t100["ORIGIN"].isin(region_set) & t100["DEST"].isin(region_set)]
    g = df.groupby(["ORIGIN", "DEST", "AIRCRAFT_TYPE"])[["DEPARTURES_PERFORMED", "SEATS", "PASSENGERS"]].sum()
    out: Dict[_Seg, Dict[str, TypeStat]] = {}
    for (o, d, code), row in g.iterrows():
        out.setdefault((str(o), str(d)), {})[str(code)] = TypeStat(
            float(row["DEPARTURES_PERFORMED"]), float(row["SEATS"]), float(row["PASSENGERS"]))
    return out


def _entry_from(stats: Mapping[str, TypeStat], lf: float) -> Dict:
    deps = sum(s.deps for s in stats.values())
    seats = sum(s.seats for s in stats.values())
    return {
        "shares": {c: s.deps / deps for c, s in stats.items()},
        "seats_per_departure": seats / deps,
        "load_factor": lf,
        "_total_departures": deps,
    }


def _origin_band_mixes(mix, stats, distance_fn, edges) -> Dict[str, Dict[int, Dict[str, TypeStat]]]:
    """origin -> band -> code -> TypeStat pooled over that origin's T-100 segments in the band."""
    out: Dict[str, Dict[int, Dict[str, TypeStat]]] = {}
    for (o, d), by_code in stats.items():
        if (o, d) not in mix:
            continue
        b = band_index(distance_fn(o, d), edges)
        acc = out.setdefault(o, {}).setdefault(b, {})
        for code, s in by_code.items():
            a = acc.get(code)
            acc[code] = s if a is None else TypeStat(a.deps + s.deps, a.seats + s.seats, a.pax + s.pax)
    return out


def _add_scaled(acc: Dict[str, TypeStat], pool: Mapping[str, TypeStat], w: float) -> None:
    for code, s in pool.items():
        a = acc.get(code)
        t = TypeStat(s.deps * w, s.seats * w, s.pax * w)
        acc[code] = t if a is None else TypeStat(a.deps + t.deps, a.seats + t.seats, a.pax + t.pax)


class PoolSource:
    """The aircraft pool of an (origin, stage length) and the network pool of a stage length (NW-63).

    Default (both pool knobs 0) is the ADR 0009 pool: the origin's T-100 departures on segments in
    d's stage-length band, pooled by type; the network pool is the same over all origins.  See the
    module docstring for ``pool_prior_departures`` and ``pool_halfwidth_nm``.  ``mix``/``stats``
    are p2p_rule shapes (only segments in ``mix`` count).  Returns None when there is no pool.
    """

    def __init__(self, mix, stats, distance_fn, params: P2PParams) -> None:
        self.edges = params.band_edges_nm
        self.n0 = float(params.pool_prior_departures)
        self.h = float(params.pool_halfwidth_nm)
        self._ob = _origin_band_mixes(mix, stats, distance_fn, self.edges)
        self._net: Dict[int, Dict[str, TypeStat]] = {}
        for bands in self._ob.values():
            for b, by_code in bands.items():
                _add_scaled(self._net.setdefault(b, {}), by_code, 1.0)
        self._seg: Dict[str, List[Tuple[float, Mapping[str, TypeStat]]]] = {}
        if self.h > 0.0:
            for (o, dest), by_code in stats.items():
                if (o, dest) in mix:
                    self._seg.setdefault(o, []).append((distance_fn(o, dest), by_code))
            for v in self._seg.values():
                v.sort(key=lambda t: t[0])
            self._keys = {o: [t[0] for t in v] for o, v in self._seg.items()}
            allsegs = sorted((t for v in self._seg.values() for t in v), key=lambda t: t[0])
            self._all = allsegs
            self._all_keys = [t[0] for t in allsegs]

    def _window(self, segs, keys, d: float) -> Optional[Dict[str, TypeStat]]:
        import bisect
        lo, hi = bisect.bisect_right(keys, d - self.h), bisect.bisect_left(keys, d + self.h)
        acc: Dict[str, TypeStat] = {}
        for dist, by_code in segs[lo:hi]:
            w = 1.0 - abs(dist - d) / self.h
            if w > 0.0:
                _add_scaled(acc, by_code, w)
        return acc or None

    def _network(self, d: float) -> Optional[Dict[str, TypeStat]]:
        if self.h > 0.0:
            return self._window(self._all, self._all_keys, d)
        return self._net.get(band_index(d, self.edges)) or None

    def _origin(self, origin: str, d: float) -> Optional[Dict[str, TypeStat]]:
        if self.h > 0.0:
            return self._window(self._seg.get(origin, []), self._keys.get(origin, []), d)
        return self._ob.get(origin, {}).get(band_index(d, self.edges)) or None

    def origin_pool(self, origin: str, d: float) -> Optional[Mapping[str, TypeStat]]:
        pool = self._origin(origin, d)
        if not pool or self.n0 <= 0.0:
            return pool
        net = self._network(d)
        tot = sum(s.deps for s in net.values()) if net else 0.0
        if tot <= 0.0:
            return pool
        out: Dict[str, TypeStat] = {}
        _add_scaled(out, pool, 1.0)
        _add_scaled(out, net, self.n0 / tot)
        return out

    def network_pool(self, d: float) -> Optional[Mapping[str, TypeStat]]:
        return self._network(d)


def _lf_of(stats: Mapping[str, TypeStat]) -> float:
    seats = sum(s.seats for s in stats.values())
    pax = sum(s.pax for s in stats.values())
    return min(1.0, pax / seats) if seats > 0 else float("nan")


def _filter(
    start: Mapping[str, TypeStat], lf: float, d_nm: float, range_model: RangeModel,
    params: P2PParams, model_for_code: Callable[[str], Optional[str]],
) -> Tuple[Dict[str, TypeStat], float, float]:
    """Keep the payload-range-feasible, verifiable types.  Returns (kept, dropped_dep_share, unverifiable_dep_share)."""
    total = sum(s.deps for s in start.values())
    lf_use = params.payload_load_factor if params.payload_load_factor is not None else lf
    kept: Dict[str, TypeStat] = {}
    dropped = unverifiable = 0.0
    for code, s in start.items():
        model = model_for_code(code)
        if model is None or not range_model.knows(model) or s.deps <= 0 \
                or s.seats <= 0 or not math.isfinite(lf_use):
            unverifiable += s.deps
            continue
        payload = payload_kg(s.seats / s.deps, lf_use, range_model.params)
        if range_model.feasible(model, payload, d_nm):
            kept[code] = s
        else:
            dropped += s.deps
    return kept, (dropped / total if total else 0.0), (unverifiable / total if total else 0.0)


def plan_p2p(
    demand: Iterable[ODDemand],
    mix: Mapping[_Seg, Dict],
    stats: Mapping[_Seg, Mapping[str, TypeStat]],
    *,
    distance_fn: _DistFn,
    range_model: RangeModel,
    params: P2PParams,
    model_for_code: Callable[[str], Optional[str]],
    lf_floor: float = 0.0,
) -> P2PPlan:
    """Decide nonstop vs connecting for every demand record (module docstring)."""
    demand = list(demand)
    for r in demand:
        if not (math.isfinite(r.passengers) and r.passengers >= 0.0):
            raise ValueError(f"demand passengers must be finite and >= 0, got {r!r}")
    pools = PoolSource(mix, stats, distance_fn, params)
    floor_period = params.floor_pax_per_day * params.period_days

    nonstop: Dict[_Seg, Dict] = {}
    nonstop_source: Dict[_Seg, str] = {}
    connecting: List[Tuple[ODDemand, str]] = []
    by_source = {s: {"od_pairs": 0, "passengers": 0.0} for s in ("observed", "origin_band")}
    by_reason = {s: {"od_pairs": 0, "passengers": 0.0}
                 for s in ("below_floor", "no_origin_mix", "no_feasible_type")}
    w_dropped = w_unver = w_total = 0.0

    for r in demand:
        seg = (r.origin, r.destination)
        if r.passengers < floor_period:
            connecting.append((r, "below_floor"))
            by_reason["below_floor"]["od_pairs"] += 1
            by_reason["below_floor"]["passengers"] += r.passengers
            continue
        d = distance_fn(r.origin, r.destination)
        if seg in mix and seg in stats:
            source, start, lf = "observed", stats[seg], mix[seg]["load_factor"]
        else:
            source = "origin_band"
            start = pools.origin_pool(r.origin, d)
            lf = max(_lf_of(start), lf_floor) if start else float("nan")   # NW-57: effective LF
        if not start:
            connecting.append((r, "no_origin_mix"))
            by_reason["no_origin_mix"]["od_pairs"] += 1
            by_reason["no_origin_mix"]["passengers"] += r.passengers
            continue
        kept, dshare, ushare = _filter(start, lf, d, range_model, params, model_for_code)
        wt = sum(s.deps for s in start.values())
        w_total += wt
        w_dropped += dshare * wt
        w_unver += ushare * wt
        if not kept:
            connecting.append((r, "no_feasible_type"))
            by_reason["no_feasible_type"]["od_pairs"] += 1
            by_reason["no_feasible_type"]["passengers"] += r.passengers
            continue
        nonstop[seg] = _entry_from(kept, lf)
        nonstop_source[seg] = source
        by_source[source]["od_pairs"] += 1
        by_source[source]["passengers"] += r.passengers

    n_pax = sum(v["passengers"] for v in by_source.values())
    c_pax = sum(v["passengers"] for v in by_reason.values())
    report = {
        "params": params.as_dict(),
        "od_pairs": {"total": len(demand), "nonstop": len(nonstop), "connecting": len(connecting)},
        "passengers": {"nonstop": n_pax, "connecting": c_pax},
        "by_source": by_source,
        "connecting_by_reason": by_reason,
        "dropped_type_departure_share": (w_dropped / w_total) if w_total else 0.0,
        "unverifiable_type_departure_share": (w_unver / w_total) if w_total else 0.0,
    }
    return P2PPlan(nonstop, connecting, report, nonstop_source)


def validate_against_t100(
    mix: Mapping[_Seg, Dict],
    stats: Mapping[_Seg, Mapping[str, TypeStat]],
    *,
    distance_fn: _DistFn,
    range_model: RangeModel,
    params: P2PParams,
    model_for_code: Callable[[str], Optional[str]],
) -> Dict:
    """Share of REAL T-100 departures that the payload-range model calls infeasible.

    Real flights are by definition flown, so a high share means the model is too
    restrictive (it is the validation of the range method, stated with the results).
    """
    checked = bad = unver = 0.0
    worst: Dict[str, float] = {}
    for seg, by_code in stats.items():
        if seg not in mix:
            continue
        d = distance_fn(*seg)
        lf = mix[seg]["load_factor"]
        for code, s in by_code.items():
            model = model_for_code(code)
            if model is None or not range_model.knows(model) or s.deps <= 0 or s.seats <= 0 \
                    or not math.isfinite(lf):
                unver += s.deps
                continue
            checked += s.deps
            lf_use = params.payload_load_factor if params.payload_load_factor is not None else lf
            if d > range_model.max_table_range_nm or not range_model.feasible(
                    model, payload_kg(s.seats / s.deps, lf_use, range_model.params), d):
                bad += s.deps
                worst[model] = worst.get(model, 0.0) + s.deps
    return {
        "departures_checked": checked,
        "departures_infeasible": bad,
        "share_infeasible": (bad / checked) if checked else 0.0,
        "departures_unverifiable": unver,
        "infeasible_departures_by_model": dict(sorted(worst.items(), key=lambda kv: -kv[1])),
    }


def build_p2p_adr0009(
    demand: Iterable[ODDemand],
    mix: Mapping[_Seg, Dict],
    t100,
    region: Iterable[str],
    *,
    hubs: Sequence[str],
    hub_kwargs: Mapping,
    distance_fn: _DistFn,
    params: P2PParams,
    model_for_code: Callable[[str], Optional[str]],
    range_model: Optional[RangeModel] = None,
    sources_out: Optional[Dict] = None,
    lf_floor: float = 0.0,
):
    """Build the constructed P2P network (module docstring) for pipeline.run_pipeline.

    Returns (routes, p2p_mix, n_connecting, report):
      routes        one RouteFlow per demand record: [O, D] nonstop, or a hub-routed
                    path (networks.build_routes_hub_spoke with require_hub_stop=True and
                    the same ``hub_kwargs`` as the hub-and-spoke network) when connecting;
      p2p_mix       ``mix`` with the nonstop OD entries replaced by their filtered mixes
                    (legs of connecting itineraries keep their T-100 mix);
      n_connecting  number of OD pairs left connecting (the manifest's forced_connections);
      report        plan report plus ``validation`` (share of real T-100 departures the
                    range model calls infeasible).
    If ``sources_out`` is a dict it is filled with {(o, d): 'observed'|'origin_band'}
    for every nonstop (NW-56: mix-source labels in segments.csv).
    ``lf_floor`` (NW-57): floor on the load factor of pooled origin-band mixes, which
    is the payload convention of their range test; observed segments' load factors
    arrive already floored in ``mix``.
    """
    from networks import RouteFlow, build_routes_hub_spoke

    demand = list(demand)
    rm = range_model or RangeModel.from_file(params=params.range_params)
    stats_all = type_stats_from_t100(t100, region)
    stats = {s: v for s, v in stats_all.items() if s in mix}
    plan = plan_p2p(demand, mix, stats, distance_fn=distance_fn, range_model=rm,
                    params=params, model_for_code=model_for_code, lf_floor=lf_floor)
    conn_recs = [r for r, _ in plan.connecting]
    conn_routes = iter(build_routes_hub_spoke(
        conn_recs, hubs=list(hubs), require_hub_stop=True, **dict(hub_kwargs)) if conn_recs else [])
    conn_ids = {id(r) for r in conn_recs}
    routes: List = []
    for rec in demand:
        if id(rec) in conn_ids:
            routes.append(next(conn_routes))
        else:
            routes.append(RouteFlow(rec.origin, rec.destination, (rec.origin, rec.destination), rec.passengers))
    p2p_mix = dict(mix)
    p2p_mix.update(plan.nonstop)
    if sources_out is not None:
        sources_out.update(plan.nonstop_source)
    report = dict(plan.report)
    report["validation"] = validate_against_t100(
        mix, stats, distance_fn=distance_fn, range_model=rm, params=params, model_for_code=model_for_code)
    return routes, p2p_mix, len(conn_recs), report
