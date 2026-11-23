# Emission species per flight phase (NW-40)

Status: implementation notes, **not a decision record**. No ADR was created or
accepted. The choices flagged "ASSUMPTION" below are the most conservative
reversible options; they are proposed to the user via the NW-40 backlog task
and are candidates for NW-46 sensitivity tests.

## Adjoint dependency (NW-41, pending with the user)

The species list must eventually equal the species the GEOS-Chem adjoint has
sensitivities for. NW-41 (document the adjoint's grid, levels, species, units)
is not done, so the list below is **provisional**:

| Species | Why it is here | Mass basis |
|---|---|---|
| NOx | ozone + nitrate PM2.5 precursor | as NO2 (ICAO EEDB convention) |
| HC | O3 / SOA precursor | mass of HC |
| CO | O3 | mass of CO |
| nvPM | primary PM2.5 (GEMM) | non-volatile PM mass (BC proxy), not number |
| SO2 | sulfate PM2.5 precursor | SO2 |
| SO4 | primary sulfate PM2.5 | particulate sulfate as SO4 |

Adding a species (e.g. NH3, OC, volatile organics, or splitting HC into
adjoint VOC tracers) is **one `flight_emissions.register_species(name, rate_fn,
basis=..., source=...)` call**; the phase split, per-segment aggregation and
long-format writer need no change. Mapping to adjoint tracer names/units is
NW-41/NW-42's job. No open EEDB source exists for NH3 or OC/volatile PM.

## Open sources

* **ICAO Aircraft Engine Emissions Databank v32B** (EASA),
  `edb-emissions-databank_v32B__web_.xlsx`, sha256
  `b4f0f39d41f805c78ed0dcfa642ef0711cae99663b890d80e99f202e1ec44c2b`.
  `project/scripts/build_eedb_extract.py` builds `project/data/eedb_engine_ei.csv`
  (25 engines behind `fleet.BTS_TO_OPENAP`): HC/CO/NOx EI (g/kg), fuel flow (kg/s),
  smoke number, measured nvPM EImass_SL (mg/kg) per LTO mode.
  The extract's fuel-flow, NOx, HC and CO columns equal OpenAP's bundled engine
  table for all 25 engines (tested), so NOx/HC/CO and nvPM come from the same databank version.
* **nvPM**: measured `EImass_SL` (system-loss corrected) for 16/25 engines;
  **FOA3 from smoke number** (Wayson, Fleming & Iovinelli 2009,
  doi:10.3155/1047-3289.59.1.91) for the other 9 (all of A343, B734, B752, B763,
  B772, B773, B788, B789, E190). Provenance is stored per engine
  (`EngineRecord.nvpm_source`).
* **Sulfur**: ASSUMPTION fuel sulfur 600 ppm by mass (reproduces OpenAP's
  1.2 g SO2/kg, attributed there to Barrett et al. 2010, doi:10.1021/es101325r)
  and 2 % of S emitted as sulfate (S(VI)). Parameters of
  `integrate_species(..., fuel_sulfur_ppm=, s6_fraction=)`.

## Phase definition

`LTO` = trajectory rows at or below 3000 ft; `CCD` = climb/cruise/descent above.
Left-Riemann integration, identical to `openap_perf.flight_fuel_nox`; a test
pins fuel and NOx totals equal to it (rel 1e-9).

## Units (pinned in tests)

EEDB gaseous and sulfur EIs: g/kg fuel. EEDB nvPM: **mg/kg fuel** (converted /1000).
Fuel flow: kg/s per engine. All reported masses: kg.

## Known limitations (read before publishing)

1. **No taxi/idle ground phase**: OpenAP trajectories start at brake release,
   so LTO here is take-off + initial climb + final approach/landing. Taxi-out/in
   and APU emissions, which dominate HC/CO/nvPM at the airport, are omitted.
   Needed for local-exposure realism; a follow-up (open ICAO LTO time-in-mode:
   26 min taxi at idle, 0.7 / 2.2 / 4.0 min at T/O, C/O, App — to be confirmed).
2. **nvPM at cruise is extrapolated**: EEDB nvPM is certified at sea level; the
   EI is interpolated at the sea-level-equivalent fuel flow with no altitude
   correction (the CCD nvPM EI is ~0.02-0.06 g/kg across tested aircraft).
3. **FOA3 constants/AFR values were not verified against the primary source**
   (paywalled/unreachable in the offline session). One-off check against the 234
   non-superseded EEDB rows with both SN and measured nvPM: median FOA3/measured
   ratio 1.9 / 1.4 / 0.76 / 0.34 at T/O, C/O, App, Idle (10th-90th percentile
   roughly 0.1-6): FOA3 is a factor-of-several tool. A reviewer must confirm the
   constants before the publication run.
4. **HC for some modern engines is ~0** (EEDB reports HC EI of a few
   hundredths of g/kg at T/O/C/O; e.g. Trent 1000 CCD HC EI ~2e-4 g/kg). This is
   the databank, not a bug, but HC is a weak proxy for the adjoint's VOC tracers.
5. nvPM is **mass** only (no number, no size). SO4 is only the primary sulfate;
   secondary sulfate from SO2 is the atmospheric model's job.
6. Fuel-sulfur and S(VI) fraction are assumptions, not data (see above).

## Wiring status

`network_perf` aggregates per-species/phase masses when `perf()` returns them
(`flight_emissions.make_species_perf()` does). `pipeline.py`, `cli.py`,
`openap_perf.py` and `emissions.py` are **deliberately untouched** (NW-36 is
editing the pipeline concurrently); adding species columns to `segments.csv` /
the manifest and calling `make_species_perf()` from the CLI is a small
follow-up after NW-36 lands (`flight_emissions.species_rows()` already
flattens a result to long format).

## Reproduce

```
uv run --directory project -p 3.11 python project/scripts/build_eedb_extract.py   # downloads + sha256-checks the xlsx
uv run --directory project -p 3.11 pytest -q
```
