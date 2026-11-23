"""
Core data model and routing for the hub-and-spoke vs point-to-point comparison.

This module provides a tiny interface to:
- load_demand(path): read a CSV with columns origin,destination,passengers
- build_routes_point_to_point(demand)
- build_routes_hub_spoke(demand, hubs, assign=None, *, hub_routing='single',
  single_hub_choice='min_detour', distance_fn=None)   (one hub per itinerary by
  default, ADR 0010; hub_routing='two' keeps the earlier two-hub rule)

Notes
- Route records include origin and destination fields so tests can re-aggregate
  split routes back to OD demand when needed.
- The hub-spoke builder is deliberately simple: if assign is None, every
  non-hub airport maps to the first hub in the hubs list. This preserves
  passenger conservation but is not an optimisation or a realistic assignment.
- Passenger counts are floats to reflect weighted survey data (e.g., DB1B 10%).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable, List, Dict, Tuple, Optional
import csv

import hubs as _hubs_module


@dataclass(frozen=True)
class ODDemand:
    origin: str
    destination: str
    passengers: float


@dataclass(frozen=True)
class RouteFlow:
    origin: str
    destination: str
    route: Tuple[str, ...]  # ordered nodes visited, inclusive of endpoints
    passengers: float


def load_demand(path: str) -> List[ODDemand]:
    """Load a small OD demand CSV: origin,destination,passengers -> ODDemand list."""
    out: List[ODDemand] = []
    with open(path, newline="", encoding="utf-8") as f:
        rdr = csv.DictReader(f)
        for row in rdr:
            o = (row["origin"] or "").strip().upper()
            d = (row["destination"] or "").strip().upper()
            p = float(row["passengers"])  # may be fractional
            if not o or not d:
                raise ValueError("origin/destination must be non-empty IATA-like codes")
            out.append(ODDemand(o, d, p))
    return out


def build_routes_point_to_point(demand: Iterable[ODDemand]) -> List[RouteFlow]:
    """Assign each OD to a single direct route [O, D] with identical passengers.

    This is a trivial point-to-point mapping used for the conservation test.
    """
    routes: List[RouteFlow] = []
    for rec in demand:
        routes.append(RouteFlow(rec.origin, rec.destination, (rec.origin, rec.destination), rec.passengers))
    return routes


HUB_ROUTINGS = ("single", "two")
SINGLE_HUB_CHOICES = ("min_detour", "origin", "destination")
DEFAULT_HUB_ROUTING = "single"
DEFAULT_SINGLE_HUB_CHOICE = "min_detour"


def build_routes_hub_spoke(
    demand: Iterable[ODDemand],
    hubs: Iterable[str],
    assign: Optional[Dict[str, str]] = None,
    *,
    hub_routing: str = DEFAULT_HUB_ROUTING,
    single_hub_choice: str = DEFAULT_SINGLE_HUB_CHOICE,
    distance_fn: Optional[Callable[[str, str], float]] = None,
    require_hub_stop: bool = False,
) -> List[RouteFlow]:
    """Map each OD to a path through assigned hubs.

    Hub assignment is delegated exclusively to the ``hubs`` module
    (``make_hub_resolver``, a pre-normalised ``hub_of``) — there is no
    duplicated rule inside this function.

    Rules:
    - Airports in ``hubs`` are their own hub (Rule 1 of hubs.hub_of).
    - If ``assign`` is provided, it is forwarded to _hubs_module.hub_of which
      normalises keys case-insensitively (Rule 2).  Lower-case assign keys work.
    - If ``assign`` is None, every non-hub maps to the first hub (Rule 3).
    - Routing, ``hub_routing='single'`` (default; ADR 0010, NW-54): at most ONE
      hub per itinerary.
        * O or D is a hub: nonstop [O, D].  (If the other end is a spoke of a
          different hub this is a hub-to-spoke leg that the nearest-hub map
          alone would not contain.)
        * H(O) == H(D): [O, H, D].
        * H(O) != H(D), both spokes: connect at ONE of the two hubs,
          chosen by ``single_hub_choice``:
            'min_detour' (default): the hub h in {H(O), H(D)} minimising the
                great-circle path O-h-D (distance_fn(O,h)+distance_fn(h,D));
                exact ties go to the hub earlier in the hub list.  The choice
                is symmetric in direction, so O->D and D->O use the same hub.
            'origin': always H(O);  'destination': always H(D).
          ``distance_fn`` defaults to distance.distance_nm (loaded lazily).
    - ``require_hub_stop=True`` (NW-33; used for point-to-point pairs that must
      connect because the nonstop is infeasible or below the demand floor):
      the 'O or D is a hub -> nonstop' shortcut is NOT taken when a hub stop
      is possible.  Hub O (or D) to a spoke connects at the OTHER end's hub;
      hub to hub connects at the third hub with the least detour; a hub's own
      spoke has no other hub on its side and stays nonstop (it is a backbone
      leg that the hub-and-spoke network flies as well).  Spoke-to-spoke is
      unchanged.  Only meaningful with hub_routing='single'.
    - Routing, ``hub_routing='two'`` (pre-NW-54 rule, kept for sensitivity):
        * If H(O) == H(D): [O, H(O), D] unless O or D already equals H(O), in
          which case the path compresses naturally (e.g., H -> D becomes [H, D]).
        * If H(O) != H(D): [O, H(O), H(D), D], with natural compression for
          endpoints that are hubs (e.g., H1 -> H2 -> D if O is H1).
    - No splitting: each OD yields exactly one route.

    This function preserves total passengers but makes no optimality claims.
    """
    if hub_routing not in HUB_ROUTINGS:
        raise ValueError(f"hub_routing must be one of {HUB_ROUTINGS}, got {hub_routing!r}")
    if single_hub_choice not in SINGLE_HUB_CHOICES:
        raise ValueError(
            f"single_hub_choice must be one of {SINGLE_HUB_CHOICES}, got {single_hub_choice!r}"
        )
    hubset = tuple(h.upper() for h in hubs)
    if not hubset:
        raise ValueError("At least one hub must be provided")
    hub_rank = {h: i for i, h in enumerate(hubset)}

    # Normalise hubs/assign once (NW-36): hub_of() rebuilds them per call,
    # which is quadratic for a national assignment map.  Same semantics.
    resolve = _hubs_module.make_hub_resolver(hubset, assign)
    dist = distance_fn
    routes: List[RouteFlow] = []
    for rec in demand:
        ho = resolve(rec.origin)
        hd = resolve(rec.destination)
        path: List[str]
        if hub_routing == "single":
            o_up, d_up = rec.origin.upper(), rec.destination.upper()
            if o_up in hub_rank or d_up in hub_rank:
                path = [rec.origin, rec.destination]
                if require_hub_stop:
                    if o_up in hub_rank and d_up in hub_rank:
                        cands = [h for h in hubset if h != o_up and h != d_up]
                    else:
                        cands = [h for h in (ho, hd) if h != o_up and h != d_up]
                    if cands:
                        if dist is None:
                            from distance import distance_nm as dist
                        best = min(cands, key=lambda h: dist(o_up, h) + dist(h, d_up))
                        path = [rec.origin, best, rec.destination]
            elif ho == hd or single_hub_choice == "origin":
                path = [rec.origin, ho, rec.destination]
            elif single_hub_choice == "destination":
                path = [rec.origin, hd, rec.destination]
            else:  # min_detour between the two candidate hubs
                if dist is None:
                    from distance import distance_nm as dist  # lazy: avoids a hard import cycle
                cand = sorted((ho, hd), key=lambda h: hub_rank[h])  # list order breaks ties
                best = min(
                    cand,
                    key=lambda h: dist(rec.origin.upper(), h) + dist(h, rec.destination.upper()),
                )
                path = [rec.origin, best, rec.destination]
        elif ho == hd:
            # collapse repeated nodes naturally
            path = [rec.origin]
            if rec.origin != ho:
                path.append(ho)
            if ho != rec.destination:
                path.append(rec.destination)
        else:
            path = [rec.origin]
            if rec.origin != ho:
                path.append(ho)
            if hd not in path:
                path.append(hd)
            if hd != rec.destination:
                path.append(rec.destination)
        routes.append(RouteFlow(rec.origin, rec.destination, tuple(path), rec.passengers))
    return routes
