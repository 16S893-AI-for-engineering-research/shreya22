"""
gauge.py - demand-responsive aircraft size on every routed leg (NW-60, ADR 0015).

Why.  Until now a leg's aircraft mix, seats per departure and load factor were whatever
T-100 shows for that segment (or its origin's band pool, ADR 0009), whatever the traffic
routed onto it.  Hub consolidation therefore could not produce larger or fuller aircraft
and thin nonstops could not get smaller ones.  ``gauge='responsive'`` changes that; the
old behaviour is ``gauge='observed'`` (sensitivity case).

Rule.  Each leg has a REFERENCE: a mix entry (type shares, seats per departure s_ref,
load factor LF_ref) and the traffic q_ref it was observed to carry
  * a flown T-100 segment: its own mix and its own T-100 passengers;
  * a leg priced from a pool (ADR 0009 origin-band mix, leg_mix 'origin_band'/'fallback'):
    the pool's mix and the departure-weighted GEOMETRIC mean traffic of the pool's
    segments (pool_reference_traffic).
With the routed traffic q and r = q / q_ref, and the calibrated elasticities of the leg's
stage-length band (gauge_fit.py; beta for seats per departure, gamma for load factor):

    LF*      = clip(LF_ref r^gamma, lo, hi)        lo, hi: the band's observed weighted
                                                   5th-95th percentile load factor,
                                                   widened to contain LF_ref
    s*       = s_ref r^beta                        target seats per departure
    flights  = q / (s* LF*)                        grows as r^(1 - beta - gamma), beta+gamma <= 1

Types.  s* is delivered by moving the type mix along a path of OBSERVED types only:
  K0  the reference mix (types that the load-factor change makes range-infeasible removed),
  K1  the pool types on the required side of K0's mean seats (larger when s* > s_ref,
      smaller otherwise), weighted by the pool's departures,
  K2  the extreme such type (largest / smallest).
The mean seats of the mix equals s* when K2 can reach it; otherwise it is clamped there and
the leg is reported ``limited_by='types'``.  Every candidate type must pass the ADR 0009
payload-range check at (its seats x LF*) and the leg's stage length (p2p_rule._filter); when
the only candidates fail it the leg keeps its reference mix, ``limited_by='range'``.  The
pool is the leg's origin's departures in the leg's stage-length band; the network-wide band
pool is used only when the origin has no feasible candidate on the required side (the same
documented fallback as leg_mix).  r = 1 returns the reference entry unchanged (the
'reproduces observed' property), and scale = 0 freezes seats and load factor.

Everything here is a modelling choice recorded in ADR 0015 'Method chosen'; ``scale`` multiplies
both elasticities (sensitivity; the pair is projected back to beta + gamma <= 1).

Public API: GaugeParams, GaugeContext, network_band_pools, pool_reference_traffic,
respond_entry, respond_mix.
"""
from __future__ import annotations

import json
import math
import pathlib
from dataclasses import dataclass, asdict
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from p2p_rule import P2PParams, TypeStat, _filter, band_index
from payload_range import RangeModel

_Seg = Tuple[str, str]
DEFAULT_PARAMS_FILE = (pathlib.Path(__file__).resolve().parent.parent.parent
                       / "data" / "gauge-response" / "gauge_params_2019.json")
GAUGES = ("observed", "responsive")
_EPS = 1e-12


