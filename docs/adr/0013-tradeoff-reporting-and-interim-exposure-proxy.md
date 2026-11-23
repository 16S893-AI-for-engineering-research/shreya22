# Report a fuel/climate vs air-quality trade-off; interim population-proximity exposure proxy

Status: accepted

**Trade-off, not a single score.** Results are reported as a trade-off. Each
network (hub-and-spoke, point-to-point, and any hybrid, see
`0014-market-level-conditions-hybrid-allowed.md`) is shown on two axes:
fuel burn (climate, CO2-proportional) and air-quality burden. Neither axis is
weighted into the other, and no exchange rate between climate and health is
assumed. Population-weighted exposure (`0003`) remains the air-quality axis
for final results.

**Interim proxy until the adjoint is connected.** The adjoint is deferred
(`0004`, `0006`), so the air-quality axis uses a labelled proxy for now:
airport-level emissions (LTO below 3,000 ft, plus taxi, idle and APU once
implemented) times the WorldPop 2019 population within radius R of the
airport, summed over airports. R = 25 km is the default, with 10 km and 50 km
as sensitivity cases. Cruise emissions get zero weight in the proxy.

What the proxy captures: where near-ground emissions are released and how
many people live close to them. That is the hub-concentration effect.

What it ignores: atmospheric transport and chemistry, the cruise contribution
to surface ozone and PM2.5 (Barrett et al. 2010 find it is large), wind
direction, and nonlinear ozone chemistry. Proxy results must be labelled as
proxy results and must not be presented as exposure or health burden. When
the adjoint is available, the proxy is kept as a comparison and replaced as
the headline axis.

Population: WorldPop unconstrained 1 km 2019 USA, UN-adjusted (CC-BY-4.0),
US only, so Canadian and Mexican population counts as zero.
