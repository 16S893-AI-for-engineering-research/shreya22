"""
hybrid.py - the hybrid network of ADR 0014: a market-level rule applied to the two pure networks (NW-62).

What a hybrid is here
---------------------
A hybrid is a THIRD network run through the same pipeline as hub-and-spoke (HS) and the constructed
point-to-point (P2P) network (ADR 0009).  It is not an optimiser and not a point on a hub-centricity
spectrum (ADR 0001): a small explicit rule, fitted in NW-61 (data/conditions/hybrid_rules/*.json), decides
for each market whether it is flown nonstop or connected through its hub.

Routing (every market gets exactly the route of one pure network)
-----------------------------------------------------------------
* Decision set = markets the P2P network flies nonstop and the HS network connects through a hub
  (market.routing_case == 'p2p_nonstop_hs_connecting').  The rule gets the four features of ADR 0014
  (distance_nm, passengers_per_day, hs_detour, n_small_endpoints); nonstop = True -> the P2P nonstop route,
  False -> the HS route.
* EVERY OTHER MARKET keeps a stated routing, ``outside``:
    'p2p' (default) - its P2P route;  'hs' - its HS route.
  The two differ only for markets the HS network flies nonstop but the P2P construction connects
  (ADR 0009: below the demand floor, or no payload-range-feasible type; 1.5 % of national Q1-2019
  passengers).  'p2p' keeps the P2P rule's own decision (the hybrid only ever changes decision-set markets
  relative to P2P); 'hs' is the sensitivity.  This default is a MODELLING CHOICE, reversible by option,
  flagged in the manifest and MODEL.txt; it is not recorded in an ADR.

Aircraft on a leg
-----------------
The mix starts as the full hub-and-spoke mix.  A leg that at least one P2P-SOURCED route uses (a market flown
nonstop from the P2P network, or a P2P connecting itinerary) takes the P2P entry: the ADR 0009 payload-range-filtered
mix when the leg is its own nonstop market, the P2P leg fill otherwise.  A leg only HS-sourced routes use keeps the
HS entry.  A leg shared by both takes the P2P entry (CHOICE: the leg's aircraft are those of the point-to-point
construction whenever any traffic is routed as in it; reversible, documented).  The limits hold exactly: a hybrid that takes
every market from P2P is the P2P network, one that takes every market from HS is the HS network.  Residual difference
from the leg-level prediction: on a shared leg the aircraft are one network's, so the other network's traffic is costed
at that entry; the observed-gauge effect is about 1e-5 of the total (reported with the results).  The demand-responsive
gauge and the NW-57 floors are applied afterwards by the pipeline to the hybrid's OWN loads.

Public API: HybridRule, parse_rule, load_rule, keeps_nonstop, build_hybrid, hybrid_leg_mix, HybridPlan.
"""
from __future__ import annotations

import hashlib
import json
import math
import pathlib
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from networks import ODDemand, RouteFlow

FEATURES = ("distance_nm", "passengers_per_day", "hs_detour", "n_small_endpoints")
OUTSIDE = ("p2p", "hs")
DECISION_CASE = "p2p_nonstop_hs_connecting"
_OPS = ("<=", ">")
_Leg = Tuple[str, str]
_Market = Tuple[str, str]


@dataclass(frozen=True)
class HybridRule:
    name: str
    spec: Mapping
    sha256: str
    leaves: Tuple[Tuple[Tuple[Tuple[str, str, float], ...], bool], ...]   # ((feature, op, threshold)..., nonstop)


def _canonical_sha(spec: Mapping) -> str:
    return hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode("utf-8")).hexdigest()