@dataclass(frozen=True)
class GaugeParams:
    """Calibrated response (one entry per stage-length band; len = len(band_edges_nm) + 1)."""

    band_edges_nm: Tuple[float, ...]
    seats_elasticity: Tuple[float, ...]       # beta
    lf_elasticity: Tuple[float, ...]          # gamma
    lf_range: Tuple[Tuple[float, float], ...]
    scale: float = 1.0                        # sensitivity multiplier on beta and gamma

    def __post_init__(self) -> None:
        edges = tuple(float(x) for x in self.band_edges_nm)
        if not edges or any(not math.isfinite(x) or x <= 0 for x in edges) or any(b <= a for a, b in zip(edges, edges[1:])):
            raise ValueError(f"band_edges_nm must be positive and strictly increasing, got {self.band_edges_nm!r}")
        nb = len(edges) + 1
        beta = tuple(float(x) for x in self.seats_elasticity)
        gamma = tuple(float(x) for x in self.lf_elasticity)
        rng = tuple((float(a), float(b)) for a, b in self.lf_range)
        if not (len(beta) == len(gamma) == len(rng) == nb):
            raise ValueError(f"need {nb} values per band (edges + 1)")
        for b, g in zip(beta, gamma):
            if not (math.isfinite(b) and math.isfinite(g) and b >= 0.0 and g >= 0.0 and b + g <= 1.0 + 1e-9):
                raise ValueError(f"elasticities must satisfy beta, gamma >= 0 and beta + gamma <= 1, got {b}, {g}")
        for lo, hi in rng:
            if not (math.isfinite(lo) and math.isfinite(hi) and 0.0 < lo <= hi <= 1.0):
                raise ValueError(f"lf_range must satisfy 0 < lo <= hi <= 1, got ({lo}, {hi})")
        if not (isinstance(self.scale, (int, float)) and math.isfinite(self.scale) and self.scale >= 0.0):
            raise ValueError(f"scale must be finite and >= 0, got {self.scale!r}")
        object.__setattr__(self, "band_edges_nm", edges)
        object.__setattr__(self, "seats_elasticity", beta)
        object.__setattr__(self, "lf_elasticity", gamma)
        object.__setattr__(self, "lf_range", rng)
        object.__setattr__(self, "scale", float(self.scale))

    def for_distance(self, d_nm: float) -> Tuple[float, float, float, float]:
        """(beta, gamma, lf_lo, lf_hi) of the leg's band, elasticities times ``scale`` and
        projected back to beta + gamma <= 1."""
        b = band_index(d_nm, self.band_edges_nm)
        beta, gamma = self.seats_elasticity[b] * self.scale, self.lf_elasticity[b] * self.scale
        if beta + gamma > 1.0:
            s = beta + gamma
            beta, gamma = beta / s, gamma / s
        lo, hi = self.lf_range[b]
        return beta, gamma, lo, hi

    def as_dict(self) -> Dict:
        d = asdict(self)
        d["band_edges_nm"] = list(self.band_edges_nm)
        d["seats_elasticity"] = list(self.seats_elasticity)
        d["lf_elasticity"] = list(self.lf_elasticity)
        d["lf_range"] = [list(r) for r in self.lf_range]
        return d

    @classmethod
    def from_dict(cls, d: Mapping) -> "GaugeParams":
        return cls(band_edges_nm=tuple(d["band_edges_nm"]), seats_elasticity=tuple(d["seats_elasticity"]),
                   lf_elasticity=tuple(d["lf_elasticity"]),
                   lf_range=tuple((a, b) for a, b in d["lf_range"]), scale=d.get("scale", 1.0))

    @classmethod
    def from_file(cls, path: Optional[str] = None, *, scale: Optional[float] = None) -> "GaugeParams":
        """Load the calibrated parameters (``params`` block of gauge_params_2019.json)."""
        p = pathlib.Path(path) if path else DEFAULT_PARAMS_FILE
        obj = json.loads(p.read_text(encoding="utf-8"))
        out = cls.from_dict(obj.get("params", obj))
        if scale is not None:
            out = cls(out.band_edges_nm, out.seats_elasticity, out.lf_elasticity, out.lf_range, scale)
        return out


@dataclass(frozen=True)
class GaugeContext:
    range_model: RangeModel
    p2p_params: P2PParams
    model_for_code: Callable[[str], Optional[str]]
    params: GaugeParams


