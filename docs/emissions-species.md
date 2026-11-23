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

1. **Taxi/idle and APU are a separate phase (NW-55, ADR 0012), with large uncertainty.**
   OpenAP trajectories start at brake release, so ground emissions are added as phase `GND`
   (see "Ground emissions" below). The APU rates are ICAO's averaged proprietary
   manufacturer data (Doc 9889 says "a large order of uncertainty"); BTS taxi times include
   pushback and queueing; every number is a parameter (`ground_emissions.GroundParams`).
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

## Wiring status (NW-51)

Wired. `cli pipeline` and `cli annual` take `--species all|none|NOx,HC,...`
(default `all` = every species in `flight_emissions.SPECIES`, resolved from the
registry at run time; `none` reproduces the pre-NW-51 output byte for byte).
`perf_cache.CachedPerf(species=...)` supplies per-flight LTO/CCD masses; the
legacy `fuel_kg`/`nox_kg` still come from `openap_perf.flight_fuel_nox`
(bit-identical), and the pipeline refuses (exit 3, nothing written) any segment
where LTO+CCD of fuel or NOx differs from them by more than 1e-9 relative.
`--unmapped-treatment` and `CachedPerf` (cache, prefetch, `--workers`,
`--perf-cache`) work unchanged; the on-disk cache fingerprint includes the species
set, sulfur assumptions and the emission code/data hashes.

Outputs (species runs only; a perf function without species gives the old files):

| File | Content |
|---|---|
| `segments.csv` | the original 8 columns, then `fuel_lto_kg, fuel_ccd_kg, <species>_lto_kg, <species>_ccd_kg ...` (registry order) |
| `segment_species.csv` | long format `structure,origin,dest,species,phase,kg` (`species=fuel` for fuel) via `flight_emissions.species_rows` |
| `pipeline_totals.json` / `.csv` | per structure `species_kg {name: {LTO, CCD}}`, `fuel_phase_kg`; top-level `species` list; CSV rows `<species>_lto_kg` etc. with hub/P2P ratio |
| `manifest.json` | `species` block: names, per-species mass basis + EI source, phase definitions, LTO ceiling, fuel-sulfur / S(VI) assumption, sha256 of `data/eedb_engine_ei.csv`, per aircraft model in the mix: engine, EEDB uid, nvPM source (measured / FOA3), `provisional: true`, limitations |
| `MODEL.txt` | appended species section |
| `annual_totals.*`, annual `manifest.json` | species/phase totals are the sum of the four quarters; hub/P2P ratios of the annual sums |

**EEDB extract extended (NW-51).** The NW-37 size-class fallback models `c550`
(JT15D-4) and `glf6` (BR700-725A1-12) had no row in `data/eedb_engine_ei.csv`
(it covered only `BTS_TO_OPENAP`'s engines), so species runs would have raised
under the default `--unmapped-treatment size_class`. `scripts/build_eedb_extract.py`
now also covers `FALLBACK_OPENAP`'s models (27 engines; the original 25 rows are
unchanged). JT15D-4 has no measured nvPM and reports ONE smoke number (14.1, the
maximum); it is reused for every mode in the FOA3 fallback (upper-bound, flagged in
the CSV `notes` column). BR700-725A1-12 uses the one non-superseded v32B nvPM row
(`01P11BR016`).

Adding a species needs no pipeline change: `register_species(...)` and it appears
in every output, the manifest and `--species all`.

## Ground emissions: taxi, idle and APU (NW-55, ADR 0012)

Status: implementation notes, not a decision record. Ground emissions are phase `GND`,
reported separately from `LTO` and `CCD`; flight-phase numbers, `fuel_kg`, `nox_kg` and the
LTO+CCD balance are unchanged (a test and the national run pin this: all flight columns of
`segments.csv` and `segment_species.csv`, and all pre-existing totals, are identical with ground
on and off). `pipeline_totals.json` carries `ground` (total, taxi, apu) and `all_in`
(flight + ground, explicit) per structure.