def parse_rule(spec: Mapping, name: str, *, sha256: Optional[str] = None) -> HybridRule:
    """Validate a hybrid-rule dict (the NW-61 JSON shape) and return it frozen.  ``sha256`` defaults to the
    hash of the canonical (sorted-key) JSON; load_rule passes the hash of the file's bytes."""
    if not isinstance(spec, Mapping):
        raise ValueError(f"{name}: a rule must be a mapping")
    leaves_in = spec.get("leaves")
    if not isinstance(leaves_in, (list, tuple)) or not leaves_in:
        raise ValueError(f"{name}: a rule needs a non-empty 'leaves' list")
    leaves: List[Tuple[Tuple[Tuple[str, str, float], ...], bool]] = []
    for k, leaf in enumerate(leaves_in):
        if not isinstance(leaf, Mapping) or "if" not in leaf or "nonstop" not in leaf:
            raise ValueError(f"{name}: leaf {k} needs 'if' and 'nonstop'")
        if not isinstance(leaf["nonstop"], bool):
            raise ValueError(f"{name}: leaf {k} 'nonstop' must be true or false, got {leaf['nonstop']!r}")
        conds = []
        for c in leaf["if"]:
            f, op, th = c.get("feature"), c.get("op"), c.get("threshold")
            if f not in FEATURES:
                raise ValueError(f"{name}: leaf {k} uses unknown feature {f!r}; known: {FEATURES}")
            if op not in _OPS:
                raise ValueError(f"{name}: leaf {k} op must be one of {_OPS}, got {op!r}")
            if isinstance(th, bool) or not isinstance(th, (int, float)) or not math.isfinite(th):
                raise ValueError(f"{name}: leaf {k} threshold must be a finite number, got {th!r}")
            conds.append((f, op, float(th)))
        leaves.append((tuple(conds), leaf["nonstop"]))
    return HybridRule(name=str(name), spec=spec, sha256=sha256 or _canonical_sha(spec), leaves=tuple(leaves))


def load_rule(path) -> HybridRule:
    """Read a hybrid-rule JSON file; sha256 is the hash of the file's bytes."""
    p = pathlib.Path(path)
    raw = p.read_bytes()
    return parse_rule(json.loads(raw.decode("utf-8")), p.stem, sha256=hashlib.sha256(raw).hexdigest())


def keeps_nonstop(rule: HybridRule, feats: Mapping[str, float]) -> bool:
    """True = fly the market nonstop.  '<=' goes left, '>' goes right (inclusive left boundary).  Exactly one
    leaf must match: a rule that leaves a market unmatched, or matches it twice, is refused."""
    hit: List[bool] = []
    for conds, nonstop in rule.leaves:
        ok = True
        for f, op, th in conds:
            v = feats[f]                      # KeyError: a rule feature the caller did not compute
            ok = ok and ((v <= th) if op == "<=" else (v > th))
        if ok:
            hit.append(nonstop)
    if len(hit) != 1:
        raise ValueError(f"rule {rule.name!r} does not partition the markets: a market matched "
                         f"{len(hit)} leaves (features {dict(feats)!r})")
    return hit[0]


@dataclass
class HybridPlan:
    routes: List[RouteFlow]                      # one per demand record, in demand order
    features: Dict[_Market, Dict]                # per market: the rule features (+ endpoint_class)
    report: Dict
    case: Dict[_Market, str] = field(default_factory=dict)             # market -> routing_case
    keeps: Dict[_Market, Optional[bool]] = field(default_factory=dict)  # decision set: rule's answer; else None
    chosen: Dict[_Market, str] = field(default_factory=dict)            # market -> 'p2p' | 'hs' (route source)
    p2p_nonstop_markets: Set[_Market] = field(default_factory=set)      # flown nonstop on the P2P construction