def network_band_pools(ob: Mapping[str, Mapping[int, Mapping[str, TypeStat]]]) -> Dict[int, Dict[str, TypeStat]]:
    """band -> code -> TypeStat pooled over every origin (same pooling as leg_mix)."""
    out: Dict[int, Dict[str, TypeStat]] = {}
    for bands in ob.values():
        for b, by_code in bands.items():
            acc = out.setdefault(b, {})
            for code, s in by_code.items():
                a = acc.get(code)
                acc[code] = s if a is None else TypeStat(a.deps + s.deps, a.seats + s.seats, a.pax + s.pax)
    return out


def pool_reference_traffic(mix, stats, distance_fn, edges) -> Dict:
    """Departure-weighted geometric mean of segment passengers per (origin, band) and per band.

    {"origin": {origin: {band: q}}, "network": {band: q}}; only segments in ``mix`` with
    positive passengers contribute (the same segments that make the pools)."""
    acc_o: Dict[str, Dict[int, List[float]]] = {}
    acc_n: Dict[int, List[float]] = {}
    for seg, by_code in stats.items():
        if seg not in mix:
            continue
        deps = sum(s.deps for s in by_code.values())
        pax = sum(s.pax for s in by_code.values())
        if deps <= 0 or pax <= 0:
            continue
        b = band_index(distance_fn(*seg), edges)
        for a, key in ((acc_o.setdefault(seg[0], {}).setdefault(b, [0.0, 0.0]), None),
                       (acc_n.setdefault(b, [0.0, 0.0]), None)):
            a[0] += deps * math.log(pax)
            a[1] += deps
    return {"origin": {o: {b: math.exp(v[0] / v[1]) for b, v in bands.items()} for o, bands in acc_o.items()},
            "network": {b: math.exp(v[0] / v[1]) for b, v in acc_n.items()}}


def _seats_of(stat: TypeStat) -> float:
    return stat.seats / stat.deps


def _mean_seats(shares: Mapping[str, float], seats: Mapping[str, float]) -> float:
    return sum(sh * seats[c] for c, sh in shares.items())


def _combine(a: Mapping[str, float], b: Mapping[str, float], lam: float) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for c, v in a.items():
        out[c] = out.get(c, 0.0) + (1.0 - lam) * v
    for c, v in b.items():
        out[c] = out.get(c, 0.0) + lam * v
    return {c: v for c, v in out.items() if v > 1e-15}


def _candidates(pool: Optional[Mapping[str, TypeStat]], m0: float, up: bool, lf: float, d: float,
                ctx: GaugeContext) -> Tuple[Dict[str, TypeStat], bool]:
    """(feasible pool types strictly on the required side of m0, any pool type on that side at all)."""
    if not pool:
        return {}, False
    side = {c: s for c, s in pool.items()
            if s.deps > 0 and s.seats > 0 and ((_seats_of(s) > m0 + _EPS) if up else (_seats_of(s) < m0 - _EPS))}
    if not side:
        return {}, False
    kept, _, _ = _filter(side, lf, d, ctx.range_model, ctx.p2p_params, ctx.model_for_code)
    return kept, True


