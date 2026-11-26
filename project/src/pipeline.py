"""
pipeline.py — Real data-driven end-to-end pipeline (NW-25).

Public API
----------
run_pipeline(demand_path, hubs, t100_paths, out_dir, perf_fn, *,
             p2p_rule='observed', scale=1.0) -> int
    Run the full comparison pipeline:
      1. Load demand CSV (origin,destination,passengers) and apply scale.
      2. Build P2P and hub-and-spoke routes from the SAME demand.
      3. Verify passenger conservation (abs 1e-9) and route invariants.
         REFUSE (non-zero return, nothing written) on failure.
      4. Build aircraft mix via fleet.aircraft_mix over the airports in routes.
      5. Compute network_perf for each structure using perf_fn.
      6. Write outputs to out_dir (atomically via tempdir).

    Returns 0 on success, non-zero on failure (nothing written to out_dir).

p2p_rule options
----------------
'adr0009'  : (NW-33, ADRs 0007/0009) P2P is CONSTRUCTED from demand, not copied from
             T-100: a directed OD is nonstop only if its demand clears
             ``p2p_params.floor_pax_per_day`` and at least one aircraft type of its
             mix (own T-100 mix, else the origin's mix in the same stage-length
             band) can fly the stage at the payload it carries plus reserves
             (payload_range); infeasible types are dropped and shares renormalised;
             otherwise the OD connects through ONE hub.  See p2p_rule.py.
'all'      : every OD pair gets a nonstop in the P2P scenario (existing behaviour).
'observed' : a nonstop is only built if that *directional* segment appears in
             the T-100 mix (both (O,D) and (D,O) must exist; one-way is enough for
             that direction).  OD pairs without a nonstop are connected through the
             nearest hub in the P2P scenario.  forced_connections counts the number
             of OD pairs forced to connect.
Default: 'observed' (per ADR 0007).

hub_routing options (NW-54, ADR 0010)
-------------------------------------
'single' (default): every hub-and-spoke itinerary connects through at most
           ONE hub; if O or D is a hub the leg is nonstop.  When H(O) != H(D)
           the single hub is chosen by ``single_hub_choice`` ('min_detour'
           default: the one of the two minimising d(O,h)+d(h,D); 'origin';
           'destination').  Also used for the connecting itineraries of the
           P2P scenario.
'two':     the pre-NW-54 rule O -> H(O) -> H(D) -> D, kept for sensitivity.

Outputs in out_dir (no timestamps, no absolute paths, byte-identical across runs)
----------------------------------------------------------------------------------
pipeline_totals.json   per structure: passengers, passenger_legs, flights,
                       fuel_kg, nox_kg, unmapped_share, missing_segment_count,
                       missing_segment_passengers, by_class (NW-37: flights,
                       fuel_kg, nox_kg and flight/fuel/nox shares for each of
                       exact, proxy, fallback, unmapped).
                       Top-level: scaled (bool), scale_factor, p2p_rule,
                       unmapped_treatment.
pipeline_totals.csv    long-form: structure, metric, value, hub_over_p2p_ratio
                       (includes {flight,fuel,nox}_share_<class> rows).
fleet_mapping.csv      NW-37: per BTS code in the region mix: class, OpenAP
                       model used, T-100 departures, description of the rule.
segments.csv           per structure per directed segment:
                       structure, origin, dest, passengers, flights,
                       fuel_kg, nox_kg, unmapped_share
                       [+ NW-51, only when species are reported: fuel_lto_kg,
                       fuel_ccd_kg, then <species>_lto_kg, <species>_ccd_kg for
                       every species, in registry order]
                       [+ NW-55, ground runs: fuel_gnd_kg, <species>_gnd_kg after the species
                       columns: ground emissions of the flights on the segment, departure side
                       at the origin + arrival side at the destination]
                       [+ NW-56, leg_mix='fill' (default): last column
                       mix_source = t100 | origin_band | fallback; legs that
                       stay unpriced have no row].
airport_ground.csv     NW-55 (ground runs only): per structure and airport the movements and the
                       ground (taxi/idle + APU, phase GND) fuel and species masses, with the
                       taxi / APU split and the taxi-time source.
segment_species.csv    NW-51 (species runs only): long format
                       structure, origin, dest, species, phase, kg
                       (species 'fuel' = fuel; phase LTO | CCD).
manifest.json          sha256 of inputs and outputs; parameters; p2p_rule;
                       forced_connections; missing_segments list; scale_factor;
                       NW-51: 'species' block (names, per-species mass basis and
                       emission-index source, phase definition, fuel-sulfur
                       assumption, EEDB extract hash, engine + nvPM provenance
                       per aircraft model in the region mix).
MODEL.txt              Accurate model description (see _MODEL_TEXT constant).

National-scale accounting (NW-36)
---------------------------------
Nothing is dropped silently.  Demand OD pairs with an endpoint that has no
airport coordinates are excluded (they cannot be routed) and counted;
T-100 segments with zero/NaN load factor are removed from the mix (so they are
not an "observed" nonstop) and listed; demand airports with no T-100 passenger
segment and the passenger-legs on segments absent from the mix are measured.
All of it is written to coverage.json and summarised in manifest['coverage'].

Per-species emissions (NW-51)
-----------------------------
If the perf function also returns ``fuel_phase_kg`` and ``species_kg`` (see
flight_emissions.make_species_perf / perf_cache.CachedPerf(species=...)),
network_perf aggregates them and this module writes them: per segment
(segments.csv, segment_species.csv), per structure (pipeline_totals.json/csv:
``species_kg`` {name: {LTO, CCD}} and ``fuel_phase_kg``) and the provenance in
manifest.json.  The species SET always comes from the registry
(flight_emissions.SPECIES) via the perf function; nothing here names a species
(except 'NOx', cross-checked against the legacy nox_kg when present).  The
species list is PROVISIONAL until NW-41 documents the adjoint's species.
``run_pipeline(species=...)``: None = whatever the perf function reports;
a tuple = assert that exactly this set is reported.  LTO + CCD of fuel and NOx
must reproduce fuel_kg / nox_kg (rel 1e-9) or the run is refused (exit 3).
A perf function without species gives the pre-NW-51 outputs byte for byte.

Perf function caching
---------------------
The caller is responsible for wrapping perf_fn with their desired cache.
The pipeline itself does NOT add a second layer of caching on top of
whatever cache the caller provides.  For the CLI integration, a
(aircraft, rounded_distance) cache is built in the CLI layer.
Distance is rounded to the nearest 10 nm before caching in the CLI wrapper.

Missing segments
----------------
Segments in routes but absent from the mix are reported in
manifest['missing_segments'] and in missing_segment_count.  They are never
silently dropped.  The pipeline still returns 0 and writes outputs (the
incomplete fuel results are clearly labelled via unmapped_share and
missing_segment_count).  A caller can inspect these fields to decide whether
to treat the result as incomplete.

Unmapped aircraft (NW-37)
-------------------------
BTS aircraft codes fall in four classes (fleet.mapping_class):
exact / proxy (BTS_TO_OPENAP has an OpenAP model), fallback (no OpenAP model,
but a size-class fallback model from fleet.FALLBACK_OPENAP), and unmapped
(no model used).  ``unmapped_treatment`` selects the rule:
  'size_class' (default): codes mapped to None use their fallback model, so
                 their departures carry fuel and NOx; 'unmapped' then only
                 holds codes absent from every table.
  'exclude'    : the pre-NW-37 behaviour, kept as a lower-bound sensitivity:
                 codes mapped to None carry no fuel.
When perf_fn returns None for an aircraft code, that code's departure share
is excluded from the fuel sum and reported as unmapped_share per segment and
as a network-level departure-weighted average.  Either way every departure
is counted: per structure, ``by_class`` gives flights, fuel and NOx (and
their shares) for each class and sums to the totals.  perf_fn must agree with
the treatment (use fleet.openap_code(code, treatment)); a mismatch raises.
Passengers on segments absent from the T-100 mix are reported as
missing_segment_passengers (their flights cannot be computed).

Scale
-----
The demand passengers are multiplied by scale before routing.  Default 1.0
(no scaling).  The demand CSV written by db1b.py is ALREADY multiplied by 10
(DB1B is a 10% ticket sample; db1b.SAMPLE_SCALE), so do NOT pass scale=10.0
for it: that would scale twice (x100).  scale exists only for sensitivity
runs.  The manifest records both scaled (bool: scale != 1.0) and scale_factor.
"""
from __future__ import annotations

import csv
import hashlib
import json
import pathlib
import shutil
import tempfile
from collections import defaultdict
import math
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from networks import (
    ODDemand,
    RouteFlow,
    load_demand,
    build_routes_point_to_point,
    build_routes_hub_spoke,
    HUB_ROUTINGS,
    SINGLE_HUB_CHOICES,
)
from invariants import check_endpoints, check_hub_spoke_routes, check_nonnegative
import p2p_rule as _p2p_rule
import leg_mix as _leg_mix
import lf_guard as _lf_guard
import ground_emissions as _ground
import gauge as _gauge
import hybrid as _hybrid
from payload_range import RangeModel as _RangeModel
from fleet import (
    load_t100, aircraft_mix, BTS_TO_OPENAP, FALLBACK_OPENAP, MAPPING_CLASSES,
    UNMAPPED_TREATMENTS, mapping_class, openap_code,
)
from network_perf import network_perf, segment_loads
import flight_emissions as _fe
import distance as _distance_module
from distance import distance_nm as _distance_nm
from scaling import (
    split_by_coordinates,
    drop_degenerate_segments,
    fleet_coverage,
    leg_coverage,
    needed_perf_pairs,
)

LEG_MIXES = ("fill", "t100")
LEG_MIX_FALLBACKS = ("network", "exclude")   # NW-46: 'exclude' drops the network-band tier of the fill
GAUGES = _gauge.GAUGES
# NW-60: default stays 'observed' (the pre-NW-60 outputs) until the responsive rule is reviewed;
# switching the default is this one constant.
DEFAULT_GAUGE = "observed"
STRUCTURES = ("both", "hybrid")       # NW-62: 'hybrid' = the two pure networks plus the hybrid network
DEFAULT_STRUCTURE = "both"

# ── Type aliases ─────────────────────────────────────────────────────────────
_PerfFn = Callable[[str, float], Optional[Dict]]