def build_hybrid(demand: Iterable[ODDemand], p2p_routes: Sequence[RouteFlow], hs_routes: Sequence[RouteFlow],
                 rule: HybridRule, *, hubs: Iterable[str], distance_fn: Callable[[str, str], float],
                 period_days: float, large_share: float, outside: str = "p2p") -> HybridPlan:
    """Hybrid routes from the two pure route sets (module docstring).  The three sequences are aligned
    (one record per market, same order, same passengers); anything else is refused."""
    import market as _mk
    if outside not in OUTSIDE:
        raise ValueError(f"outside must be one of {OUTSIDE}, got {outside!r}")
    if not (math.isfinite(period_days) and period_days > 0.0):
        raise ValueError(f"period_days must be finite and > 0, got {period_days!r}")
    demand = list(demand)
    if not (len(demand) == len(p2p_routes) == len(hs_routes)):
        raise ValueError(f"route sets and demand differ in length: {len(demand)}, {len(p2p_routes)}, {len(hs_routes)}")
    hubset = {h.upper() for h in hubs}
    origin_pax: Dict[str, float] = {}
    for r in demand:
        origin_pax[r.origin] = origin_pax.get(r.origin, 0.0) + r.passengers
        origin_pax.setdefault(r.destination, 0.0)
    cls = _mk.classify_airports(origin_pax, hubset, large_share)

    routes: List[RouteFlow] = []
    features: Dict[_Market, Dict] = {}
    case: Dict[_Market, str] = {}
    keeps: Dict[_Market, Optional[bool]] = {}
    chosen: Dict[_Market, str] = {}
    p2p_ns: Set[_Market] = set()
    by_case: Dict[str, int] = {}
    pax_by_case: Dict[str, float] = {}
    n_dec = pax_dec = n_conn = pax_conn = 0.0
    for dm, rp, rh in zip(demand, p2p_routes, hs_routes):
        mk = (dm.origin, dm.destination)
        if mk in features:
            raise ValueError(f"market {mk} listed twice")
        for r in (rp, rh):
            if (r.origin, r.destination) != mk or not math.isclose(r.passengers, dm.passengers, rel_tol=1e-12, abs_tol=0.0):
                raise ValueError(f"route {r!r} does not match demand {dm!r}")
        c = _mk.routing_case(rh.route, rp.route)
        case[mk] = c
        by_case[c] = by_case.get(c, 0) + 1
        pax_by_case[c] = pax_by_case.get(c, 0.0) + dm.passengers
        f = {"distance_nm": float(distance_fn(*mk)), "passengers_per_day": dm.passengers / period_days,
             "hs_detour": _mk.detour_ratio(rh.route, distance_fn),
             "n_small_endpoints": float((cls[dm.origin] == "small") + (cls[dm.destination] == "small")),
             "endpoint_class": _mk.endpoint_class(cls[dm.origin], cls[dm.destination])}
        features[mk] = f
        if c == DECISION_CASE:
            k = keeps_nonstop(rule, f)
            keeps[mk] = k
            n_dec += 1
            pax_dec += dm.passengers
            src = "p2p" if k else "hs"
            if not k:
                n_conn += 1
                pax_conn += dm.passengers
        else:
            keeps[mk] = None
            src = outside
        chosen[mk] = src
        r = rp if src == "p2p" else rh
        routes.append(r)
        if src == "p2p" and len(rp.route) == 2:
            p2p_ns.add(mk)
    report = {
        "decision_set": {
            "markets": int(n_dec), "passengers": pax_dec,
            "connected_markets": int(n_conn), "connected_passengers": pax_conn,
            "connected_passenger_share": (pax_conn / pax_dec) if pax_dec else 0.0,
            "nonstop_markets": int(n_dec - n_conn), "nonstop_passengers": pax_dec - pax_conn,
        },
        "markets_by_case": by_case,
        "passengers_by_case": pax_by_case,
        "outside": outside,
        "outside_markets": int(len(demand) - n_dec),
        "outside_passengers": math.fsum(pax_by_case.values()) - pax_dec,
        "outside_hs_nonstop_p2p_connecting": {
            "markets": by_case.get("hs_nonstop_p2p_connecting", 0),
            "passengers": pax_by_case.get("hs_nonstop_p2p_connecting", 0.0),
            "routed": outside},
    }
    return HybridPlan(routes, features, report, case, keeps, chosen, p2p_ns)


def hybrid_leg_mix(plan: HybridPlan, p2p_mix: Mapping[_Leg, Dict], hs_mix: Mapping[_Leg, Dict],
                   p2p_src: Mapping[_Leg, str], hs_src: Mapping[_Leg, str]) -> Tuple[Dict[_Leg, Dict], Dict[_Leg, str]]:
    """Aircraft mix (and its source label) of the hybrid (module docstring).

    Start from the full hub-and-spoke mix (every T-100 leg: the response and fill pools of the later steps are built from
    the observed legs of the mix they are given, exactly as in the pure networks).  Every leg that at least one
    P2P-sourced route uses takes the P2P entry (the ADR 0009 payload-range-filtered mix of a nonstop market, the P2P leg
    fill for the legs of P2P connecting itineraries).  A leg used only by HS-sourced routes keeps the HS entry; a routed
    leg with no HS entry takes the P2P one; a routed leg with neither stays out (unpriced, counted by the pipeline)."""
    mix: Dict[_Leg, Dict] = dict(hs_mix)
    src: Dict[_Leg, str] = dict(hs_src)
    p2p_used: Set[_Leg] = set()
    routed: Set[_Leg] = set()
    for rf in plan.routes:
        legs = list(zip(rf.route, rf.route[1:]))
        routed.update(legs)
        if plan.chosen[(rf.origin, rf.destination)] == "p2p":
            p2p_used.update(legs)
    for leg in p2p_used:
        if leg in p2p_mix:
            mix[leg] = p2p_mix[leg]
            src[leg] = p2p_src.get(leg, "t100")
    for leg in routed:
        if leg not in mix:
            src[leg] = hs_src.get(leg) or p2p_src.get(leg) or "unpriced"
        elif leg not in src:
            src[leg] = "t100"
    return mix, src