def respond_entry(ctx: GaugeContext, entry: Mapping, ref_types: Mapping[str, TypeStat], q_ref: float, q: float,
                  d_nm: float, *, origin_pool: Optional[Mapping[str, TypeStat]],
                  network_pool: Optional[Mapping[str, TypeStat]]) -> Tuple[Dict, Dict]:
    """Responsive mix entry of one leg (module docstring).  Returns (entry, info).

    ``ref_types`` gives the seats and departures of every type in ``entry['shares']``
    (T-100 stats of the segment or of the pool it was priced from).  ``entry`` is returned
    unchanged (same object) whenever nothing changes.
    """
    if not (math.isfinite(q) and q >= 0.0 and math.isfinite(q_ref) and q_ref > 0.0):
        raise ValueError(f"traffic must be finite, q >= 0 and q_ref > 0, got q={q!r}, q_ref={q_ref!r}")
    info: Dict = {"action": "identity", "limited_by": None, "pool_tier": None, "lf_clipped": False,
                  "ratio": q / q_ref}
    if q == 0.0 or abs(q / q_ref - 1.0) <= 1e-12:
        return entry, info
    shares0 = {c: s for c, s in entry["shares"].items() if s > 0}
    if not shares0 or any(c not in ref_types or ref_types[c].deps <= 0 or ref_types[c].seats <= 0 for c in shares0):
        info["action"] = "no_type_stats"
        return entry, info
    beta, gamma, lo, hi = ctx.params.for_distance(d_nm)
    if beta == 0.0 and gamma == 0.0:
        return entry, info
    r = q / q_ref
    lf_ref = float(entry["load_factor"])
    lf_lo, lf_hi = min(lo, lf_ref), max(hi, lf_ref)
    lf_raw = lf_ref * r ** gamma
    lf = min(max(lf_raw, lf_lo), lf_hi)
    info["lf_clipped"] = lf != lf_raw
    seats = {c: _seats_of(ref_types[c]) for c in shares0}

    # K0: the reference mix minus the types that the load-factor CHANGE makes range-infeasible
    # (a type already infeasible or unverifiable at the reference load factor is observed
    # service and stays, so the response is continuous in r at r = 1).
    ref_stats = {c: ref_types[c] for c in shares0}
    ok_ref, _, _ = _filter(ref_stats, lf_ref, d_nm, ctx.range_model, ctx.p2p_params, ctx.model_for_code)
    ok_new, _, _ = _filter(ref_stats, lf, d_nm, ctx.range_model, ctx.p2p_params, ctx.model_for_code)
    lost = set(ok_ref) - set(ok_new)
    keep = {c: v for c, v in shares0.items() if c not in lost}
    if keep:
        tot = sum(keep.values())
        k0 = {c: v / tot for c, v in keep.items()}
    else:
        k0 = {c: v / sum(shares0.values()) for c, v in shares0.items()}
        info["limited_by"] = "range"
    m0 = _mean_seats(k0, seats)
    target = m0 * r ** beta
    info["seat_target"] = target
    up = target > m0 + _EPS
    new_shares = k0
    if abs(target - m0) > _EPS and info["limited_by"] is None:
        saw_side = False
        chosen = None
        for tier, pool in (("origin", origin_pool), ("network", network_pool)):
            cand, any_side = _candidates(pool, m0, up, lf, d_nm, ctx)
            saw_side = saw_side or any_side
            if cand:
                chosen = (tier, cand)
                break
        if chosen is None:
            info["limited_by"] = "range" if saw_side else "types"
        else:
            tier, cand = chosen
            info["pool_tier"] = tier
            cseats = {c: _seats_of(s) for c, s in cand.items()}
            dep = sum(s.deps for s in cand.values())
            k1 = {c: s.deps / dep for c, s in cand.items()}
            m1 = _mean_seats(k1, cseats)
            ext = max(cand, key=lambda c: (cseats[c] if up else -cseats[c], c))
            k2, m2 = {ext: 1.0}, cseats[ext]
            seats = {**seats, **cseats}
            if (up and target <= m1) or (not up and target >= m1):
                new_shares = _combine(k0, k1, (target - m0) / (m1 - m0))
            elif (up and target < m2) or (not up and target > m2):
                new_shares = _combine(k1, k2, (target - m1) / (m2 - m1))
            else:
                new_shares = k2 if m2 != m1 else k1
                if (up and target > m2 + _EPS) or (not up and target < m2 - _EPS):
                    info["limited_by"] = "types"
    s_new = _mean_seats(new_shares, seats)
    info["action"] = "up" if up and abs(target - m0) > _EPS else ("down" if abs(target - m0) > _EPS else "lf_only")
    out = dict(entry)
    out["shares"] = dict(new_shares)
    out["seats_per_departure"] = s_new
    out["load_factor"] = lf
    return out, info


