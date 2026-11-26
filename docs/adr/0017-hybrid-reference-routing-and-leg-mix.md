# Hybrid network: point-to-point is the reference routing; shared legs take the point-to-point mix

Status: accepted

Applies to hybrid networks built from a market-level rule (`0014`; backlog NW-62).

**Reference routing.** A hybrid rule only chooses between nonstop and hub
connection for markets in its decision set (point-to-point nonstop,
hub-and-spoke connecting). Every other market keeps its **point-to-point**
routing. The hybrid is therefore "point-to-point, except where the rule
connects", and its fuel and proxy changes are measured against the
point-to-point network.

Alternatives considered: give non-decision-set markets their hub-and-spoke
routing (national Q1, observed fleet: &minus;1.18% fuel, &minus;0.60% proxy
for `fuel_led`). Or use "never connect" with hub-and-spoke routing outside
(&minus;0.48% fuel, &minus;1.60% proxy). Both mix the effect of the rule with
the effect of switching the rest of the network. That makes the result
depend on that choice more than on the rule. Point-to-point is the network
the conditions analysis found better for about 97% of affected passengers.

**Leg aircraft mix.** A leg in the hybrid takes the point-to-point aircraft
mix whenever any point-to-point-sourced route uses it. Otherwise it takes the
hub-and-spoke mix. This keeps both pure-network limits exact: an
all-nonstop rule reproduces point-to-point and an all-connect rule
reproduces hub-and-spoke. It is also the source of the small gap (about 1e-5
of totals, observed fleet) between whole-network hybrid totals and the
market-attributed prediction.
