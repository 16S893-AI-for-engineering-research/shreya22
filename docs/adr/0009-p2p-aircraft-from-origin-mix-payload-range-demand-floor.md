# Point-to-point nonstops: aircraft from the origin's mix, payload-range feasibility, minimum demand

Status: accepted

Follows up the open rule left in `0007-point-to-point-feasibility-cutoff.md`.

**Aircraft assignment (before the feasibility check).** A new point-to-point
nonstop that is not in T-100 gets the aircraft mix the origin airport already
flies in the same stage-length band (T-100 departures from that origin). A
size ladder (smallest type with range and seats) and one representative type
per distance band were considered. Using the origin's own mix keeps the fleet
realistic for that airport, but it can give a thin market an aircraft larger
than its demand would justify. This is the same trade the Eugene&ndash;Bangor
example shows.

**Range feasibility.** An aircraft is range-feasible for a route only if it
can fly that stage length at the payload the route actually carries (route
demand converted to passengers per departure, plus reserves). Nameplate range
is not the test. Range is checked per aircraft type within the mix. Types
that cannot make the trip are removed and the remaining shares renormalised.
If no type in the mix is feasible, the OD pair stays connecting.

**Minimum demand.** A pair whose demand is below a floor stays connecting even
when it is range-feasible. Point-to-point therefore does not mean that every
in-range pair goes nonstop. The floor value is set and recorded in run output
when it is implemented (initially about one passenger per day each way), and
it is varied in the sensitivity analysis.

Consequences: the two scenarios differ less for thin and long pairs by
construction, so state this when giving results. Payload-range needs
performance data beyond OpenAP's nameplate `cruise.range`. The approach used
and its error must be documented when implemented.