# ── Model description text (written to MODEL.txt) ────────────────────────────
_MODEL_TEXT = """\
MODEL DESCRIPTION — pipeline.py NW-25
======================================

What is modelled
----------------
* Aircraft performance: OpenAP synthetic flight trajectories (WRAP kinematic
  model) integrated with FuelFlow and Emission models.  Each flight is
  synthesised at 80% MTOW (mass_fraction=0.8), no wind, standard atmosphere,
  level climb-cruise-descent profile.
* Fleet assignment: T-100 Domestic Segment data provides per-directional-
  segment departure shares by BTS aircraft type code.  These shares are used
  as fractional weights when aggregating per-flight fuel and NOx.
* Flight counts: fluid (fractional) — flights = passenger_load /
  (seats_per_departure × load_factor).  No integer rounding is applied.
* Passenger routing: hub-and-spoke assigns each airport to a hub; point-to-
  point assigns each OD pair a nonstop (rule 'all') or falls back to the hub
  for pairs absent from the T-100 mix (rule 'observed', default, per ADR 0007).
* Synonym models: some aircraft types in BTS_TO_OPENAP map to OpenAP synonym
  models (e.g. b38m→b737 for trajectory, b39m→b38m for drag polar).  These
  are explicit approximations documented in fleet.py.
* Distance: great-circle (haversine) distance in nautical miles between
  airport reference points from OurAirports.com.
* Demand: the input CSV from db1b.py is DB1B (a 10% ticket sample) already
  multiplied by 10 to approximate full volume; this pipeline does not scale
  it again (scale_factor in the manifest is 1.0 unless set for a sensitivity
  run).  The x10 is a sampling assumption, not a measured count.
* Hub assignment (hub_assign option, default 'nearest'): each non-hub airport
  is assigned to its nearest hub by great-circle distance (haversine_nm);
  ties broken by hub-list order.  Mode 'first' reproduces pre-NW-27 behaviour
  (every non-hub maps to the first hub in the list).

  MODELLING CHOICE — not covered by an ADR:
  Nearest-hub assignment minimises each airport's great-circle distance to
  its hub, which is a simple geometric proxy for routing convenience.  It is
  NOT a claim that nearest-hub is operationally optimal or that airlines use
  proximity as the primary criterion for spoke-hub pairing.  Factors such as
  slot availability, alliance membership, and directional traffic flows are
  not considered.  This choice is a prototype modelling decision and should
  not be interpreted as a research finding.
* Point-to-point construction (p2p_rule 'adr0009'; ADRs 0007 and 0009, NW-33):
  P2P is a CONSTRUCTED scenario, not a copy of today's T-100 nonstops.  For each
  directed OD pair:
    1. demand below the floor (default 1 passenger/day each way = 90 per Q1
       period) stays CONNECTING;
    2. the aircraft mix is the OD's own T-100 mix if that segment is flown, else
       the origin's T-100 mix in the same stage-length band (great-circle nm,
       bands <250, 250-500, 500-750, 750-1000, 1000-1500, 1500-2000, 2000-2500,
       2500-3500, >=3500); no mix -> connecting;
    3. each type is kept only if it can fly the stage at the payload the route
       carries plus reserves (below); the other types are dropped and shares
       renormalised; none left -> connecting (the Eugene-Bangor case);
    4. connecting pairs use ONE hub (hub_routing/single_hub_choice).  Unlike
       hub-and-spoke, a P2P pair that touches a hub is forced through a hub
       stop where one exists (otherwise the nonstop that failed the test would
       return); a hub's own spoke has no other hub and stays nonstop.
  Payload range (payload_range.py; nameplate cruise.range is NOT used).  OpenAP
  gives MTOW, OEW, MFC, MLW and a per-flight fuel model but no payload-range
  diagram, so data/payload-range/openap_fuel_grid.json tabulates the pipeline's
  OWN fuel model (openap_perf.flight_fuel_nox) over a grid of stage length and
  mass.  A type flies stage R at payload P iff OEW+P+reserve+trip <= MTOW,
  trip+reserve <= MFC and OEW+P+reserve <= MLW, with trip fuel at the mean mass
  (OpenAP burns at constant mass).  Reserve = 200 nm alternate + 45 min hold
  (14 CFR 121.639 domestic; the alternate distance is an assumption).  Payload
  = seats x load factor x 92.5 kg per passenger with bags (174 lb passenger +
  30 lb bag, FAA AC 120-27F Appendix E; passengers only, no belly cargo).
  Error: table interpolation is within 3.6 % worst case and 0.1 % median of
  direct OpenAP fuel (interpolation_validation in the table); the range model
  is a documented estimate, not a performance-manual diagram.  The share of
  REAL T-100 departures it calls infeasible is reported in
  manifest p2p_construction.validation (lower = less restrictive).
  MODELLING CHOICES not covered by an ADR (parameters of p2p_params, flagged
  for review in backlog NW-33; NW-46 varies them): band edges, floor value and
  period, payload per passenger, alternate distance, contingency, the use of
  the segment load factor as payload load factor, and the demand floor
  applied per directed OD.  Consequence stated by ADR 0009: thin and long
  pairs stay connecting in both scenarios, so the two scenarios differ less
  for them by construction.
* Hub routing (hub_routing option, default 'single'; ADR 0010, NW-54): every
  hub-and-spoke itinerary connects through AT MOST ONE hub.
    - O or D is itself a hub: nonstop (no hub stop).  A hub-to-spoke leg can
      therefore serve a spoke assigned to a different hub; the nearest-hub map
      alone would not contain that leg.
    - H(O) == H(D): O -> H -> D.
    - H(O) != H(D): the itinerary connects at ONE of the two hubs, chosen by
      single_hub_choice (default 'min_detour').
  The ADR left open which of the two hubs is used.  MODELLING CHOICE - not
  covered by an ADR (proposed in backlog NW-54, reversible by option):
  'min_detour' picks the hub h in {H(O), H(D)} minimising the great-circle
  path d(O,h) + d(h,D), exact ties to the hub earlier in the hub list.  It is
  the choice that keeps passenger-distance closest to direct, it does not
  depend on direction (O->D and D->O use the same hub) and it needs no
  traffic data.  Alternatives 'origin' and 'destination' (always H(O) or
  always H(D)) are available for the sensitivity analysis, as is
  hub_routing='two' (the earlier spoke-hub-hub-spoke chaining).  The same
  routing is used for the connecting itineraries of the P2P scenario.
  The recorded choice is in manifest.json / pipeline_totals.json (hub_routing,
  single_hub_choice).  Hub list: pass --hubs national2019 for the 2019 US
  carrier hubs (data/national-hubs-2019, sources in sources.csv).

What is NOT modelled
--------------------
* Integer flight counts (fractional equivalents only).
* Schedules, departure times, or slot constraints.
* Passenger exposure, health impacts, or population weighting.
* Weather, winds, actual flight paths, or actual fuel burn from FDR data.
* Airport congestion, gate limitations, or turnaround time.
* Revenue management, pricing, or passenger choice behaviour.
* Connecting passenger minimum connection time or missed connections.
* Aircraft availability, maintenance, or network feasibility constraints.

Limitations to note
-------------------
* Fluid flight counts can be physically implausible for thin routes (e.g.,
  0.003 flights on a route with 0.5 passengers and 150-seat aircraft).
* The T-100 mix reflects what was actually operated, not what would be
  optimally assigned; proxy mappings (e.g., CRJ-200 → crj9) introduce
  known over-estimates of per-flight fuel burn.
* Legs with no T-100 mix (leg_mix, NW-56).  A routed leg that no carrier flew
  nonstop (typically the hub<->spoke legs that nearest-hub assignment creates,
  and the connecting legs of the constructed P2P network) has no T-100 mix.
  Under leg_mix='fill' (default) it gets one by the ADR 0009 aircraft-assignment
  logic (leg_mix.py, reusing p2p_rule): the origin's T-100 departures in the
  same stage-length band, pooled by type; types that cannot fly the leg at its
  payload (payload-range, ADR 0009) are dropped and shares renormalised; if the
  origin has no feasible type in the band, the same pool over all origins
  ('fallback': DOCUMENTED FALLBACK, not recorded in an ADR, proposed for
  review); if that is empty too the leg is 'unpriced' (zero fuel, listed in
  coverage.json legs.<structure>.unpriced_segments, counted in
  missing_segment_passengers).  Every leg's source (t100 / origin_band /
  fallback / unpriced) is the last column of segments.csv and the
  by_mix_source block of coverage.json.  The pooled load factor and seats per
  departure describe the pool, not the leg.  leg_mix='t100' reproduces the
  earlier outputs byte for byte (those totals are lower bounds for any
  structure with unflown legs).  Why: unfilled legs were 13.2% of national
  hub-and-spoke passenger-legs and flipped the sign of the fuel ratio.
* Load-factor guard (lf_floor, min_seats_per_departure, NW-57; lf_guard.py).
  flights = passengers / (seats per departure x load factor) used each
  segment's observed T-100 LF, so a tiny-sample segment (TTN->PHL, 2019 Q1: 5
  departures, 2 passengers) needed 205,600 flights for the 82,240 hub-and-spoke
  passengers routed onto it.  Rule: effective LF = max(observed, lf_floor) and
  effective seats = max(observed, min_seats_per_departure), defaults 0.5 and 10;
  hence flights per passenger <= 1/(lf_floor x min seats) = 0.2 on EVERY segment
  (the realised maximum is in coverage.json lf_guard).  The floored values are
  also what the ADR 0009 payload-range test sees.  The floors only lower
  flights and fuel; lf_floor=0 and min seats=0 reproduce the earlier outputs.
  PROPOSED modelling choice (no ADR), reversible, both parameters varied in the
  NW-46 sensitivity axis 'lf_guard'.  The floor is not a measurement; the share of
  passenger-legs it touches is reported per structure so its reach is visible.
* Aircraft with no OpenAP model (unmapped_treatment, NW-37).  About 12% of
  national Q1-2019 departures (turboprops, pistons, helicopters, business
  jets, 717/MD-80/MD-90/MD-11) have no OpenAP model.  Treatment 'size_class'
  (default) gives each such code an explicit fallback OpenAP model chosen by
  size class (fleet.FALLBACK_OPENAP, one-line justification per code in
  fleet.FALLBACK_NOTES), so those departures carry fuel and NOx instead of
  dropping out of national totals.  Treatment 'exclude' reproduces the older
  behaviour (fuel and NOx of those departures set to zero) and is the lower
  bound.  The fallback is a size proxy, not a measurement: it is biased
  UPWARD for pistons, helicopters and 9-seat turboprops (the smallest OpenAP
  model, a light jet, burns far more than they do) and approximately right
  for the 717/MD-80/MD-90 class.  Codes absent from every table keep class
  'unmapped' (size unknown; no model invented) and carry no fuel.
  Every departure is counted: pipeline_totals reports flights, fuel and NOx
  (and shares) for exact / proxy / fallback / unmapped aircraft per
  structure; they sum to the totals.  Passengers on segments missing from the
  T-100 mix are reported as missing_segment_passengers.
  MODELLING CHOICE - not covered by an ADR: the size-class rule is proposed
  for review (backlog NW-37) and is reversible with unmapped_treatment=exclude;
  run both for a sensitivity bound.  See fleet_mapping.csv for the per-code
  class and model used in this run.
* Results are outputs of a modelled prototype, not research findings.
  No claim is made that hub-and-spoke is better or worse than point-to-point;
  the two scenarios differ by design (routing structure, not efficiency intent).
"""


def _market_large_share() -> float:
    from market import DEFAULT_LARGE_SHARE            # lazy: market imports pipeline
    return DEFAULT_LARGE_SHARE


# ── Conservation check (same as cli.py _check_conservation) ──────────────────

