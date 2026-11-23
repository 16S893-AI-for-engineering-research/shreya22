# "Under what conditions": answered at market level; a hybrid network is an acceptable result

Status: accepted

Amends the scope of `0001-binary-network-comparison.md` without superseding it.

**Market level.** The question "under what conditions is one structure
better" is answered for each market (directed origin–destination pair) first.
Each market whose routing differs between the two structures gets the fuel,
emissions and proxy exposure attributable to it. Markets are then
characterised by stage length, demand density (passengers per day), detour
ratio of the hub routing, and whether the endpoints are hubs, large non-hubs
or small airports. System-level conditions (number of hubs, fleet,
season) are left to the existing sensitivity axes and are not mapped jointly.
Market level was chosen because it is quicker to implement on the existing
pipeline.

**Hybrid allowed.** If the answer has the form "nonstop when the market meets
condition X, connect otherwise", the network built from that rule is a
valid result and is evaluated with the same pipeline as the two pure
structures. `0001` still holds in that no continuous hub-centricity spectrum
and no fuel-minimising optimiser is built. A hybrid is a small, explicit
rule derived from the market-level results, not an optimisation.

Caveat: attributing network fuel to individual markets is not unique, because
shared legs serve many markets. The attribution method (average cost per
passenger on each leg, or the difference made by removing the market) must
be stated with the results, and it is checked against whole-network reruns
of the hybrid.
