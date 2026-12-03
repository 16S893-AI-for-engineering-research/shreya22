# Decision records

Architecture/design decision records for "Air Quality Impacts of Changing
Airline Network Structures" (16.S893, Shreya Sharma). Recorded during
design interviews with the `grill-with-docs` skill when a choice is costly
to reverse, needs explanation for a future reader, and involves a real
trade-off. See `../CONTEXT.md` for terminology, not decisions.

Numbered oldest first: `NNNN-short-title.md`. Status is `proposed`,
`accepted`, or `superseded` (link to the record that supersedes it).

- [0001](0001-binary-network-comparison.md) &mdash; binary network comparison, not an optimization or a spectrum
- [0002](0002-fleet-assignment-fallback.md) &mdash; fleet-assignment fallback: carrier case study if aircraft-ownership data is unavailable
- [0003](0003-comparison-metric-population-weighted-exposure.md) &mdash; comparison metric: population-weighted exposure, not per-passenger-km burn
- [0004](0004-adjoint-runs-complete-and-prior-art-scope.md) &mdash; GEOS-Chem adjoint runs complete; mortality pipeline is prior art, not the novel contribution
- [0005](0005-geographic-scope-us-primary-eu-stretch.md) &mdash; geographic scope: US primary, EU stretch; global demand data not available at required resolution
- [0006](0006-adjoint-raw-sensitivities-not-health-weighted.md) &mdash; health pipeline: adjoint gives raw sensitivities, CRFs applied separately (unconfirmed)
- [0007](0007-point-to-point-feasibility-cutoff.md) &mdash; point-to-point network: feasibility cutoff by assigned aircraft, not fully connected
- [0008](0008-db1b-not-t100.md) &mdash; US demand data source: BTS DB1B, not T-100
- [0009](0009-p2p-aircraft-from-origin-mix-payload-range-demand-floor.md) &mdash; point-to-point nonstops: origin's aircraft mix, payload-range feasibility, minimum demand
- [0010](0010-national-hubs-2019-carrier-hubs-nearest-single.md) &mdash; national hubs: 2019 carrier hubs, nearest-hub assignment, one hub per itinerary
- [0011](0011-unmapped-aircraft-size-class-fallback.md) &mdash; unmapped aircraft: size-class fallback model by default
- [0012](0012-emission-species-scope-taxi-apu-sulfur.md) &mdash; emission scope: taxi/APU in, fuel sulfur 600 ppm with 2% to sulfate
- [0013](0013-tradeoff-reporting-and-interim-exposure-proxy.md) &mdash; report fuel vs air-quality as a trade-off; interim population-proximity exposure proxy
- [0014](0014-market-level-conditions-hybrid-allowed.md) &mdash; "under what conditions" answered at market level; hybrid network allowed
- [0015](0015-demand-responsive-aircraft-size.md) &mdash; aircraft size responds to leg demand (sensitivity only; headline uses the observed fleet)
- [0016](0016-market-attribution-and-classification-choices.md) &mdash; market attribution by average cost per passenger; large-airport threshold 0.25%; ground emissions split by origin share 0.5
- [0017](0017-hybrid-reference-routing-and-leg-mix.md) &mdash; hybrid: point-to-point is the reference routing; shared legs take the point-to-point mix
- [0018](0018-eu-stretch-dropped.md) &mdash; EU stretch region dropped; scope is US only
- [0019](0019-class-presentation-open-data-version-no-adjoint.md) &mdash; class presentation: open-data version for the instructor, proxy is the final air-quality axis, AI-assisted network side shown