def _check_conservation(
    demand: List[ODDemand],
    routes: List[RouteFlow],
    tol: float = 1e-9,
) -> Optional[str]:
    """Return None if passengers are conserved per OD, else an error string."""
    od_demand: Dict[tuple, float] = defaultdict(float)
    for rec in demand:
        od_demand[(rec.origin, rec.destination)] += rec.passengers

    od_routes: Dict[tuple, float] = defaultdict(float)
    for r in routes:
        od_routes[(r.origin, r.destination)] += r.passengers

    for od, expected in od_demand.items():
        got = od_routes.get(od, 0.0)
        if abs(got - expected) > tol:
            return (
                f"Conservation failure for OD {od}: "
                f"routes sum to {got}, demand is {expected} "
                f"(abs diff {abs(got - expected):.3e} > tol {tol:.3e})"
            )
    return None


# ── SHA-256 helper ─────────────────────────────────────────────────────────────

def _sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


# ── Passenger leg counter ──────────────────────────────────────────────────────

def _routed_legs(routes: List[RouteFlow]) -> List[Tuple[str, str]]:
    """Distinct directed legs traversed by routes (carrying demand)."""
    segs = set()
    for rf in routes:
        p = rf.route
        for i in range(len(p) - 1):
            segs.add((p[i], p[i + 1]))
    return sorted(segs)


def _by_mix_source(routes: List[RouteFlow], sources: Dict[Tuple[str, str], str]) -> Dict:
    """Segments and passenger-legs per mix source (t100 / origin_band / fallback / unpriced)."""
    loads = segment_loads(routes)
    out = {s: {"segments": 0, "passenger_legs": 0.0} for s in _leg_mix.SOURCES}
    for sg, pax in loads.items():
        o = out[sources[sg]]
        o["segments"] += 1
        o["passenger_legs"] += pax
    tot = sum(v["passenger_legs"] for v in out.values())
    for v in out.values():
        v["passenger_leg_share"] = (v["passenger_legs"] / tot) if tot > 0 else 0.0
    return out


def _passenger_legs(routes: List[RouteFlow]) -> float:
    """Total passenger-legs = sum over routes of passengers × (len(route)-1)."""
    total = 0.0
    for r in routes:
        n_legs = len(r.route) - 1
        total += r.passengers * n_legs
    return total


# ── P2P route builder with 'observed' rule ────────────────────────────────────

def _build_p2p_observed(
    demand: List[ODDemand],
    hubs: List[str],
    observed_segs: Set[Tuple[str, str]],
    hub_kwargs: Optional[Dict] = None,
) -> Tuple[List[RouteFlow], int]:
    """Build P2P routes, falling back to hub routing when nonstop is absent.

    Parameters
    ----------
    demand:
        List of ODDemand records.
    hubs:
        Hub airport codes (used for fallback routing).
    observed_segs:
        Set of (origin, dest) directed segments observed in the T-100 mix.

    Returns
    -------
    (routes, forced_connections) where forced_connections is the number of
    OD pairs that were routed through a hub instead of nonstop.
    """
    routes: List[RouteFlow] = []
    forced: int = 0
    hs_routes_map: Dict[Tuple[str, str], RouteFlow] = {}

    # Build hub-spoke routes lazily for forced pairs
    # We do it per OD to avoid building all HS routes upfront (reuse logic)
    for rec in demand:
        seg = (rec.origin, rec.destination)
        if seg in observed_segs:
            # Nonstop observed: use direct route
            routes.append(RouteFlow(
                rec.origin, rec.destination,
                (rec.origin, rec.destination),
                rec.passengers,
            ))
        else:
            # Force through hub: re-use hub-and-spoke routing for this OD
            forced += 1
            # build_routes_hub_spoke for a single OD record
            single_hs = build_routes_hub_spoke([rec], hubs=hubs, **(hub_kwargs or {}))
            routes.extend(single_hs)

    return routes, forced



# ── NW-51: per-species wiring helpers ────────────────────────────────────────

_PHASE_DESCRIPTION = {
    "LTO": "trajectory rows at or below flight_emissions.LTO_CEILING_FT (3000 ft): take-off, "
           "initial climb, final approach and landing; NO taxi/idle/APU (OpenAP trajectories "
           "start at brake release)",
    "CCD": "climb, cruise and descent above the LTO ceiling",
}
_GND_DESCRIPTION = (
    "GND (NW-55, ADR 0012; ground runs only): taxi/idle (all engines at the EEDB idle point for the "
    "airport's BTS mean taxi-out / taxi-in time, ICAO default 19.0 / 7.0 min where unobserved) plus "
    "APU (ICAO Doc 9889 App. 1 to Ch. 3 Tables 3-A1-5..10 by aircraft size group), departure side "
    "at the origin airport, arrival side at the destination airport; reported separately from LTO and CCD")
_SPECIES_LIMITATIONS = [
    "species list is PROVISIONAL until NW-41 documents the GEOS-Chem adjoint's species",
    "no taxi/idle/APU phase: HC, CO and nvPM at the airport are understated",
    "nvPM is mass only; at cruise it is the sea-level certification EI at sea-level-equivalent fuel flow",
    "FOA3 nvPM constants not re-verified against the primary source; fuel sulfur (600 ppm) and "
    "S(VI) fraction (2 %) are assumptions (NW-46 sensitivity)",
]


class _SpeciesError(Exception):
    def __init__(self, rc: int, msg: str) -> None:
        super().__init__(msg)
        self.rc = rc


def _rel_close(a: float, b: float, rel: float = 1e-9, abs_tol: float = 1e-9) -> bool:
    return math.isclose(a, b, rel_tol=rel, abs_tol=abs_tol)


def _resolve_species(
    requested: Optional[Sequence[str]],
    perfs: Dict[str, Dict],
) -> Optional[Tuple[str, ...]]:
    """Species names of this run, or None for a legacy (fuel/NOx only) run.

    The names are what the perf function reported; they must all be in the
    registry (flight_emissions.SPECIES: no provenance, no output) and, if
    *requested* is given, equal to it.  Raises _SpeciesError.
    """
    reported: Set[str] = set()
    for res in perfs.values():
        reported |= set(res.get("total_species_kg", {}))
    any_fuel = any(res["total_fuel_kg"] > 0.0 for res in perfs.values())
    if requested is not None:
        req = tuple(requested)
        if len(set(req)) != len(req) or not req:
            raise _SpeciesError(2, f"species must be non-empty and distinct; got {req!r}")
        unknown = [n for n in req if n not in _fe.SPECIES]
        if unknown:
            raise _SpeciesError(2, f"unknown species {unknown}; registered: {sorted(_fe.SPECIES)}")
        if reported != set(req) and (reported or any_fuel):
            raise _SpeciesError(
                2, f"requested species {sorted(req)} but the perf function reported "
                   f"{sorted(reported)}")
        return req
    if not reported:
        return None
    unknown = sorted(reported - set(_fe.SPECIES))
    if unknown:
        raise _SpeciesError(
            2, f"perf function reported species {unknown} that are not in the registry "
               f"(no emission-index provenance); registered: {sorted(_fe.SPECIES)}")
    return tuple(n for n in _fe.SPECIES if n in reported)


def _check_phase_balance(perfs: Dict[str, Dict], names: Tuple[str, ...]) -> None:
    """LTO + CCD must reproduce the scalar fuel_kg / nox_kg, per segment and in total."""
    for label, res in perfs.items():
        for (o, d), seg in res["segments"].items():
            fp = seg.get("fuel_phase_kg", {})
            if not _rel_close(sum(fp.values()), seg["fuel_kg"]):
                raise _SpeciesError(
                    3, f"{label} segment {o}->{d}: LTO+CCD fuel {sum(fp.values())!r} != "
                       f"fuel_kg {seg['fuel_kg']!r}")
            if "NOx" in names:
                nx = sum(seg.get("species_kg", {}).get("NOx", {}).values())
                if not _rel_close(nx, seg["nox_kg"]):
                    raise _SpeciesError(
                        3, f"{label} segment {o}->{d}: LTO+CCD NOx {nx!r} != nox_kg {seg['nox_kg']!r}")
        if not _rel_close(sum(res["total_fuel_phase_kg"].values()), res["total_fuel_kg"]):
            raise _SpeciesError(3, f"{label}: LTO+CCD fuel total != total_fuel_kg")


def _species_totals(res: Dict, names: Tuple[str, ...]) -> Tuple[Dict, Dict]:
    """(species_kg, fuel_phase_kg) totals of one structure, zero-filled, fixed order."""
    sp = {n: {ph: float(res["total_species_kg"].get(n, {}).get(ph, 0.0)) for ph in _fe.PHASES}
          for n in names}
    fp = {ph: float(res["total_fuel_phase_kg"].get(ph, 0.0)) for ph in _fe.PHASES}
    return sp, fp


def _species_columns(names: Tuple[str, ...]) -> List[str]:
    cols = [f"fuel_{ph.lower()}_kg" for ph in _fe.PHASES]
    for n in names:
        cols += [f"{n}_{ph.lower()}_kg" for ph in _fe.PHASES]
    return cols


def _ground_columns(names: Tuple[str, ...]) -> List[str]:
    return ["fuel_gnd_kg"] + [f"{n}_gnd_kg" for n in names]


def _ground_totals(res: Dict, names: Tuple[str, ...]) -> Dict:
    """Zero-filled, fixed-order ground totals of one structure: total, taxi and APU."""
    tg = res["total_ground"]

    def part(d: Dict) -> Dict:
        return {"fuel_kg": float(d["fuel_kg"]),
                "species_kg": {n: float(d["species_kg"].get(n, 0.0)) for n in names}}
    out = part(tg)
    out["taxi"] = part(tg["taxi"])
    out["apu"] = part(tg["apu"])
    return out


def _check_ground(perfs: Dict[str, Dict], names: Optional[Tuple[str, ...]], ground) -> None:
    """Ground species must equal the run's species; segments, airports and totals must agree."""
    if names is None:
        raise _SpeciesError(2, "ground emissions need a species run (the perf function reported no species)")
    gsp = getattr(ground, "species", None)
    if gsp is not None and tuple(gsp) != tuple(names):
        raise _SpeciesError(2, f"ground species {tuple(gsp)} differ from the run's species {tuple(names)}")
    for label, res in perfs.items():
        tg = res["total_ground"]["fuel_kg"]
        seg = math.fsum(s_["ground"][k]["fuel_kg"] for s_ in res["segments"].values() for k in ("dep", "arr"))
        apt = math.fsum(a["fuel_kg"] for a in res["ground_by_airport"].values())
        if not (_rel_close(seg, tg) and _rel_close(apt, tg)):
            raise _SpeciesError(3, f"{label}: ground fuel not additive (segments {seg!r}, airports {apt!r}, "
                                   f"total {tg!r})")