def respond_mix(
    routes: Iterable,
    mix: Mapping[_Seg, Dict],
    stats: Mapping[_Seg, Mapping[str, TypeStat]],
    sources: Mapping[_Seg, str],
    *,
    distance_fn: Callable[[str, str], float],
    ctx: GaugeContext,
    ref: Optional[Mapping] = None,
) -> Tuple[Dict[_Seg, Dict], Dict]:
    """Responsive mix for every routed leg of one structure.  Returns (new mix, report).

    ``mix`` is the structure's current mix (after ADR 0009 / leg fill, before the NW-57
    floors); ``stats`` the T-100 per-type stats of the segments in the observed mix;
    ``sources`` labels pooled legs ('origin_band' / 'fallback'; anything else with T-100
    stats is a flown segment).  Legs absent from ``mix`` (unpriced) are skipped; the input
    is not modified.
    """
    from network_perf import segment_loads

    edges = ctx.p2p_params.band_edges_nm
    from p2p_rule import _origin_band_mixes
    obs_mix = {s: m for s, m in mix.items() if s in stats}
    ob = _origin_band_mixes(obs_mix, stats, distance_fn, edges)
    net = network_band_pools(ob)
    ref = ref or pool_reference_traffic(obs_mix, stats, distance_fn, edges)
    loads = segment_loads(routes)
    out: Dict[_Seg, Dict] = dict(mix)
    rep = {"legs": 0, "passenger_legs": 0.0,
           "by_action": {k: {"legs": 0, "passenger_legs": 0.0}
                         for k in ("identity", "up", "down", "lf_only", "no_type_stats", "no_reference")},
           "limited_by_types": {"legs": 0, "passenger_legs": 0.0}, "limited_by_range": {"legs": 0, "passenger_legs": 0.0},
           "lf_clipped": {"legs": 0, "passenger_legs": 0.0}, "_ln_r_pax": 0.0, "seats_before_pax": 0.0, "seats_after_pax": 0.0}
    for seg, q in loads.items():
        if seg not in mix:
            continue
        o, dest = seg
        d = distance_fn(o, dest)
        b = band_index(d, edges)
        src = sources.get(seg)
        if seg in stats and src not in ("origin_band", "fallback"):
            ref_types = {c: s for c, s in stats[seg].items()}
            q_ref = sum(s.pax for s in ref_types.values())
            tier_pools = (ob.get(o, {}).get(b), net.get(b))
        else:
            use_net = src == "fallback" or not ob.get(o, {}).get(b)
            ref_types = (net.get(b) if use_net else ob[o][b]) or {}
            q_ref = (ref["network"].get(b) if use_net else ref["origin"].get(o, {}).get(b)) or 0.0
            tier_pools = (ob.get(o, {}).get(b), net.get(b))
        rep["legs"] += 1
        rep["passenger_legs"] += q
        if q_ref <= 0 or not ref_types:
            rep["by_action"]["no_reference"]["legs"] += 1
            rep["by_action"]["no_reference"]["passenger_legs"] += q
            continue
        new, info = respond_entry(ctx, mix[seg], ref_types, q_ref, q, d,
                                  origin_pool=tier_pools[0], network_pool=tier_pools[1])
        out[seg] = new
        a = rep["by_action"][info["action"]]
        a["legs"] += 1
        a["passenger_legs"] += q
        for key, flag in (("limited_by_types", info["limited_by"] == "types"),
                          ("limited_by_range", info["limited_by"] == "range"),
                          ("lf_clipped", info["lf_clipped"])):
            if flag:
                rep[key]["legs"] += 1
                rep[key]["passenger_legs"] += q
        if q > 0:
            rep["_ln_r_pax"] += q * math.log(info["ratio"]) if info["ratio"] > 0 else 0.0
        rep["seats_before_pax"] += q * float(mix[seg]["seats_per_departure"])
        rep["seats_after_pax"] += q * float(new["seats_per_departure"])
    pl = rep["passenger_legs"]
    rep["passenger_weighted_geomean_ratio"] = math.exp(rep.pop("_ln_r_pax") / pl) if pl > 0 else 1.0
    rep["passenger_weighted_seats_before"] = rep.pop("seats_before_pax") / pl if pl > 0 else 0.0
    rep["passenger_weighted_seats_after"] = rep.pop("seats_after_pax") / pl if pl > 0 else 0.0
    return out, rep
