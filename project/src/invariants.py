"""
Invariant validators for RouteFlow records.

check_endpoints(routes)
    Raise ValueError if any RouteFlow has route[0] != origin or
    route[-1] != destination.  An empty route also fails.

check_nonnegative(routes, tol=1e-9)
    Raise ValueError if any RouteFlow has passengers < -tol.
    Values in [-tol, 0) are treated as float noise and accepted.

check_simple_path(routes)
    Raise ValueError if any route visits an airport more than once.

check_hub_intermediates(routes, hubs)
    Raise ValueError if any interior node of a route is not a hub.

check_max_hub_stops(routes, max_hub_stops=MAX_HUB_STOPS)
    Raise ValueError if any route has more than ``max_hub_stops`` interior
    (hub) stops.  MAX_HUB_STOPS = 2 is the most the hub-and-spoke builder can
    produce: origin -> H(origin) -> H(destination) -> destination.

check_hub_spoke_routes(routes, hubs, max_hub_stops=MAX_HUB_STOPS)
    The three multi-hub guards above, applied together.  This is what the
    pipeline and CLI call on every route set they build (NW-35).

All functions return None on success so callers can use ``assert``
or ignore the return value.
"""
from __future__ import annotations

from typing import Iterable, Optional

from networks import RouteFlow

# Maximum number of interior (hub) stops on any route.  The hub-and-spoke
# builder routes O -> H(O) -> H(D) -> D, i.e. at most two hub stops.  A third
# stop (e.g. O -> hubA -> hubB -> hubC -> D) can only come from a builder bug.
MAX_HUB_STOPS: int = 2


def check_endpoints(routes: Iterable[RouteFlow]) -> None:
    """Validate that every RouteFlow route starts at origin and ends at destination.

    Raises
    ------
    ValueError
        On the first offending record, with a message that includes the
        offending RouteFlow and a human-readable explanation.

    Returns
    -------
    None
        When all records are valid.
    """
    for rf in routes:
        if len(rf.route) == 0:
            raise ValueError(
                f"Endpoint mismatch: empty route for record "
                f"origin={rf.origin!r} destination={rf.destination!r} "
                f"passengers={rf.passengers}; route must have at least one node."
            )
        if rf.route[0] != rf.origin:
            raise ValueError(
                f"Endpoint mismatch: route starts at {rf.route[0]!r} "
                f"but origin is {rf.origin!r}. "
                f"Offending record: {rf}"
            )
        if rf.route[-1] != rf.destination:
            raise ValueError(
                f"Endpoint mismatch: route ends at {rf.route[-1]!r} "
                f"but destination is {rf.destination!r}. "
                f"Offending record: {rf}"
            )
    return None


def check_nonnegative(routes: Iterable[RouteFlow], tol: float = 1e-9) -> None:
    """Validate that every RouteFlow has passengers >= -tol.

    Values in the half-open interval [-tol, 0) are accepted as floating-point
    noise (e.g. -1e-12 arising from weighted DB1B aggregation).  Values below
    -tol are rejected as unphysical.

    Parameters
    ----------
    routes:
        Iterable of RouteFlow records to validate.
    tol:
        Non-negativity tolerance.  Default 1e-9 matches the per-OD tolerance
        used in the passenger conservation test.

    Raises
    ------
    ValueError
        On the first offending record, with a message that includes the
        negative passengers value and the full record.

    Returns
    -------
    None
        When all records are valid.
    """
    for rf in routes:
        if rf.passengers < -tol:
            raise ValueError(
                f"Negative passengers: {rf.passengers} is below tolerance "
                f"-{tol} for record {rf}."
            )
    return None


def check_simple_path(routes) -> None:
    """Validate that no node appears more than once in any route.

    A *simple path* visits each node at most once.  A route like
    (BOS, JFK, BOS) is rejected because BOS appears at both position 0
    and position 2.

    Parameters
    ----------
    routes:
        Iterable of RouteFlow records to validate.

    Raises
    ------
    ValueError
        On the first offending record, with a message that names the
        first repeated node and the full record.

    Returns
    -------
    None
        When all records are valid.
    """
    for rf in routes:
        seen: set = set()
        for node in rf.route:
            if node in seen:
                raise ValueError(
                    f"Simple-path violation: node {node!r} appears more than "
                    f"once in route {rf.route} for record {rf}."
                )
            seen.add(node)
    return None


def check_hub_intermediates(routes, hubs) -> None:
    """Validate that every interior node of every route is a hub.

    Interior (intermediate) nodes are ``route[1:-1]``.  Routes with zero
    or one interior nodes -- including point-to-point two-node routes and
    single-node degenerate routes -- trivially satisfy the constraint.

    Comparison is case-insensitive: hub codes and route node codes are both
    upper-cased before comparison.

    Parameters
    ----------
    routes:
        Iterable of RouteFlow records to validate.
    hubs:
        Collection of hub airport codes (case-insensitive).

    Raises
    ------
    ValueError
        On the first offending record, naming the non-hub interior node
        and the full record.

    Returns
    -------
    None
        When all records are valid.
    """
    hub_upper: set = {h.upper() for h in hubs}
    for rf in routes:
        interior = rf.route[1:-1]
        for node in interior:
            if node.upper() not in hub_upper:
                raise ValueError(
                    f"Hub-intermediate violation: interior node {node!r} is not "
                    f"in hubs {sorted(hub_upper)} for record {rf}."
                )
    return None


def check_max_hub_stops(routes, max_hub_stops: int = MAX_HUB_STOPS) -> None:
    """Validate that no route has more than ``max_hub_stops`` interior nodes.

    Interior nodes are ``route[1:-1]``.  A nonstop route has 0 hub stops,
    O -> H -> D has 1, O -> H1 -> H2 -> D has 2.

    Raises
    ------
    ValueError
        On the first record with more than ``max_hub_stops`` interior nodes,
        or if ``max_hub_stops`` is negative.

    Returns
    -------
    None
        When all records are valid.
    """
    if max_hub_stops < 0:
        raise ValueError(f"max_hub_stops must be >= 0, got {max_hub_stops}")
    for rf in routes:
        n_stops = max(len(rf.route) - 2, 0)
        if n_stops > max_hub_stops:
            raise ValueError(
                f"Max-hub-stops violation: route {rf.route} has {n_stops} "
                f"interior stops, more than the maximum {max_hub_stops}, "
                f"for record {rf}."
            )
    return None


def check_hub_spoke_routes(routes, hubs, max_hub_stops: int = MAX_HUB_STOPS) -> None:
    """Apply the simple-path, hub-intermediate and max-hub-stops checks.

    ``routes`` is materialised once so a generator can be passed.  Raises
    ValueError from the first failing check.
    """
    routes = list(routes)
    check_simple_path(routes)
    check_hub_intermediates(routes, hubs)
    check_max_hub_stops(routes, max_hub_stops)
    return None