def _species_manifest(
    names: Tuple[str, ...],
    perf_fn: _PerfFn,
    fleet_rows: List[Dict],
    ground=None,
) -> Dict:
    """Species block of manifest.json: list, EI provenance, assumptions, engines."""
    cfg_fn = getattr(perf_fn, "emission_config", None)
    cfg = cfg_fn() if callable(cfg_fn) else None
    params = {k: v for k, v in cfg.items() if k != "species"} if cfg else None
    engines: List[Dict] = []
    seen: Set[str] = set()
    for r in fleet_rows:
        ac = r["openap"]
        if not ac or ac in seen or r["t100_departures"] <= 0.0:
            continue
        seen.add(ac)
        try:
            rec = _fe.engine_record_for(ac)
            engines.append({"openap": ac, "engine": rec.name, "eedb_uid": rec.uid,
                            "nvpm_source": rec.nvpm_source, "nvpm_uid": rec.nvpm_uid or None})
        except KeyError as exc:
            engines.append({"openap": ac, "engine": None, "eedb_uid": None,
                            "nvpm_source": None, "nvpm_uid": None, "error": str(exc)})
    engines.sort(key=lambda e: e["openap"])
    eedb_csv = pathlib.Path(__file__).resolve().parent.parent / "data" / "eedb_engine_ei.csv"
    return {
        "names": list(names),
        "provisional": True,
        "provisional_note": "species list is provisional until NW-41 documents the adjoint's species",
        "registry": {n: {"basis": _fe.SPECIES[n].basis, "source": _fe.SPECIES[n].source}
                     for n in names},
        "phases": {**_PHASE_DESCRIPTION, **({"GND": _GND_DESCRIPTION} if ground is not None else {})},
        "lto_ceiling_ft": _fe.LTO_CEILING_FT,
        "emission_parameters": params,
        "eedb_extract": {
            "path": "data/eedb_engine_ei.csv",
            "sha256": _sha256_file(eedb_csv) if eedb_csv.exists() else None,
        },
        "engines": engines,
        "limitations": [l for l in _SPECIES_LIMITATIONS
                        if ground is None or not l.startswith("no taxi/idle/APU phase")],
    }


def _ground_model_text(names: Tuple[str, ...], ground) -> str:
    cfg = ground.config() if hasattr(ground, "config") else {}
    prm = cfg.get("params", {})
    lines = [
        "",
        "GROUND EMISSIONS: TAXI / IDLE AND APU (NW-55, ADR 0012; ground_emissions.py)",
        "================================================================================",
        "Phase GND, reported separately from LTO and CCD (the flight-phase numbers are unchanged;",
        "fuel_kg / nox_kg and the LTO+CCD balance do not include it).  Per flight, one DEPARTURE",
        "movement is placed at the segment's origin airport and one ARRIVAL movement at its",
        "destination; unmapped aircraft carry no ground, like they carry no fuel.",
        "Taxi/idle: all engines (x taxi_engine_fraction) at the ICAO EEDB v32B idle point (7 % thrust)",
        "for the airport's mean BTS On-Time Performance TaxiOut (departures) / TaxiIn (arrivals), Q1",
        "2019 (Doc 9889 App. 1 Ch. 3 para 6.24 option A), or the ICAO default 19.0 min out / 7.0 min in",
        "(Doc 9889 Table 3-A1-1) for airports with fewer than min_taxi_obs observations; emission indices",
        "are those of the species registry at the idle fuel flow (NOx/HC/CO/nvPM from EEDB, SO2/SO4 from",
        "the fuel-sulfur assumption).",
        "APU: ICAO Doc 9889 App. 1 to Ch. 3, advanced approach: rates by aircraft size group (Tables",
        "3-A1-6..3-A1-10, kg/h) x times at load (Table 3-A1-5: start-up 3 min, pre-departure running",
        "3.6/5.3 min, main-engine start 35/140 s for two/four-engine aircraft, 15 min after arrival).",
        "nvPM from the APU = the tables' tPMmass (upper bound: includes volatile PM).",
        "Limits: Doc 9889 notes APU data are proprietary averages ('large order of uncertainty'); the BTS taxi",
        "times include pushback and queueing; no gate electrification or single-engine taxi by default;",
        "ground masses sit at the airport coordinates at the surface.",
        "Parameters (every one a sensitivity knob): " + ", ".join(f"{k}={v}" for k, v in sorted(prm.items())),
        "Species covered: " + ", ".join(names) + ".",
        "",
    ]
    return "\n".join(lines)


def _species_model_text(names: Tuple[str, ...], ground: bool = False) -> str:
    lines = [
        "",
        "PER-SPECIES EMISSIONS (NW-51; flight_emissions.py, eedb.py)",
        "=============================================================",
        "Species in this run (from the registry flight_emissions.SPECIES; PROVISIONAL until",
        "NW-41 documents the GEOS-Chem adjoint's species): " + ", ".join(names) + ".",
        "Each is integrated over the same synthetic trajectory as fuel/NOx and split into",
        f"LTO (altitude <= {_fe.LTO_CEILING_FT:g} ft) and CCD (climb/cruise/descent above it).",
        "Mass basis and emission-index source per species:",
    ]
    for n in names:
        lines.append(f"  * {n}: {_fe.SPECIES[n].basis}; {_fe.SPECIES[n].source}")
    lines += [
        "fuel_kg and nox_kg are still the legacy openap_perf.flight_fuel_nox values; LTO+CCD",
        "of fuel and NOx must equal them (rel 1e-9) or the run is refused.",
        "Limitations: " + "; ".join(
            l for l in _SPECIES_LIMITATIONS if not (ground and l.startswith("no taxi/idle/APU phase"))) + ".",
    ]
    if not ground:
        lines += [
            "No taxi/idle/APU phase is modelled (OpenAP trajectories start at brake release).",
        ]
    lines.append("")
    return "\n".join(lines)

# ── Main pipeline function ────────────────────────────────────────────────────

