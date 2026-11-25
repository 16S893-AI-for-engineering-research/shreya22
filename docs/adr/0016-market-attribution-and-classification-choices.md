# Market attribution by average cost per passenger; large-airport threshold; ground emissions split by origin share

Status: accepted

Settles three choices made provisionally in the market-level analysis
(`0014`; backlog NW-59).

**Attribution: average cost per passenger.** Each market is attributed its
passengers' share of every leg it uses: (market passengers on leg / leg
passengers) x leg fuel, emissions and proxy. Totals over markets equal network
totals exactly. This is not unique on shared legs. The alternative,
marginal attribution (rerun the network without the market), was checked on a
33-market sample. Under the observed gauge (the headline, `0015`) the two
agree to rounding, except for two point-to-point markets at about 4e-4.
Under the responsive gauge they differ by a median 3&ndash;13% (max about
50%). Average attribution is kept as the method. Hybrid networks derived from
it are still verified by whole-network reruns (`0014`).

**Large airport.** A non-hub airport is "large" if it originates at least
0.25% of all passengers in the period. Otherwise it is "small". Hubs follow
`0010`. The threshold labels endpoint classes only and does not change any
routing.

**Ground emissions location.** `segments.csv` carries one ground-phase total
per leg. In the market table and the exposure proxy, like the LTO mass, it
is placed with `origin_share = 0.5` at the origin airport and the rest at the
destination. The proxy moves little with this choice (NOx HS/P2P 1.338 to
1.356 for origin_share 1 to 0 at R = 25 km). A per-side ground split, which
the NW-55 ground model can provide, would replace it if a later analysis
needs it.