| Piece | Source | Where |
|---|---|---|
| Taxi/idle time, per airport | BTS On-Time Performance (Reporting Carrier), `TaxiOut` (gate to wheels-off) and `TaxiIn` (wheels-on to gate), 2019 Jan-Mar, 1.7 M flights, 347 airports; input zip sha256 in `data/taxi_times_2019Q1.sources.json`. Doc 9889 App. 1 Ch. 3 para 6.24 "option A" (measured airport taxi times) | `data/taxi_times_2019Q1.csv`, `scripts/build_taxi_times.py` |
| Taxi time default | ICAO Doc 9889 (2nd ed. 2020) Table 3-A1-1: taxi and ground idle 26 min = 19.0 out + 7.0 in. Used where an airport has fewer than `min_taxi_obs` (30) observations, or `--taxi-source icao` | `GroundParams` |
| Taxi fuel, EIs | EEDB v32B idle point (7 % thrust): fuel flow x engines x time; EIs from the species registry evaluated at the idle flow (NOx/HC/CO/nvPM from EEDB, SO2/SO4 from the 600 ppm / 2 % assumption of ADR 0012) | `data/eedb_engine_ei.csv`, `flight_emissions.integrate_species` |
| APU rates by size group | Doc 9889 Tables 3-A1-6 (fuel), -7 (NOx), -8 (HC), -9 (CO), -10 (tPMmass), kg/h in three modes. All 30 rows are checked against the PDF text by `scripts/build_apu_table.py --pdf` | `data/apu_doc9889.csv` |
| APU times at load | Doc 9889 Table 3-A1-5: start-up 3 min; pre-departure running 3.6 (two-engine) / 5.3 (four-engine) min; main-engine start 35 / 140 s; 15 min after arrival | `GroundParams` |

Doc 9889 copy used: the Wayback capture of `https://www.icao.int/publications/Documents/9889_cons_en.pdf`
(sha256 `8e5e3d1701ded7bf936938d12d090f06f102b8ba3a45eb6d9cdf49c07360502c`); the ICAO URLs tried directly were
not reachable. A reviewer should re-read Tables 3-A1-1 and 3-A1-5..10 in the official copy.

Placement: the departure movement is placed at the segment's origin airport and the arrival movement at its
destination, at the airport coordinates on the ground (`airport_ground.csv` per structure and airport;
`gridding.grid_ground` puts `GND` mass in the lowest level of the cell containing the airport, with the same
conservation ledger as the other phases). Aircraft with no model carry no ground, like they carry no fuel.

Assumptions (all parameters; none is an ADR; flagged for NW-46): all engines at idle for the whole taxi
(`--taxi-engine-fraction` for single-engine taxi); APU runs the Doc 9889 default times everywhere (no gate
power); APU group by seats (midpoint of OpenAP's pax range), `--apu-vintage mean` averages "newer" and "older"
types; the APU's nvPM is Doc 9889's tPMmass (an upper bound, it includes volatile PM); the light-jet fallback
`c550` has no APU while turboprops and pistons mapped to regional-jet models do get a regional-jet APU (an
over-estimate); BTS taxi times are Q1 2019 means over all carriers and runways.

National 2019 Q1 (hub-and-spoke vs point-to-point, `national2019`, `adr0009`): ground adds 6.2 % (P2P) and
7.7 % (HS) to fuel but 35-39 % of all-in HC and 27-31 % of all-in CO (NOx only 2-3 %), so it matters most for
the species that drive local exposure. Hub-and-spoke has 1.39x the P2P ground fuel (more movements, because
of connecting legs) against 1.13x for flight fuel, so including ground moves the all-in HS/P2P fuel ratio from
1.129 to 1.145 and the HC ratio from 1.113 to 1.184.

## Reproduce

```
uv run --directory project -p 3.11 python project/scripts/build_eedb_extract.py   # downloads + sha256-checks the xlsx
uv run --directory project -p 3.11 python project/scripts/build_taxi_times.py     # BTS On-Time zips (about 90 MB), writes data/taxi_times_2019Q1.*
uv run --directory project -p 3.11 --with pypdf python project/scripts/build_apu_table.py --pdf Doc9889.pdf   # checks every APU number
uv run --directory project -p 3.11 pytest -q
```