def run_pipeline(
    demand_path: str,
    hubs: List[str],
    t100_paths: List[str],
    out_dir: str,
    perf_fn: _PerfFn,
    *,
    p2p_rule: str = "observed",
    scale: float = 1.0,
    hub_assign: str = "nearest",
    unmapped_treatment: str = "size_class",
    species: Optional[Sequence[str]] = None,
    hub_routing: str = "single",
    single_hub_choice: str = "min_detour",
    p2p_params: Optional["_p2p_rule.P2PParams"] = None,
    leg_mix: str = "fill",
    leg_mix_fallback: str = "network",
    lf_floor: float = _lf_guard.DEFAULT_LF_FLOOR,
    min_seats_per_departure: float = _lf_guard.DEFAULT_MIN_SEATS,
    ground: Optional[Callable[[str, str, str], Optional[Dict]]] = None,
    gauge: str = DEFAULT_GAUGE,
    gauge_params: Optional["_gauge.GaugeParams"] = None,
    gauge_scale: Optional[float] = None,
    structure: str = DEFAULT_STRUCTURE,
    hybrid_rule: Optional["_hybrid.HybridRule"] = None,
    hybrid_outside: str = "p2p",
) -> int:
    """Run the full P2P vs hub-and-spoke comparison pipeline.

    Parameters
    ----------
    demand_path:
        Path to a demand CSV with columns origin,destination,passengers.
    hubs:
        List of hub airport codes.
    t100_paths:
        List of paths to T-100 monthly CSV files.
    out_dir:
        Directory to write output files into (must exist).
    perf_fn:
        Callable (bts_code, distance_nm) → {fuel_kg, nox_kg} or None.
        Must be deterministic.  The pipeline does not add caching.
    p2p_rule:
        'adr0009', 'all' or 'observed' (default 'observed').
    p2p_params:
        p2p_rule.P2PParams for 'adr0009' (stage-length bands, demand floor,
        period length, payload and reserve assumptions); default P2PParams().
    scale:
        Passenger multiplier applied to demand (default 1.0).
    hub_assign:
        'nearest' (default) or 'first'.
        'nearest': each non-hub airport is assigned to its nearest hub by
        great-circle distance (distance_nm); ties broken by hub-list order.
        'first': each non-hub maps to the first hub in the list (pre-NW-27
        behaviour, useful for backward-compat comparisons).
    unmapped_treatment:
        'size_class' (default) or 'exclude' (NW-37; see module docstring).
        perf_fn must be consistent with it (fleet.openap_code).
    species:
        NW-51.  None (default): write per-species output for whatever species
        the perf function reports (none -> legacy output).  A sequence: assert
        that exactly these registered species are reported (else exit 2).
    hub_routing:
        'single' (default, ADR 0010) or 'two' (pre-NW-54 two-hub chains); see
        the module docstring.
    single_hub_choice:
        'min_detour' (default), 'origin' or 'destination': which of H(O), H(D)
        a single-hub itinerary uses when they differ.
    leg_mix:
        NW-56.  'fill' (default): every routed leg that has no T-100 mix gets
        one (own T-100, else the origin's mix in the same stage-length band,
        else the network-wide band mix; leg_mix.py), so it is priced.  't100':
        legacy; such legs are left out (missing_segments) and totals are lower
        bounds.  Output files are byte-identical to the pre-NW-56 ones with 't100'.
    leg_mix_fallback:
        NW-46 sensitivity.  'network' (default, NW-56): a leg the origin's band pool cannot price
        is priced from the network-wide band pool.  'exclude': that tier is off; such legs stay
        unpriced (listed, missing_segment_passengers) so totals are lower bounds.  Only with
        leg_mix='fill'.  Default output unchanged.
    lf_floor, min_seats_per_departure:
        NW-57 (lf_guard.py).  Flights on a segment = passengers / (max(seats per
        departure, min_seats_per_departure) x max(load factor, lf_floor)), so
        flights per passenger <= 1 / (lf_floor x min_seats_per_departure) (0.2 by
        default) on every segment.  0 and 0 give the pre-NW-57 numbers exactly.
        Proposed defaults 0.5 and 10, flagged for review, varied in NW-46.
    ground:
        NW-55 (ADR 0012).  None (default): no ground emissions, outputs byte-identical to
        before.  A callable ``(bts_code, airport, 'dep'|'arr') -> movement dict`` (normally a
        ground_emissions.GroundPerf) adds taxi/idle + APU as a separate phase GND: a
        departure movement at each segment's origin and an arrival movement at its
        destination, per flight.  Needs a species run (exit 2 otherwise).  Flight-phase
        numbers are unchanged.
    gauge, gauge_params, gauge_scale:
        NW-60 (gauge.py, ADR 0015).  'observed' (default for now): every leg keeps the
        aircraft mix, seats per departure and load factor of its T-100 segment or pool.
        'responsive': they respond to the passengers routed onto the leg through the
        calibrated elasticities (data/gauge-response/gauge_params_2019.json, or
        ``gauge_params``); ``gauge_scale`` multiplies both elasticities (0 = observed).
        A leg whose routed traffic equals its observed traffic is unchanged.  Applied after
        the leg fill and before the NW-57 floors.

    structure, hybrid_rule, hybrid_outside:
        NW-62 (hybrid.py, ADR 0014).  'both' (default): the two pure networks, outputs
        byte-identical to before.  'hybrid': the same two networks plus a THIRD network built from
        ``hybrid_rule`` (a hybrid.HybridRule, nonstop where the rule says so, otherwise the market's
        hub-and-spoke route; every market outside the decision set keeps its ``hybrid_outside``
        ('p2p' default, or 'hs') route) and run through the same steps: leg mix, gauge response on
        its own loads, floors, per-flight perf, species, ground.  Written as structure 'hybrid'.

    Returns
    -------
    int
        0 on success; non-zero on failure (nothing written to out_dir).
    """
    import sys
    from hubs import assign_hubs as _assign_hubs

    out_path = pathlib.Path(out_dir)
    hub_codes = [h.strip().upper() for h in hubs]

    if not hub_codes:
        print("ERROR: hubs must be non-empty", file=sys.stderr)
        return 2

    if p2p_rule not in ("all", "observed", "adr0009"):
        print(f"ERROR: p2p_rule must be 'all', 'observed' or 'adr0009', got {p2p_rule!r}",
              file=sys.stderr)
        return 2

    if unmapped_treatment not in UNMAPPED_TREATMENTS:
        print(f"ERROR: unmapped_treatment must be one of {UNMAPPED_TREATMENTS}, "
              f"got {unmapped_treatment!r}", file=sys.stderr)
        return 2

    if hub_routing not in HUB_ROUTINGS:
        print(f"ERROR: hub_routing must be one of {HUB_ROUTINGS}, got {hub_routing!r}",
              file=sys.stderr)
        return 2

    if single_hub_choice not in SINGLE_HUB_CHOICES:
        print(f"ERROR: single_hub_choice must be one of {SINGLE_HUB_CHOICES}, "
              f"got {single_hub_choice!r}", file=sys.stderr)
        return 2

    if hub_assign not in ("nearest", "first"):
        print(f"ERROR: hub_assign must be 'nearest' or 'first', got {hub_assign!r}",
              file=sys.stderr)
        return 2

    try:
        _lf_guard.validate_params(lf_floor, min_seats_per_departure)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if leg_mix not in LEG_MIXES:
        print(f"ERROR: leg_mix must be one of {LEG_MIXES}, got {leg_mix!r}", file=sys.stderr)
        return 2

    if leg_mix_fallback not in LEG_MIX_FALLBACKS:
        print(f"ERROR: leg_mix_fallback must be one of {LEG_MIX_FALLBACKS}, got {leg_mix_fallback!r}",
              file=sys.stderr)
        return 2

    if gauge not in GAUGES:
        print(f"ERROR: gauge must be one of {GAUGES}, got {gauge!r}", file=sys.stderr)
        return 2
    if structure not in STRUCTURES:
        print(f"ERROR: structure must be one of {STRUCTURES}, got {structure!r}", file=sys.stderr)
        return 2
    if hybrid_outside not in _hybrid.OUTSIDE:
        print(f"ERROR: hybrid_outside must be one of {_hybrid.OUTSIDE}, got {hybrid_outside!r}", file=sys.stderr)
        return 2
    if (structure == "hybrid") != (hybrid_rule is not None) or (
            hybrid_rule is not None and not isinstance(hybrid_rule, _hybrid.HybridRule)):
        print("ERROR: structure 'hybrid' needs hybrid_rule (a hybrid.HybridRule), and hybrid_rule needs "
              "structure 'hybrid'", file=sys.stderr)
        return 2
    with_hybrid = structure == "hybrid"
    gauge_ctx_params: Optional[_gauge.GaugeParams] = None
    if gauge == "responsive":
        try:
            gauge_ctx_params = gauge_params or _gauge.GaugeParams.from_file()
            if gauge_scale is not None:
                gauge_ctx_params = _gauge.GaugeParams(
                    gauge_ctx_params.band_edges_nm, gauge_ctx_params.seats_elasticity,
                    gauge_ctx_params.lf_elasticity, gauge_ctx_params.lf_range, gauge_scale)
        except (ValueError, OSError, KeyError) as exc:
            print(f"ERROR: gauge parameters: {exc}", file=sys.stderr)
            return 2

    # ── 1. Load demand ────────────────────────────────────────────────────
    try:
        demand_raw = load_demand(demand_path)
    except FileNotFoundError:
        print(f"ERROR: demand file not found: {demand_path}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"ERROR: could not load demand: {exc}", file=sys.stderr)
        return 2

    # Apply scale
    if scale != 1.0:
        demand: List[ODDemand] = [
            ODDemand(r.origin, r.destination, r.passengers * scale)
            for r in demand_raw
        ]
    else:
        demand = demand_raw

    # ── 1b. Exclude (and count) OD pairs with endpoints lacking coordinates ──
    for h in hub_codes:
        if h not in _distance_module.AIRPORT_COORDS:
            print(f"ERROR: hub {h!r} has no airport coordinates", file=sys.stderr)
            return 2
    demand, coord_report = split_by_coordinates(
        demand, _distance_module.AIRPORT_COORDS
    )

    # ── 2. Load T-100 data ────────────────────────────────────────────────
    try:
        t100 = load_t100(t100_paths)
    except Exception as exc:
        print(f"ERROR: could not load T-100 data: {exc}", file=sys.stderr)
        return 2

    # Determine region airports from demand
    region_set: Set[str] = set()
    for rec in demand:
        region_set.add(rec.origin)
        region_set.add(rec.destination)
    # Also include hubs in region for mix computation
    for h in hub_codes:
        region_set.add(h)

    # ── 3. Build aircraft mix ─────────────────────────────────────────────
    mix = aircraft_mix(t100, region_set)
    # Segments that cannot define a flight count (load factor NaN/<=0, e.g.
    # zero-passenger ferry flights) are not observed service; report them.
    mix, degenerate_report = drop_degenerate_segments(mix)
    # NW-57: effective load factor / seats per departure (floors) for every
    # downstream use (payload-range feasibility, flight counts).
    obs_lf_floored, obs_seats_floored = _lf_guard.floored_segments(
        mix, lf_floor=lf_floor, min_seats=min_seats_per_departure)
    mix, lf_params = _lf_guard.floor_mix(mix, lf_floor=lf_floor, min_seats=min_seats_per_departure)
    fleet_report = fleet_coverage(demand, mix)

    # Observed segments (set of (origin, dest) pairs present in T-100 mix)
    observed_segs: Set[Tuple[str, str]] = set(mix.keys())

    # ── 4. Build routes ───────────────────────────────────────────────────
    forced_connections = 0
    p2p_mix = mix                 # NW-33: 'adr0009' gives P2P legs their own filtered mixes
    p2p_construction = None
    p2p_native_sources: Dict[Tuple[str, str], str] = {}

    # Compute the hub assignment mapping for hub-and-spoke routing.
    # 'nearest': assign each airport to its nearest hub by great-circle distance.
    # 'first':   assign every non-hub to the first hub (pre-NW-27 behaviour).
    try:
        if hub_assign == "nearest":
            all_region_nodes = list(region_set)
            assign_map = _assign_hubs(
                all_region_nodes, hub_codes, _distance_nm
            )
        else:  # 'first'
            assign_map = None  # hub_of Rule 3: fall back to first hub
    except Exception as exc:
        print(f"ERROR: hub assignment failed: {exc}", file=sys.stderr)
        return 2

    # NW-54: one options bundle for every hub-routed itinerary (the hub-and-
    # spoke network and the connecting pairs of the P2P network).
    hub_kwargs = {
        "assign": assign_map,
        "hub_routing": hub_routing,
        "single_hub_choice": single_hub_choice,
        "distance_fn": _distance_nm,
    }
    max_hub_stops = 1 if hub_routing == "single" else 2
    try:
        if p2p_rule == "all":
            p2p_routes = build_routes_point_to_point(demand)
        elif p2p_rule == "adr0009":
            p2p_params = p2p_params or _p2p_rule.P2PParams()
            p2p_routes, p2p_mix, forced_connections, p2p_construction = \
                _p2p_rule.build_p2p_adr0009(
                    demand, mix, t100, region_set, hubs=hub_codes,
                    hub_kwargs=hub_kwargs, distance_fn=_distance_nm, params=p2p_params,
                    model_for_code=lambda c: openap_code(c, "size_class"),
                    sources_out=p2p_native_sources, lf_floor=lf_floor)
        else:  # 'observed'
            p2p_routes, forced_connections = _build_p2p_observed(
                demand, hub_codes, observed_segs, hub_kwargs
            )
        hs_routes = build_routes_hub_spoke(demand, hubs=hub_codes, **hub_kwargs)
    except Exception as exc:
        print(f"ERROR: route building failed: {exc}", file=sys.stderr)
        return 2

    # ── 5. Invariant checks ───────────────────────────────────────────────
    try:
        check_endpoints(p2p_routes)
        check_nonnegative(p2p_routes)
        check_endpoints(hs_routes)
        check_nonnegative(hs_routes)
        # NW-35: multi-hub routes must be simple paths with hub interiors and
        # at most MAX_HUB_STOPS hub stops.  The P2P set is checked too because
        # 'observed' routes forced pairs through hubs.
        check_hub_spoke_routes(hs_routes, hub_codes, max_hub_stops)
        check_hub_spoke_routes(p2p_routes, hub_codes, max_hub_stops)
    except ValueError as exc:
        print(f"ERROR: invariant check failed: {exc}", file=sys.stderr)
        return 3

    # ── 6. Passenger conservation ─────────────────────────────────────────
    for label, routes in [("P2P", p2p_routes), ("hub-and-spoke", hs_routes)]:
        msg = _check_conservation(demand, routes)
        if msg is not None:
            print(f"ERROR: {label} conservation failed: {msg}", file=sys.stderr)
            return 3

    # ── 6a. NW-62: the hybrid network (a third set of routes) ─────────────
    hy_plan = None
    hy_routes: List[RouteFlow] = []
    if with_hybrid:
        try:
            hy_plan = _hybrid.build_hybrid(
                demand, p2p_routes, hs_routes, hybrid_rule, hubs=hub_codes, distance_fn=_distance_nm,
                period_days=(p2p_params or _p2p_rule.P2PParams()).period_days,
                large_share=_market_large_share(), outside=hybrid_outside)
            hy_routes = hy_plan.routes
            check_endpoints(hy_routes)
            check_nonnegative(hy_routes)
            check_hub_spoke_routes(hy_routes, hub_codes, max_hub_stops)
        except ValueError as exc:
            print(f"ERROR: hybrid network: {exc}", file=sys.stderr)
            return 3
        msg = _check_conservation(demand, hy_routes)
        if msg is not None:
            print(f"ERROR: hybrid conservation failed: {msg}", file=sys.stderr)
            return 3

    # ── 6b. NW-56: an aircraft mix for every routed leg ───────────────────
    hs_mix = mix
    leg_sources: Optional[Dict[str, Dict]] = None
    leg_mix_report: Optional[Dict] = None
    if leg_mix == "fill":
        try:
            lm_params = p2p_params or _p2p_rule.P2PParams()
            rm = _RangeModel.from_file(params=lm_params.range_params)
            lm_stats = _p2p_rule.type_stats_from_t100(t100, region_set)
            lm_kw = dict(distance_fn=_distance_nm, range_model=rm, params=lm_params, lf_floor=lf_floor,
                         network_fallback=leg_mix_fallback == "network",
                         model_for_code=lambda c: openap_code(c, "size_class"))
            native = {sg: ("origin_band" if src == "origin_band" else "t100")
                      for sg, src in p2p_native_sources.items()}
            p2p_mix, p2p_src, p2p_lm = _leg_mix.fill_leg_mixes(
                _routed_legs(p2p_routes), p2p_mix, lm_stats, native_source=native, **lm_kw)
            hs_mix, hs_src, hs_lm = _leg_mix.fill_leg_mixes(
                _routed_legs(hs_routes), mix, lm_stats, **lm_kw)
        except Exception as exc:
            print(f"ERROR: leg mix fill failed: {exc}", file=sys.stderr)
            return 2
        leg_sources = {"p2p": p2p_src, "hub_spoke": hs_src}
        leg_mix_report = {"p2p": p2p_lm, "hub_spoke": hs_lm}

    # NW-62: the hybrid's aircraft: P2P (ADR 0009) mix of the markets it flies nonstop, else the HS mix
    hy_mix: Dict = {}
    hy_src: Dict = {}
    if with_hybrid:
        hy_mix, hy_src = _hybrid.hybrid_leg_mix(
            hy_plan, p2p_mix, hs_mix,
            leg_sources["p2p"] if leg_sources is not None else dict(p2p_native_sources),
            leg_sources["hub_spoke"] if leg_sources is not None else {})
        if leg_sources is not None:
            leg_sources["hybrid"] = hy_src
            leg_mix_report["hybrid"] = {"unpriced_legs": [sg for sg, v in sorted(hy_src.items()) if v == "unpriced"]}

    # ── 6c. NW-60: demand-responsive aircraft size ────────────────────────
    gauge_report: Optional[Dict] = None
    if gauge == "responsive":
        try:
            gp = p2p_params or _p2p_rule.P2PParams()
            g_stats = _p2p_rule.type_stats_from_t100(t100, region_set)
            g_stats = {sg: v for sg, v in g_stats.items() if sg in mix}
            g_ctx = _gauge.GaugeContext(
                range_model=_RangeModel.from_file(params=gp.range_params), p2p_params=gp,
                model_for_code=lambda c: openap_code(c, "size_class"), params=gauge_ctx_params)
            src_p2p = dict(p2p_native_sources)
            src_hs: Dict[Tuple[str, str], str] = {}
            if leg_sources is not None:
                src_p2p, src_hs = dict(leg_sources["p2p"]), dict(leg_sources["hub_spoke"])
            ref_traffic = _gauge.pool_reference_traffic(mix, g_stats, _distance_nm, gp.band_edges_nm)
            p2p_mix, g_p2p = _gauge.respond_mix(p2p_routes, p2p_mix, g_stats, src_p2p,
                                                distance_fn=_distance_nm, ctx=g_ctx, ref=ref_traffic)
            hs_mix, g_hs = _gauge.respond_mix(hs_routes, hs_mix, g_stats, src_hs,
                                              distance_fn=_distance_nm, ctx=g_ctx, ref=ref_traffic)
            if with_hybrid:                          # NW-62: the hybrid responds to ITS OWN leg loads
                hy_mix, g_hy = _gauge.respond_mix(hy_routes, hy_mix, g_stats,
                                                  dict(hy_src) if leg_sources is not None else
                                                  {k: v for k, v in hy_src.items()},
                                                  distance_fn=_distance_nm, ctx=g_ctx, ref=ref_traffic)
        except Exception as exc:
            print(f"ERROR: gauge response failed: {exc}", file=sys.stderr)
            return 2
        gauge_report = {"mode": "responsive", "params": gauge_ctx_params.as_dict(),
                        "p2p": g_p2p, "hub_spoke": g_hs}
        if with_hybrid:
            gauge_report["hybrid"] = g_hy

    # NW-57: floor again (pooled mixes of legs filled in 6b), then report what the
    # guard did on the routed legs of each structure.
    pre_p2p, pre_hs, pre_hy = p2p_mix, hs_mix, hy_mix
    p2p_mix, _ = _lf_guard.floor_mix(p2p_mix, lf_floor=lf_floor, min_seats=min_seats_per_departure)
    hs_mix, _ = _lf_guard.floor_mix(hs_mix, lf_floor=lf_floor, min_seats=min_seats_per_departure)
    guard_sets = [("p2p", p2p_routes, pre_p2p, p2p_mix), ("hub_spoke", hs_routes, pre_hs, hs_mix)]
    if with_hybrid:
        hy_mix, _ = _lf_guard.floor_mix(hy_mix, lf_floor=lf_floor, min_seats=min_seats_per_departure)
        guard_sets.append(("hybrid", hy_routes, pre_hy, hy_mix))
    lf_guard_report = {
        st: _lf_guard.guard_report(
            rts, pre, post, lf_params,
            observed_lf_floored=obs_lf_floored, observed_seats_floored=obs_seats_floored)
        for st, rts, pre, post in guard_sets
    }

    # ── 7. Compute network_perf ───────────────────────────────────────────
    # NW-36: a perf function exposing ``prefetch`` (perf_cache.CachedPerf) is
    # handed every (aircraft, distance) it will be asked for, so the expensive
    # OpenAP evaluations can run in parallel.  Pure optimisation: values are
    # identical to lazy evaluation.
    prefetch = getattr(perf_fn, "prefetch", None)
    if callable(prefetch):
        try:
            pairs = set(needed_perf_pairs(p2p_routes, p2p_mix, _distance_nm))
            pairs.update(needed_perf_pairs(hs_routes, hs_mix, _distance_nm))
            if with_hybrid:
                pairs.update(needed_perf_pairs(hy_routes, hy_mix, _distance_nm))
            prefetch(sorted(pairs))
        except Exception as exc:
            print(f"ERROR: perf prefetch failed: {exc}", file=sys.stderr)
            return 2

    def _classify(code: str) -> str:
        return mapping_class(code, unmapped_treatment)

    try:
        p2p_perf = network_perf(
            p2p_routes, p2p_mix, perf_fn, _distance_nm, allow_missing=True,
            classify=_classify, ground=ground,
        )
        hs_perf = network_perf(
            hs_routes, hs_mix, perf_fn, _distance_nm, allow_missing=True,
            classify=_classify, ground=ground,
        )
        hy_perf = network_perf(
            hy_routes, hy_mix, perf_fn, _distance_nm, allow_missing=True,
            classify=_classify, ground=ground,
        ) if with_hybrid else None
    except Exception as exc:
        print(f"ERROR: network_perf failed: {exc}", file=sys.stderr)
        return 2

    # NW-51: per-species resolution and consistency checks (refuse, write nothing)
    perfs = {"p2p": p2p_perf, "hub_spoke": hs_perf}
    if with_hybrid:
        perfs["hybrid"] = hy_perf
    try:
        species_names = _resolve_species(species, perfs)
        if species_names is not None:
            _check_phase_balance(perfs, species_names)
        if ground is not None:
            _check_ground(perfs, species_names, ground)
    except _SpeciesError as exc:
        print(f"ERROR: species check failed: {exc}", file=sys.stderr)
        return exc.rc

    coverage = {
        "coordinates": coord_report,
        "fleet": fleet_report,
        "degenerate_t100_segments": degenerate_report,
        "legs": {
            "p2p": leg_coverage(p2p_routes, p2p_mix),
            "hub_spoke": leg_coverage(hs_routes, hs_mix),
            **({"hybrid": leg_coverage(hy_routes, hy_mix)} if with_hybrid else {}),
        },
    }
    coverage["lf_guard"] = lf_guard_report
    if leg_sources is not None:
        # NW-56: passenger-legs and segments by where the aircraft mix came from.
        for struct, routes_ in (("p2p", p2p_routes), ("hub_spoke", hs_routes)) + (
                (("hybrid", hy_routes),) if with_hybrid else ()):
            coverage["legs"][struct]["by_mix_source"] = _by_mix_source(
                routes_, leg_sources[struct])
            coverage["legs"][struct]["unpriced_leg_share"] = \
                coverage["legs"][struct]["missing_leg_share"]
            coverage["legs"][struct]["unpriced_segments"] = [
                list(sg) for sg in leg_mix_report[struct]["unpriced_legs"]]
        coverage["leg_mix"] = {
            "mode": "fill",
            "rule": "own T-100 mix, else origin's T-100 mix in the same stage-length band "
                    "(ADR 0009), else network-wide band mix (documented fallback), else unpriced",
            "params": leg_mix_report["p2p"]["params"],
        }

    if gauge_report is not None:
        coverage["gauge"] = gauge_report

    # ── 8. Derive passenger and leg totals ────────────────────────────────
    p2p_passengers = sum(r.passengers for r in p2p_routes)
    hs_passengers = sum(r.passengers for r in hs_routes)
    p2p_pax_legs = _passenger_legs(p2p_routes)
    hs_pax_legs = _passenger_legs(hs_routes)
    hy_missing = [(s[0], s[1]) for s in sorted(hy_perf.get("missing_segments", []))] if with_hybrid else []

    # ── 9. Collect missing segment info ───────────────────────────────────
    p2p_missing = [(s[0], s[1]) for s in sorted(p2p_perf.get("missing_segments", []))]
    hs_missing = [(s[0], s[1]) for s in sorted(hs_perf.get("missing_segments", []))]
    all_missing = sorted(set(p2p_missing) | set(hs_missing) | set(hy_missing))

    # Per-code class table over the region mix (NW-37)
    code_deps: Dict[str, float] = defaultdict(float)
    for seg_data in mix.values():
        seg_total = seg_data.get("_total_departures", 1.0)
        for bts_code, share in seg_data["shares"].items():
            code_deps[bts_code] += share * seg_total
    fleet_rows = [
        {
            "bts_code": c,
            "class": mapping_class(c, unmapped_treatment),
            "openap": openap_code(c, unmapped_treatment) or "",
            "t100_departures": code_deps[c],
        }
        for c in sorted(code_deps)
    ]
    all_unmapped_codes: List[str] = [r["bts_code"] for r in fleet_rows if r["class"] == "unmapped"]
    all_fallback_codes: List[str] = [r["bts_code"] for r in fleet_rows if r["class"] == "fallback"]

    # ── 10. Build output dicts ────────────────────────────────────────────
    def _ratio_str(num: float, den: float) -> str:
        if den == 0.0:
            return ""
        return repr(num / den)

    p2p_total_fuel = p2p_perf["total_fuel_kg"]
    p2p_total_nox = p2p_perf["total_nox_kg"]
    p2p_total_flights = p2p_perf["total_flights"]
    hs_total_fuel = hs_perf["total_fuel_kg"]
    hs_total_nox = hs_perf["total_nox_kg"]
    hs_total_flights = hs_perf["total_flights"]

    def _by_class(perf: Dict) -> Dict:
        bc = perf["by_class"]
        tot_fl = sum(bc[c]["flights"] for c in MAPPING_CLASSES)
        tot_fu = sum(bc[c]["fuel_kg"] for c in MAPPING_CLASSES)
        tot_nx = sum(bc[c]["nox_kg"] for c in MAPPING_CLASSES)

        def _sh(x: float, tot: float) -> float:
            return x / tot if tot > 0.0 else 0.0

        return {
            c: {
                "flights": bc[c]["flights"],
                "fuel_kg": bc[c]["fuel_kg"],
                "nox_kg": bc[c]["nox_kg"],
                "flight_share": _sh(bc[c]["flights"], tot_fl),
                "fuel_share": _sh(bc[c]["fuel_kg"], tot_fu),
                "nox_share": _sh(bc[c]["nox_kg"], tot_nx),
            }
            for c in MAPPING_CLASSES
        }

    p2p_summary = {
        "passengers": p2p_passengers,
        "passenger_legs": p2p_pax_legs,
        "flights": p2p_total_flights,
        "fuel_kg": p2p_total_fuel,
        "nox_kg": p2p_total_nox,
        "unmapped_share": p2p_perf["unmapped_share"],
        "missing_segment_count": len(p2p_missing),
        "missing_segment_passengers": p2p_perf.get("missing_segment_passengers", 0.0),
        "by_class": _by_class(p2p_perf),
    }
    hs_summary = {
        "passengers": hs_passengers,
        "passenger_legs": hs_pax_legs,
        "flights": hs_total_flights,
        "fuel_kg": hs_total_fuel,
        "nox_kg": hs_total_nox,
        "unmapped_share": hs_perf["unmapped_share"],
        "missing_segment_count": len(hs_missing),
        "missing_segment_passengers": hs_perf.get("missing_segment_passengers", 0.0),
        "by_class": _by_class(hs_perf),
    }

    summaries = [(p2p_summary, p2p_perf), (hs_summary, hs_perf)]
    hy_summary = None
    if with_hybrid:
        hy_summary = {
            "passengers": sum(r.passengers for r in hy_routes),
            "passenger_legs": _passenger_legs(hy_routes),
            "flights": hy_perf["total_flights"],
            "fuel_kg": hy_perf["total_fuel_kg"],
            "nox_kg": hy_perf["total_nox_kg"],
            "unmapped_share": hy_perf["unmapped_share"],
            "missing_segment_count": len(hy_missing),
            "missing_segment_passengers": hy_perf.get("missing_segment_passengers", 0.0),
            "by_class": _by_class(hy_perf),
        }
        summaries.append((hy_summary, hy_perf))

    if species_names is not None:
        for summ, res in summaries:
            sp_tot, fp_tot = _species_totals(res, species_names)
            summ["fuel_phase_kg"] = fp_tot
            summ["species_kg"] = sp_tot
            if ground is not None:
                g_tot = _ground_totals(res, species_names)
                summ["ground"] = g_tot
                # flight (LTO + CCD) + ground, reported explicitly: ground is NOT inside fuel_kg
                summ["all_in"] = {
                    "fuel_kg": summ["fuel_kg"] + g_tot["fuel_kg"],
                    "species_kg": {n: sum(sp_tot[n].values()) + g_tot["species_kg"][n]
                                   for n in species_names},
                }

    totals_data = {
        "scaled": scale != 1.0,
        "scale_factor": scale,
        "p2p_rule": p2p_rule,
        "hub_assign": hub_assign,
        "hub_routing": hub_routing,
        "single_hub_choice": single_hub_choice,
        "unmapped_treatment": unmapped_treatment,
        "p2p": p2p_summary,
        "hub_spoke": hs_summary,
    }
    if with_hybrid:
        totals_data["structure"] = "hybrid"
        totals_data["hybrid"] = hy_summary
    if species_names is not None:
        totals_data["species"] = list(species_names)

    # ── 11. Write outputs atomically ──────────────────────────────────────
    tmpdir = pathlib.Path(tempfile.mkdtemp(prefix="pipeline_"))
    try:
        _write_outputs(
            tmpdir=tmpdir,
            out_path=out_path,
            demand_path=pathlib.Path(demand_path),
            t100_paths=[pathlib.Path(p) for p in t100_paths],
            hub_codes=hub_codes,
            p2p_rule=p2p_rule,
            hub_assign=hub_assign,
            hub_routing=hub_routing,
            single_hub_choice=single_hub_choice,
            scale=scale,
            totals_data=totals_data,
            p2p_perf=p2p_perf,
            hs_perf=hs_perf,
            p2p_routes=p2p_routes,
            hs_routes=hs_routes,
            forced_connections=forced_connections,
            p2p_construction=p2p_construction,
            leg_sources=leg_sources,
            leg_mix=leg_mix,
            lf_params=lf_params,
            ground=ground,
            gauge_report=gauge_report,
            hybrid=(None if not with_hybrid else {
                "plan": hy_plan, "rule": hybrid_rule, "outside": hybrid_outside, "perf": hy_perf,
                "routes": hy_routes, "p2p_routes": p2p_routes, "hs_routes": hs_routes}),
            coverage=coverage,
            all_missing=all_missing,
            all_unmapped_codes=sorted(all_unmapped_codes),
            all_fallback_codes=sorted(all_fallback_codes),
            fleet_rows=fleet_rows,
            unmapped_treatment=unmapped_treatment,
            species_names=species_names,
            species_manifest=(_species_manifest(species_names, perf_fn, fleet_rows, ground=ground)
                              if species_names is not None else None),
        )
        # Move files atomically into out_dir
        for fpath in tmpdir.iterdir():
            dest = out_path / fpath.name
            shutil.move(str(fpath), str(dest))
    except Exception as exc:
        print(f"ERROR: writing outputs failed: {exc}", file=sys.stderr)
        shutil.rmtree(str(tmpdir), ignore_errors=True)
        return 2
    finally:
        shutil.rmtree(str(tmpdir), ignore_errors=True)

    return 0


def _hybrid_model_text(hy: Dict) -> str:
    r, rep = hy["rule"], hy["plan"].report
    ds = rep["decision_set"]
    return f"""
HYBRID NETWORK (NW-62, ADR 0014; hybrid.py)
=============================================
A third network, written as structure 'hybrid' in segments.csv and pipeline_totals.json, run through the same
steps as the two pure networks (leg mix, gauge response on ITS OWN leg loads, NW-57 floors, per-flight perf,
species, ground).  It is a small explicit market-level rule, not an optimiser (ADR 0001, 0014).
Rule: {r.name} (sha256 {r.sha256}); leaves in manifest.json parameters.hybrid.rule; features: distance_nm,
passengers_per_day (period passengers / period days), hs_detour (hub-and-spoke path / great circle),
n_small_endpoints.  '<=' goes left, '>' right; every market must match exactly one leaf.
Decision set = markets flown nonstop by the point-to-point network and connected through a hub by hub-and-spoke:
{ds['markets']} markets, {ds['passengers']:.6g} passengers; the rule keeps {ds['nonstop_markets']} nonstop and
connects {ds['connected_markets']} ({100 * ds['connected_passenger_share']:.3g} % of decision-set passengers) over
their hub-and-spoke route.
EVERY OTHER MARKET keeps its '{hy['outside']}' route (hybrid_outside).  They differ only for the
{rep['outside_hs_nonstop_p2p_connecting']['markets']} markets that hub-and-spoke flies nonstop and the ADR 0009
construction connects (below the demand floor, or no payload-range-feasible type).  The default 'p2p' keeps the
P2P rule's own decision for them; this is a MODELLING CHOICE (no ADR), reversible with --hybrid-outside hs.
Aircraft: a leg takes the P2P (ADR 0009 payload-range-filtered) mix when its own market is flown nonstop on its
P2P route, otherwise the hub-and-spoke mix (T-100 or origin-band fill); the two are identical for legs whose own
market is not a P2P nonstop.  hybrid_routes.csv lists the route of every market in all three networks and the
rule's answer for decision-set markets.  Demand and passengers per market are unchanged (conservation checked).
"""


def _manifest_coverage(coverage: Dict) -> Dict:
    """Compact copy of coverage for manifest.json (full lists stay in coverage.json)."""
    deg = dict(coverage["degenerate_t100_segments"])
    deg.pop("degenerate_segments", None)
    coords = dict(coverage["coordinates"])
    coords.pop("by_airport", None)
    return {
        "coordinates": coords,
        "fleet": coverage["fleet"],
        "degenerate_t100_segments": deg,
        "legs": {
            st: {k: v for k, v in leg.items() if k != "unpriced_segments"}
            for st, leg in coverage["legs"].items()
        },
        **({"leg_mix": coverage["leg_mix"]} if "leg_mix" in coverage else {}),
        **({"lf_guard": coverage["lf_guard"]} if "lf_guard" in coverage else {}),
        **({"gauge": coverage["gauge"]} if "gauge" in coverage else {}),
    }


def _write_outputs(
    tmpdir: pathlib.Path,
    out_path: pathlib.Path,
    demand_path: pathlib.Path,
    t100_paths: List[pathlib.Path],
    hub_codes: List[str],
    p2p_rule: str,
    hub_assign: str,
    hub_routing: str,
    single_hub_choice: str,
    scale: float,
    totals_data: Dict,
    p2p_perf: Dict,
    hs_perf: Dict,
    p2p_routes: List[RouteFlow],
    hs_routes: List[RouteFlow],
    forced_connections: int,
    p2p_construction: Optional[Dict],
    coverage: Dict,
    all_missing: List[Tuple[str, str]],
    all_unmapped_codes: List[str],
    all_fallback_codes: List[str],
    fleet_rows: List[Dict],
    unmapped_treatment: str,
    species_names: Optional[Tuple[str, ...]] = None,
    species_manifest: Optional[Dict] = None,
    leg_sources: Optional[Dict[str, Dict]] = None,
    leg_mix: str = "t100",
    lf_params: Optional[Dict] = None,
    ground=None,
    gauge_report: Optional[Dict] = None,
    hybrid: Optional[Dict] = None,
) -> None:
    """Write all output files into tmpdir.  Called only from run_pipeline()."""

    _METRIC_KEYS = (
        "passengers", "passenger_legs", "flights", "fuel_kg",
        "nox_kg", "unmapped_share", "missing_segment_count",
        "missing_segment_passengers",
    )

    hy = hybrid
    structs = [("p2p", p2p_perf), ("hub_spoke", hs_perf)] + ([("hybrid", hy["perf"])] if hy else [])

    # ── pipeline_totals.json ───────────────────────────────────────────────
    totals_bytes = json.dumps(totals_data, indent=2, sort_keys=False).encode("utf-8")
    (tmpdir / "pipeline_totals.json").write_bytes(totals_bytes)

    # ── pipeline_totals.csv ────────────────────────────────────────────────
    p2p_vals = totals_data["p2p"]
    hs_vals = totals_data["hub_spoke"]

    csv_lines = ["structure,metric,value,hub_over_p2p_ratio\n"]
    for metric in _METRIC_KEYS:
        p_val = p2p_vals[metric]
        h_val = hs_vals[metric]

        # P2P row
        if p_val != 0.0:
            ratio_str = repr(h_val / p_val)
        else:
            ratio_str = ""
        csv_lines.append(f"p2p,{metric},{repr(p_val)},{ratio_str}\n")
        # HS row (ratio is the same hs/p2p for hs row)
        csv_lines.append(f"hub_spoke,{metric},{repr(h_val)},{ratio_str}\n")

    # NW-37: per-class flight/fuel/NOx shares as flat rows
    for kind in ("flight_share", "fuel_share", "nox_share"):
        for cls in MAPPING_CLASSES:
            p_val = p2p_vals["by_class"][cls][kind]
            h_val = hs_vals["by_class"][cls][kind]
            ratio_str = repr(h_val / p_val) if p_val != 0.0 else ""
            csv_lines.append(f"p2p,{kind}_{cls},{repr(p_val)},{ratio_str}\n")
            csv_lines.append(f"hub_spoke,{kind}_{cls},{repr(h_val)},{ratio_str}\n")

    # NW-51: per-phase fuel and per-species masses (LTO / CCD) as flat rows
    if species_names is not None:
        def _sp_val(vals: Dict, key: Tuple[str, str]) -> float:
            name, ph = key
            return vals["fuel_phase_kg"][ph] if name == "fuel" else vals["species_kg"][name][ph]

        for name in ("fuel",) + tuple(species_names):
            for ph in _fe.PHASES:
                p_val = _sp_val(p2p_vals, (name, ph))
                h_val = _sp_val(hs_vals, (name, ph))
                ratio_str = repr(h_val / p_val) if p_val != 0.0 else ""
                metric = f"{name}_{ph.lower()}_kg"
                csv_lines.append(f"p2p,{metric},{repr(p_val)},{ratio_str}\n")
                csv_lines.append(f"hub_spoke,{metric},{repr(h_val)},{ratio_str}\n")

    # NW-55: ground (taxi/idle + APU) totals as flat rows, species in registry order
    if ground is not None:
        for name in ("fuel",) + tuple(species_names):
            gp = p2p_vals["ground"]["fuel_kg"] if name == "fuel" else p2p_vals["ground"]["species_kg"][name]
            gh = hs_vals["ground"]["fuel_kg"] if name == "fuel" else hs_vals["ground"]["species_kg"][name]
            ratio_str = repr(gh / gp) if gp != 0.0 else ""
            csv_lines.append(f"p2p,{name}_gnd_kg,{repr(gp)},{ratio_str}\n")
            csv_lines.append(f"hub_spoke,{name}_gnd_kg,{repr(gh)},{ratio_str}\n")

    if hy:
        # NW-62: the hybrid's own totals, one row per metric; the ratio column (hub_over_p2p) is left empty
        for metric in _METRIC_KEYS:
            csv_lines.append(f"hybrid,{metric},{repr(totals_data['hybrid'][metric])},\n")
    (tmpdir / "pipeline_totals.csv").write_text("".join(csv_lines), encoding="utf-8")

    # ── fleet_mapping.csv (NW-37) ─────────────────────────────────────────
    fm_lines = ["bts_code,class,openap,t100_departures\n"]
    for r in fleet_rows:
        fm_lines.append(
            f"{r['bts_code']},{r['class']},{r['openap']},{repr(r['t100_departures'])}\n"
        )
    (tmpdir / "fleet_mapping.csv").write_text("".join(fm_lines), encoding="utf-8")

    # ── segments.csv ──────────────────────────────────────────────────────
    seg_header = "structure,origin,dest,passengers,flights,fuel_kg,nox_kg,unmapped_share"
    if species_names is not None:
        seg_header += "," + ",".join(_species_columns(species_names))
    if ground is not None:
        seg_header += "," + ",".join(_ground_columns(species_names))        # NW-55
    if leg_sources is not None:
        seg_header += ",mix_source"          # NW-56: always the LAST column
    seg_lines = [seg_header + "\n"]
    for struct, perf_result in structs:
        for (orig, dest), seg in sorted(perf_result["segments"].items()):
            line = (
                f"{struct},{orig},{dest},"
                f"{repr(seg['passengers'])},"
                f"{repr(seg['flights'])},"
                f"{repr(seg['fuel_kg'])},"
                f"{repr(seg['nox_kg'])},"
                f"{repr(seg['unmapped_share'])}"
            )
            if species_names is not None:
                # NW-51: a segment whose every aircraft is unmapped carries no species
                # keys: zero (it has zero fuel too), never a missing cell.
                fp = seg.get("fuel_phase_kg", {})
                line += "".join(f",{repr(float(fp.get(ph, 0.0)))}" for ph in _fe.PHASES)
                for n in species_names:
                    sp = seg.get("species_kg", {}).get(n, {})
                    line += "".join(f",{repr(float(sp.get(ph, 0.0)))}" for ph in _fe.PHASES)
            if ground is not None:
                gd, ga = seg["ground"]["dep"], seg["ground"]["arr"]
                line += f",{repr(float(gd['fuel_kg'] + ga['fuel_kg']))}"
                line += "".join(
                    f",{repr(float(gd['species_kg'].get(n, 0.0) + ga['species_kg'].get(n, 0.0)))}"
                    for n in species_names)
            if leg_sources is not None:
                line += "," + leg_sources[struct][(orig, dest)]
            seg_lines.append(line + "\n")
    (tmpdir / "segments.csv").write_text("".join(seg_lines), encoding="utf-8")

    # ── hybrid_routes.csv (NW-62): the route of every market in the three networks ─────────
    if hy:
        plan = hy["plan"]
        hr = ["origin,dest,passengers,routing_case,rule_keeps_nonstop,route_from,route,p2p_route,hs_route\n"]
        for rp, rh, rr in zip(hy["p2p_routes"], hy["hs_routes"], hy["routes"]):
            mk = (rr.origin, rr.destination)
            k = plan.keeps[mk]
            hr.append(",".join([rr.origin, rr.destination, repr(rr.passengers), plan.case[mk],
                                "" if k is None else str(int(k)), plan.chosen[mk],
                                ">".join(rr.route), ">".join(rp.route), ">".join(rh.route)]) + "\n")
        (tmpdir / "hybrid_routes.csv").write_text("".join(hr), encoding="utf-8")

    # ── segment_species.csv (NW-51): long format via flight_emissions.species_rows
    if species_names is not None:
        ss_lines = ["structure,origin,dest,species,phase,kg\n"]
        for struct, perf_result in structs:
            for (orig, dest, sp, ph, kg) in _fe.species_rows(perf_result):
                ss_lines.append(f"{struct},{orig},{dest},{sp},{ph},{repr(float(kg))}\n")
        if ground is not None:
            # NW-55: phase GND rows appended after every flight-phase row, same long format
            for struct, perf_result in structs:
                for (orig, dest), seg in sorted(perf_result["segments"].items()):
                    gd, ga = seg["ground"]["dep"], seg["ground"]["arr"]
                    ss_lines.append(f"{struct},{orig},{dest},fuel,GND,"
                                    f"{repr(float(gd['fuel_kg'] + ga['fuel_kg']))}\n")
                    for n in species_names:
                        kg = gd["species_kg"].get(n, 0.0) + ga["species_kg"].get(n, 0.0)
                        ss_lines.append(f"{struct},{orig},{dest},{n},GND,{repr(float(kg))}\n")
        (tmpdir / "segment_species.csv").write_text("".join(ss_lines), encoding="utf-8")

    # ── airport_ground.csv (NW-55): where the ground emissions are placed ────
    if ground is not None:
        ag = ["structure,airport,departures,arrivals,fuel_kg,"
              + ",".join(f"{n}_kg" for n in species_names)
              + ",taxi_fuel_kg,apu_fuel_kg,taxi_minutes_dep,taxi_source_dep,taxi_minutes_arr,taxi_source_arr\n"]
        for struct, perf_result in structs:
            for ap_code, a in sorted(perf_result["ground_by_airport"].items()):
                md, sd = ground.taxi_minutes(ap_code, "dep")
                ma, sa = ground.taxi_minutes(ap_code, "arr")
                ag.append(
                    f"{struct},{ap_code},{repr(float(a['departures']))},{repr(float(a['arrivals']))},"
                    f"{repr(float(a['fuel_kg']))},"
                    + ",".join(repr(float(a['species_kg'].get(n, 0.0))) for n in species_names)
                    + f",{repr(float(a['taxi']['fuel_kg']))},{repr(float(a['apu']['fuel_kg']))},"
                    f"{repr(float(md))},{sd},{repr(float(ma))},{sa}\n")
        (tmpdir / "airport_ground.csv").write_text("".join(ag), encoding="utf-8")

    # ── coverage.json (NW-36: counted, not silently dropped) ──────────────
    (tmpdir / "coverage.json").write_bytes(
        json.dumps(coverage, indent=2, sort_keys=False).encode("utf-8")
    )

    # ── MODEL.txt ─────────────────────────────────────────────────────────
    model_text = _MODEL_TEXT
    if hy:
        model_text += _hybrid_model_text(hy)
    if species_names is not None:
        model_text += _species_model_text(species_names, ground=ground is not None)
        if ground is not None:
            model_text += _ground_model_text(species_names, ground)
    (tmpdir / "MODEL.txt").write_text(model_text, encoding="utf-8")

    # ── manifest.json ─────────────────────────────────────────────────────
    # Compute sha256 of all output files written so far (NOT manifest itself)
    output_files = [
        "pipeline_totals.json", "pipeline_totals.csv",
        "segments.csv", "fleet_mapping.csv", "MODEL.txt", "coverage.json",
    ]
    if species_names is not None:
        output_files.insert(3, "segment_species.csv")
    if ground is not None:
        output_files.insert(4, "airport_ground.csv")
    if hy:
        output_files.append("hybrid_routes.csv")
    outputs_dict: Dict[str, Dict] = {}
    for fname in output_files:
        fpath = tmpdir / fname
        outputs_dict[fname] = {"sha256": _sha256_file(fpath)}

    # airports.csv sha256
    airports_csv = pathlib.Path(__file__).resolve().parent.parent / "data" / "airports.csv"
    airports_sha = _sha256_file(airports_csv) if airports_csv.exists() else None

    manifest_data: Dict = {
        "inputs": {
            "demand": {
                "path": demand_path.name,
                "sha256": _sha256_file(demand_path),
            },
            "t100": [
                {
                    "path": p.name,
                    "sha256": _sha256_file(p),
                }
                for p in t100_paths
            ],
            "airports_csv_sha256": airports_sha,
        },
        "hubs": hub_codes,
        "p2p_rule": p2p_rule,
        "hub_assign": hub_assign,
        "hub_routing": hub_routing,
        "single_hub_choice": single_hub_choice,
        "scale_factor": scale,
        "scaled": scale != 1.0,
        "parameters": {
            "scale_factor": scale,
            "p2p_rule": p2p_rule,
            "hub_assign": hub_assign,
            "hub_routing": hub_routing,
            "single_hub_choice": single_hub_choice,
            "unmapped_treatment": unmapped_treatment,
            "p2p_params": p2p_construction["params"] if p2p_construction else None,
            **({"leg_mix": leg_mix} if leg_mix != "t100" else {}),
            **({"gauge": "responsive", "gauge_params": gauge_report["params"]} if gauge_report else {}),
            **({"structure": "hybrid", "hybrid": {
                "rule_name": hy["rule"].name, "rule_sha256": hy["rule"].sha256, "rule": dict(hy["rule"].spec),
                "outside": hy["outside"], **hy["plan"].report}} if hy else {}),
            **({"lf_floor": lf_params["lf_floor"],
                "min_seats_per_departure": lf_params["min_seats_per_departure"]}
               if lf_params and (lf_params["lf_floor"] or lf_params["min_seats_per_departure"]) else {}),
        },
        "forced_connections": forced_connections,
        "p2p_construction": p2p_construction,
        "coverage": _manifest_coverage(coverage),
        "missing_segments": [[s[0], s[1]] for s in all_missing],
        "unmapped_treatment": unmapped_treatment,
        "unmapped_codes": all_unmapped_codes,
        "fallback_codes": all_fallback_codes,
        "outputs": outputs_dict,
    }
    if species_manifest is not None:
        manifest_data["parameters"]["species"] = list(species_names or ())
        manifest_data["species"] = species_manifest
    if ground is not None:
        manifest_data["ground"] = ground.config() if hasattr(ground, "config") else {}
        manifest_data["parameters"]["ground"] = True
    manifest_bytes = json.dumps(manifest_data, indent=2, sort_keys=False).encode("utf-8")
    (tmpdir / "manifest.json").write_bytes(manifest_bytes)
