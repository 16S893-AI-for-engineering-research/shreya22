# Project terminology

Glossary for "Air Quality Impacts of Changing Airline Network Structures"
(16.S893 project, Shreya Sharma). Definitions agreed during design
interviews with the `grill-with-docs` skill. Implementation choices and
their rationale live in `docs/adr/`, not here.

## Language

**Fixed demand**: The origin&ndash;destination passenger volume, held
constant across the hub-and-spoke and point-to-point comparison. Resolution
is opportunistic — per-flight O&ndash;D counts if available, otherwise the
coarsest resolution the data supports (e.g., annual O&ndash;D pairs).
Routing and aircraft assignment respond to demand; demand itself does not
change between the two scenarios being compared.

**Geographic scope**: US only. The EU stretch was dropped
(`docs/adr/0018-eu-stretch-dropped.md`).
Not global &mdash; route-level origin&ndash;destination passenger demand
at the resolution this project needs is not freely available globally as
a single dataset. See
`docs/adr/0005-geographic-scope-us-primary-eu-stretch.md`.

**Network structure (this project)**: A binary choice between two discrete
network designs &mdash; hub-and-spoke and point-to-point &mdash; built to
serve the same fixed demand. Not a continuous hub-centricity spectrum, and
not the output of a fuel-minimizing optimizer.
_Avoid_: describing this as a "spectrum from hub-consolidated to fully
point-to-point" (see `docs/adr/0001-binary-network-comparison.md`).

**Comparison metric**: Air quality and health outcomes are compared as
population-weighted exposure and health burden, not per-passenger-kilometre
fuel burn or emissions. See
`docs/adr/0003-comparison-metric-population-weighted-exposure.md`.

**Novel contribution (this project)**: Applying an established
emissions-to-mortality pipeline (GEOS-Chem adjoint sensitivities, Turner et
al. ozone and GEMM PM2.5 concentration-response functions) to compare how
hub-and-spoke vs. point-to-point network structures spread emissions
differently in space, for the same fixed demand. The pipeline itself is
prior art, not the contribution &mdash; see
`docs/adr/0004-adjoint-runs-complete-and-prior-art-scope.md`.

**Published results**: Must be reproduced on open data only, even though
development/validation may use proprietary data already in hand. The
proprietary-data run and the open-data run are not assumed to agree. See
`docs/adr/0004-adjoint-runs-complete-and-prior-art-scope.md`.

**US demand data**: BTS DB1B (itinerary-level, 10% ticket sample), not
T-100 (nonstop segment traffic only). See `docs/adr/0008-db1b-not-t100.md`.

**Point-to-point network (construction rule)**: Not fully connected. A
route is served nonstop only if the aircraft assigned to it is
range-feasible for that stage length at the route's payload, and its demand
clears a minimum floor; otherwise it remains connecting even in the
point-to-point scenario. See
`docs/adr/0007-point-to-point-feasibility-cutoff.md` and
`docs/adr/0009-p2p-aircraft-from-origin-mix-payload-range-demand-floor.md`.

**Hub (national scenario)**: An airport that was a real 2019 US carrier hub.
Size alone does not make an airport a hub. A hub-and-spoke itinerary connects
through at most one hub. See
`docs/adr/0010-national-hubs-2019-carrier-hubs-nearest-single.md`.

**Ground emissions**: Taxi, idle and APU emissions at the airport. Included in
the emission totals, alongside the flight-phase LTO and
climb/cruise/descent emissions. See
`docs/adr/0012-emission-species-scope-taxi-apu-sulfur.md`.

**Market**: A directed origin&ndash;destination pair with nonzero fixed demand.
The unit at which "under what conditions is one structure better" is
answered. See `docs/adr/0014-market-level-conditions-hybrid-allowed.md`.

**Hybrid network**: A network built from an explicit market-level rule (e.g.
nonstop if the market meets condition X, otherwise connect via a hub),
evaluated with the same pipeline as the two pure structures. It is not a
point on a hub-centricity spectrum and not an optimiser's output. See
`docs/adr/0014-market-level-conditions-hybrid-allowed.md`.

**Exposure proxy (interim)**: Airport-level (near-ground) emissions times the
population living within a fixed radius of the airport. A stand-in for
population-weighted exposure until adjoint sensitivities are connected. Never
reported as exposure or health burden. See
`docs/adr/0013-tradeoff-reporting-and-interim-exposure-proxy.md`.
_Avoid_: calling proxy results "exposure" or "health impact".

**Trade-off**: Results shown on two separate axes, fuel (climate) and
air-quality burden, with no assumed exchange rate between them.
