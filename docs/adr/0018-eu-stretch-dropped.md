# EU stretch region dropped

Status: accepted

Supersedes the EU part of `0005-geographic-scope-us-primary-eu-stretch.md`.
The project scope is the US only.

The NW-49 data check (Eurostat `avia_par_*`, 2019) found route-level
passenger counts between airport pairs on a segment basis only, with no open
itinerary origin&ndash;destination demand. `0008` rules out segment demand
for the US. Aircraft type is available per airport (`avia_tf_aca`) or by
distance band per country, but not per route. An EU run would need imputed OD
demand and imputed fleet assignment. That makes it a different and weaker
model than the US one, not a second region on the same basis.

The user decided not to pursue it. Revisit only if an open EU OD source is
found, repeating the `0005` check first.
