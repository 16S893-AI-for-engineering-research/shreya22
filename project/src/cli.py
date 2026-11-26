"""
cli.py — P2P vs hub-and-spoke airline network comparison CLI.

Usage
-----
    python -m cli --demand PATH --hubs JFK,ORD --out DIR
                  [--seats-per-flight 150] [--lto-share 0.1]

Outputs written to --out (only on success; nothing on any failure):
    totals.json       — p2p and hub_spoke network_totals dicts + parameters + warning
    totals.csv        — one row per metric: metric,p2p,hub_spoke,hub_over_p2p_ratio
    WARNING.txt       — verbatim placeholder-model disclaimer
    manifest.json     — inputs (demand file BASENAME only, sha256), hubs, parameters,
                        output file names and sha256 of each
    passenger_legs.svg/.png  — bar chart of passenger_legs metric
    fuel_kg.svg/.png         — bar chart of fuel_kg metric

Exit codes
----------
    0  success
    2  bad usage / inputs (missing file, unknown airport, empty hubs, bad CSV)
    3  conservation or invariant check failure

Determinism guarantee
---------------------
No timestamps, no absolute paths, no usernames are written to any output.
Identical inputs produce byte-identical files within the same locked environment
(same matplotlib, pillow, freetype, zlib, Python).

⚠️  PLACEHOLDER MODEL — see WARNING.txt and totals.json["warning"].
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import pathlib
import shutil
import sys
import tempfile
from typing import Dict, List, Optional

# ---------------------------------------------------------------------------
# Public API imports (all from sibling modules on sys.path)
# ---------------------------------------------------------------------------
from networks import (
    load_demand,
    build_routes_point_to_point,
    build_routes_hub_spoke,
    RouteFlow,
)
from invariants import check_endpoints, check_hub_spoke_routes, check_nonnegative
from totals import network_totals
import figures as _figures

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_WARNING_TEXT = (
    "PLACEHOLDER MODEL: seats_per_flight, lto_share, fuel coefficients and "
    "emission indices are illustrative. Numbers here are NOT results."
)

_METRIC_KEYS = [
    "passengers",
    "passenger_legs",
    "flights",
    "aircraft_nm",
    "fuel_kg",
    "NOx_kg",
    "CO_kg",
    "HC_kg",
]

# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _sha256_file(path: pathlib.Path) -> str:
    """Return the hex-digest SHA-256 of a file."""
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def _check_conservation(
    demand,
    routes,
    tol: float = 1e-9,
) -> Optional[str]:
    """Return None if passengers are conserved per OD, else an error message.

    Checks that for each (origin, destination) pair the sum of passengers
    across all matching RouteFlow records equals the sum from demand records,
    to within abs tolerance *tol*.
    """
    from collections import defaultdict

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


def _build_figure(
    p2p_totals: Dict[str, float],
    hs_totals: Dict[str, float],
    metric: str,
    tmp_root: pathlib.Path,
) -> tuple[bytes, bytes]:
    """Render a bar-compare figure for *metric* and return (svg_bytes, png_bytes).

    Uses a scratch subdirectory under *tmp_root* to avoid clobbering other
    output files.  The figure files are read back and the scratch dir is
    deleted before returning.
    """
    scratch = tmp_root / f"fig_{metric}"
    scratch.mkdir(parents=True, exist_ok=True)

    p2p_val = p2p_totals[metric]
    hs_val = hs_totals[metric]

    _figures.bar_compare(
        totals={"P2P": (p2p_val, hs_val)},
        title=f"{metric}: P2P vs Hub-and-Spoke",
        ylabel_with_units=metric,
        out_dir=scratch,
    )

    svg_bytes = (scratch / "bar_compare.svg").read_bytes()
    png_bytes = (scratch / "bar_compare.png").read_bytes()

    shutil.rmtree(str(scratch))
    return svg_bytes, png_bytes


# ---------------------------------------------------------------------------
# Main logic
# ---------------------------------------------------------------------------


def main(argv: Optional[List[str]] = None) -> int:
    """Run the P2P vs hub-and-spoke comparison.

    Parameters
    ----------
    argv : list of str or None
        Command-line arguments (without the program name).  Defaults to
        ``sys.argv[1:]`` when None.

    Returns
    -------
    int
        Exit code: 0 success, 2 bad input, 3 conservation/invariant failure.
    """
    parser = argparse.ArgumentParser(
        prog="cli",
        description="Compare P2P vs hub-and-spoke airline network metrics.",
    )
    parser.add_argument("--demand", required=True,
                        help="Path to demand CSV (origin,destination,passengers).")
    parser.add_argument("--hubs", required=True,
                        help="Comma-separated hub airport codes, e.g. JFK,ORD.")
    parser.add_argument("--out", required=True,
                        help="Output directory (must already exist).")
    parser.add_argument("--seats-per-flight", type=float, default=150.0,
                        dest="seats_per_flight",
                        help="⚠️ PLACEHOLDER seats per flight (default 150).")
    parser.add_argument("--lto-share", type=float, default=0.1,
                        dest="lto_share",
                        help="⚠️ PLACEHOLDER LTO fuel share (default 0.1).")

    args = parser.parse_args(argv)

    # ── 1. Parse hubs ──────────────────────────────────────────────────────
    hub_codes = [h.strip().upper() for h in args.hubs.split(",") if h.strip()]
    if not hub_codes:
        print("ERROR: --hubs must be a non-empty comma-separated list.", file=sys.stderr)
        return 2

    # ── 2. Load demand ────────────────────────────────────────────────────
    demand_path_as_given = args.demand
    demand_path = pathlib.Path(demand_path_as_given)
    try:
        demand = load_demand(str(demand_path))
    except FileNotFoundError:
        print(f"ERROR: demand file not found: {demand_path_as_given}", file=sys.stderr)
        return 2
    except (KeyError, ValueError) as exc:
        print(f"ERROR: malformed demand CSV: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"ERROR: could not load demand: {exc}", file=sys.stderr)
        return 2

    out_dir = pathlib.Path(args.out)

    # ── 3. Build routes ───────────────────────────────────────────────────
    try:
        p2p_routes = build_routes_point_to_point(demand)
        hs_routes = build_routes_hub_spoke(demand, hubs=hub_codes)
    except (KeyError, ValueError) as exc:
        print(f"ERROR: could not build routes: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"ERROR: route building failed: {exc}", file=sys.stderr)
        return 2

    # ── 4. Run invariant checks (exit 3 on failure) ───────────────────────
    try:
        check_endpoints(p2p_routes)
        check_nonnegative(p2p_routes)
        check_endpoints(hs_routes)
        check_nonnegative(hs_routes)
        # NW-35: simple path, hub interiors, <= MAX_HUB_STOPS hub stops.
        check_hub_spoke_routes(hs_routes, hub_codes)
        check_hub_spoke_routes(p2p_routes, hub_codes)
    except ValueError as exc:
        print(f"ERROR: invariant check failed: {exc}", file=sys.stderr)
        return 3

    # ── 5. Passenger conservation (exit 3 on failure) ─────────────────────
    for label, routes in [("P2P", p2p_routes), ("hub-and-spoke", hs_routes)]:
        msg = _check_conservation(demand, routes)
        if msg is not None:
            print(f"ERROR: {label} passenger conservation failed: {msg}", file=sys.stderr)
            return 3

    # ── 6. Compute network totals (exit 2 on distance/fuel error) ─────────
    try:
        p2p_totals = network_totals(
            p2p_routes,
            seats_per_flight=args.seats_per_flight,
            lto_share=args.lto_share,
        )
        hs_totals = network_totals(
            hs_routes,
            seats_per_flight=args.seats_per_flight,
            lto_share=args.lto_share,
        )
    except (KeyError, ValueError) as exc:
        print(f"ERROR: computing network totals failed: {exc}", file=sys.stderr)
        return 2

    # ── 7. Build all outputs in a temp dir, then move atomically ──────────
    tmpdir = pathlib.Path(tempfile.mkdtemp(prefix="cli_project_"))
    try:
        _write_outputs(
            tmpdir=tmpdir,
            demand_path_as_given=demand_path_as_given,
            demand_path=demand_path,
            hub_codes=hub_codes,
            seats_per_flight=args.seats_per_flight,
            lto_share=args.lto_share,
            p2p_totals=p2p_totals,
            hs_totals=hs_totals,
        )

        # Move each file from tmpdir into out_dir
        for fname in tmpdir.iterdir():
            dest = out_dir / fname.name
            shutil.move(str(fname), str(dest))

    except Exception as exc:
        print(f"ERROR: writing outputs failed: {exc}", file=sys.stderr)
        # Clean up temp dir; out_dir left empty (nothing moved yet on error)
        shutil.rmtree(str(tmpdir), ignore_errors=True)
        return 2
    finally:
        shutil.rmtree(str(tmpdir), ignore_errors=True)

    return 0


def _write_outputs(
    tmpdir: pathlib.Path,
    demand_path_as_given: str,
    demand_path: pathlib.Path,
    hub_codes: List[str],
    seats_per_flight: float,
    lto_share: float,
    p2p_totals: Dict[str, float],
    hs_totals: Dict[str, float],
) -> None:
    """Write all output files into *tmpdir*.  Called only from main()."""

    # ── totals.json ────────────────────────────────────────────────────────
    totals_data = {
        "warning": _WARNING_TEXT,
        "parameters": {
            "seats_per_flight": seats_per_flight,
            "lto_share": lto_share,
        },
        "p2p": {k: p2p_totals[k] for k in _METRIC_KEYS},
        "hub_spoke": {k: hs_totals[k] for k in _METRIC_KEYS},
    }
    totals_json_bytes = json.dumps(totals_data, indent=2, sort_keys=False).encode("utf-8")
    (tmpdir / "totals.json").write_bytes(totals_json_bytes)

    # ── totals.csv ─────────────────────────────────────────────────────────
    csv_lines = ["metric,p2p,hub_spoke,hub_over_p2p_ratio\n"]
    for metric in _METRIC_KEYS:
        p2p_val = p2p_totals[metric]
        hs_val = hs_totals[metric]
        if p2p_val != 0.0:
            ratio_str = repr(hs_val / p2p_val)
        else:
            ratio_str = ""
        csv_lines.append(
            f"{metric},{repr(p2p_val)},{repr(hs_val)},{ratio_str}\n"
        )
    (tmpdir / "totals.csv").write_text("".join(csv_lines), encoding="utf-8")

    # ── WARNING.txt ────────────────────────────────────────────────────────
    (tmpdir / "WARNING.txt").write_text(_WARNING_TEXT + "\n", encoding="utf-8")

    # ── Figures (passenger_legs and fuel_kg) ───────────────────────────────
    fig_scratch = tmpdir / "_fig_scratch"
    fig_scratch.mkdir()

    for metric in ("passenger_legs", "fuel_kg"):
        p2p_val = p2p_totals[metric]
        hs_val = hs_totals[metric]

        metric_scratch = fig_scratch / metric
        metric_scratch.mkdir()

        _figures.bar_compare(
            totals={"P2P": (p2p_val, hs_val)},
            title=f"{metric}: P2P vs Hub-and-Spoke",
            ylabel_with_units=metric,
            out_dir=metric_scratch,
        )

        # bar_compare writes bar_compare.{svg,png}; rename to metric name
        (metric_scratch / "bar_compare.svg").rename(tmpdir / f"{metric}.svg")
        (metric_scratch / "bar_compare.png").rename(tmpdir / f"{metric}.png")

    shutil.rmtree(str(fig_scratch))

    # ── manifest.json ──────────────────────────────────────────────────────
    # Compute SHA-256 of every output file already written to tmpdir
    output_files = [
        "totals.json",
        "totals.csv",
        "WARNING.txt",
        "passenger_legs.svg",
        "passenger_legs.png",
        "fuel_kg.svg",
        "fuel_kg.png",
    ]
    outputs_dict = {}
    for fname in output_files:
        fpath = tmpdir / fname
        outputs_dict[fname] = {"sha256": _sha256_file(fpath)}

    manifest_data = {
        "demand": {
            "path": demand_path.name,
            "sha256": _sha256_file(demand_path),
        },
        "hubs": hub_codes,
        "parameters": {
            "seats_per_flight": seats_per_flight,
            "lto_share": lto_share,
        },
        "outputs": outputs_dict,
    }
    manifest_bytes = json.dumps(manifest_data, indent=2, sort_keys=False).encode("utf-8")
    (tmpdir / "manifest.json").write_bytes(manifest_bytes)


# ---------------------------------------------------------------------------
# Species selection (NW-51)
# ---------------------------------------------------------------------------

_SPECIES_HELP = (
    "Emission species to compute per flight phase (LTO / CCD) (NW-51): 'all' "
    "(default: every species in flight_emissions.SPECIES, the registry), 'none' "
    "(fuel and NOx only, the pre-NW-51 output), or a comma-separated subset "
    "(e.g. NOx,nvPM).  The species list is provisional until NW-41."
)


def _parse_species(text: str):
    """--species value -> tuple of registered names, or None for 'none'.

    Raises ValueError naming unknown species.  'all' is resolved against the
    registry at call time (never a hard-coded list).
    """
    import flight_emissions

    t = text.strip()
    if t.lower() == "none":
        return None
    if t.lower() == "all":
        return tuple(flight_emissions.SPECIES)
    names = tuple(n.strip() for n in t.split(",") if n.strip())
    unknown = [n for n in names if n not in flight_emissions.SPECIES]
    if not names or unknown or len(set(names)) != len(names):
        raise ValueError(
            f"--species must be 'all', 'none' or distinct registered names; got {text!r} "
            f"(unknown: {unknown}; registered: {sorted(flight_emissions.SPECIES)})"
        )
    return names


# ---------------------------------------------------------------------------
# Pipeline subcommand
# ---------------------------------------------------------------------------

def _p2p_defaults():
    from p2p_rule import P2PParams
    return P2PParams()


def _p2p_params_from_args(args):
    """NW-33: P2PParams from the --p2p-* / --range-* options (ValueError if invalid)."""
    from p2p_rule import P2PParams
    from payload_range import RangeParams
    edges = tuple(float(x) for x in args.p2p_bands.split(",") if x.strip())
    return P2PParams(
        band_edges_nm=edges, floor_pax_per_day=args.p2p_floor, period_days=args.p2p_period,
        payload_load_factor=args.p2p_lf,
        pool_prior_departures=args.p2p_pool_prior, pool_halfwidth_nm=args.p2p_pool_halfwidth,
        range_params=RangeParams(
            passenger_kg=args.range_pax_kg, reserve_alternate_nm=args.range_alt_nm,
            reserve_hold_min=args.range_hold_min, contingency_frac=args.range_contingency))


def main_pipeline(argv: Optional[List[str]] = None) -> int:
    """Run the real data-driven pipeline subcommand.

    Usage (as subcommand)::

        python -m cli pipeline --demand PATH --hubs ORD,DEN --t100 FILE [FILE ...]
                                --out DIR [--p2p-rule observed|all|adr0009]
                                [--scale 1.0] [--hub-assign nearest|first]
                                [--unmapped-treatment size_class|exclude]
                                [--species all|none|NOx,HC,...]
                                [--hub-routing single|two]
                                [--single-hub-choice min_detour|origin|destination]
                                [--leg-mix fill|t100]
                                [--lf-floor 0.5] [--min-seats-per-departure 10]
                                [--ground auto|on|off] [--taxi-source bts|icao]
                                [--taxi-min-obs 30] [--taxi-engine-fraction 1.0]
                                [--apu on|off] [--apu-vintage mean|newer|older]
                                [--gauge observed|responsive] [--gauge-scale X]
                                [--structure both|hybrid] [--hybrid-rule FILE.json]
                                [--hybrid-outside p2p|hs]
                                [--workers N] [--perf-cache FILE]

    Delegates to pipeline.run_pipeline() with a cached OpenAP perf function
    (rounds distance to nearest 10 nm per cache key).  Falls back to the
    fake perf when openap is unavailable (for offline/CI use via the injected
    perf_fn override used in tests).

    Exit codes
    ----------
    0  success
    2  bad usage / inputs
    3  conservation or invariant check failure
    """
    from pipeline import DEFAULT_GAUGE as _DEFAULT_GAUGE
    parser = argparse.ArgumentParser(
        prog="cli pipeline",
        description="Real data-driven P2P vs hub-and-spoke pipeline.",
    )
    parser.add_argument("--demand", required=True,
                        help="Path to demand CSV (origin,destination,passengers).")
    parser.add_argument("--hubs", required=True,
                        help="Comma-separated hub airport codes, e.g. ORD,DEN, or "
                             "'national2019' for the 2019 US carrier hubs (NW-54).")
    parser.add_argument("--t100", required=True, nargs="+", dest="t100_paths",
                        help="One or more T-100 CSV files.")
    parser.add_argument("--out", required=True,
                        help="Output directory (must already exist).")
    parser.add_argument("--p2p-rule", default="observed", dest="p2p_rule",
                        choices=("all", "observed", "adr0009"),
                        help="P2P nonstop rule: 'observed' (default; today's T-100 nonstops), "
                             "'all', or 'adr0009' (constructed: payload-range + demand floor, "
                             "ADRs 0007/0009).")
    parser.add_argument("--scale", type=float, default=1.0,
                        help="Extra passenger multiplier for sensitivity runs (default 1.0). "
                             "Do NOT use 10 for DB1B: db1b.py already applies x10.")
    parser.add_argument("--hub-assign", default="nearest", dest="hub_assign",
                        choices=("nearest", "first"),
                        help="Hub assignment mode: 'nearest' (default, by great-circle "
                             "distance) or 'first' (every non-hub to first hub in list).")
    parser.add_argument("--unmapped-treatment", default="size_class", dest="unmapped_treatment",
                        choices=("size_class", "exclude"),
                        help="Aircraft with no OpenAP model (NW-37): 'size_class' (default) "
                             "uses a size-class fallback model so their departures carry "
                             "fuel/NOx; 'exclude' gives them zero fuel (lower bound).")

    parser.add_argument("--species", default="all", help=_SPECIES_HELP)
    parser.add_argument("--hub-routing", default="single", dest="hub_routing",
                        choices=("single", "two"),
                        help="NW-54 / ADR 0010: 'single' (default) = at most one hub per "
                             "itinerary; 'two' = spoke-hub-hub-spoke chaining (sensitivity).")
    parser.add_argument("--single-hub-choice", default="min_detour", dest="single_hub_choice",
                        choices=("min_detour", "origin", "destination"),
                        help="Which of H(O)/H(D) a single-hub itinerary uses when they "
                             "differ (default min_detour).")
    _p2p = _p2p_defaults()
    parser.add_argument("--p2p-floor-pax-per-day", type=float, default=_p2p.floor_pax_per_day,
                        dest="p2p_floor", help="adr0009: demand floor, passengers/day each way.")
    parser.add_argument("--p2p-period-days", type=float, default=_p2p.period_days, dest="p2p_period",
                        help="adr0009: days in the demand period (Q1 = 90).")
    parser.add_argument("--p2p-band-edges", default=",".join(f"{e:g}" for e in _p2p.band_edges_nm),
                        dest="p2p_bands", help="adr0009: stage-length band edges, nm, comma-separated.")
    parser.add_argument("--p2p-payload-load-factor", type=float, default=None, dest="p2p_lf",
                        help="adr0009: payload load factor override (default: the segment's T-100 load factor).")
    parser.add_argument("--p2p-pool-prior-departures", type=float, default=0.0, dest="p2p_pool_prior",
                        help="NW-63 (proposal, not ADR 0009): shrink each origin-band pool toward the network pool of "
                             "the band, weighted as this many departures (0 = off = ADR 0009).")
    parser.add_argument("--p2p-pool-halfwidth-nm", type=float, default=0.0, dest="p2p_pool_halfwidth",
                        help="NW-63 (proposal, not ADR 0009): overlapping bands; pool the origin's segments within this "
                             "many nm of the leg with triangular weights (0 = off = ADR 0009 stage-length bands).")
    parser.add_argument("--range-passenger-kg", type=float, default=_p2p.range_params.passenger_kg,
                        dest="range_pax_kg", help="adr0009: kg per passenger incl. bags (AC 120-27F).")
    parser.add_argument("--range-alternate-nm", type=float, default=_p2p.range_params.reserve_alternate_nm,
                        dest="range_alt_nm", help="adr0009: alternate distance in the reserve (nm).")
    parser.add_argument("--range-hold-min", type=float, default=_p2p.range_params.reserve_hold_min,
                        dest="range_hold_min", help="adr0009: hold minutes in the reserve (45 = 14 CFR 121.639).")
    parser.add_argument("--range-contingency", type=float, default=_p2p.range_params.contingency_frac,
                        dest="range_contingency", help="adr0009: contingency fraction of reserve fuel.")
    parser.add_argument("--leg-mix", default="fill", dest="leg_mix", choices=("fill", "t100"),
                        help="NW-56: 'fill' (default) gives every routed leg without a T-100 mix "
                             "one (origin's mix in the same stage-length band, else the network "
                             "band mix) so it is priced; 't100' = legacy, such legs carry no fuel.")
    parser.add_argument("--leg-mix-fallback", default="network", dest="leg_mix_fallback",
                        choices=("network", "exclude"),
                        help="NW-46: with --leg-mix fill, 'network' (default) prices a leg the origin's band "
                             "pool cannot from the network-wide band pool; 'exclude' leaves it unpriced.")
    parser.add_argument("--lf-floor", type=float, default=0.5, dest="lf_floor",
                        help="NW-57: floor on a segment's load factor when computing flights "
                             "(default 0.5; 0 = off).  Flights/passenger <= 1/(lf_floor x min seats).")
    parser.add_argument("--min-seats-per-departure", type=float, default=10.0, dest="min_seats",
                        help="NW-57: floor on a segment's seats per departure (default 10; 0 = off).")
    parser.add_argument("--ground", default="auto", choices=("auto", "on", "off"),
                        help="NW-55 / ADR 0012: taxi/idle + APU emissions as a separate GND phase. "
                             "'auto' (default) = on for species runs, off with --species none; "
                             "'off' = the pre-NW-55 outputs; 'on' needs a species run.")
    parser.add_argument("--taxi-source", default="bts", choices=("bts", "icao"), dest="taxi_source",
                        help="ground: airport-specific BTS On-Time taxi times (default) or the ICAO "
                             "Doc 9889 defaults (19.0 out / 7.0 in min) everywhere.")
    parser.add_argument("--taxi-min-obs", type=int, default=30, dest="taxi_min_obs",
                        help="ground: observations needed to trust an airport's BTS mean taxi time.")
    parser.add_argument("--taxi-engine-fraction", type=float, default=1.0, dest="taxi_engine_fraction",
                        help="ground: share of engines running while taxiing (1.0 = all, ICAO cycle).")
    parser.add_argument("--apu", default="on", choices=("on", "off"),
                        help="ground: include APU (Doc 9889 Section 7) in the ground phase.")
    parser.add_argument("--apu-vintage", default="mean", choices=("mean", "newer", "older"), dest="apu_vintage",
                        help="ground: Doc 9889 APU 'newer'/'older' type groups (mean of both by default).")
    parser.add_argument("--gauge", default=_DEFAULT_GAUGE, choices=("observed", "responsive"),
                        help="NW-60 (ADR 0015): 'observed' keeps each leg's T-100 (or origin-band) mix, "
                             "seats per departure and load factor whatever traffic is routed onto it; "
                             "'responsive' lets them respond to the routed passengers with the "
                             "calibrated elasticities (data/gauge-response/).  Unchanged where routed "
                             f"traffic equals observed traffic.  Default {_DEFAULT_GAUGE}.")
    parser.add_argument("--gauge-scale", type=float, default=None, dest="gauge_scale",
                        help="NW-60: multiplier on the calibrated seats and load-factor elasticities "
                             "(sensitivity; 0 = observed, 1 = calibrated).")
    parser.add_argument("--structure", default="both", choices=("both", "hybrid"),
                        help="NW-62 (ADR 0014): 'both' (default) = hub-and-spoke and point-to-point; "
                             "'hybrid' = those two plus a third network built from --hybrid-rule and run "
                             "through the same pipeline (written as structure 'hybrid').")
    parser.add_argument("--hybrid-rule", default=None, dest="hybrid_rule",
                        help="NW-62: a hybrid-rule JSON as written by NW-61 (data/conditions/hybrid_rules/*.json); "
                             "required with --structure hybrid.  Its sha256 and leaves go in manifest.json.")
    parser.add_argument("--hybrid-outside", default="p2p", dest="hybrid_outside", choices=("p2p", "hs"),
                        help="NW-62: routing of every market OUTSIDE the rule's decision set (default p2p: its "
                             "point-to-point route; hs: its hub-and-spoke route).  They differ only for markets "
                             "hub-and-spoke flies nonstop and ADR 0009 connects.")
    parser.add_argument("--workers", type=int, default=1,
                        help="Worker processes for the OpenAP pre-computation "
                             "(default 1 = serial; results are identical).")
    parser.add_argument("--perf-cache", default=None, dest="perf_cache",
                        help="Optional JSON file caching OpenAP fuel/NOx per "
                             "(aircraft, 10 nm); ignored if its fingerprint differs.")

    args = parser.parse_args(argv)

    from national_hubs import expand_hubs_arg
    hub_codes = expand_hubs_arg(args.hubs)
    if not hub_codes:
        print("ERROR: --hubs must be non-empty.", file=sys.stderr)
        return 2

    try:
        species = _parse_species(args.species)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    # Build the perf function: real OpenAP with (aircraft, dist_10nm) cache.
    # Import here to allow the module to load even without openap installed.
    # NW-36: perf_cache.CachedPerf keeps the exact (aircraft, 10 nm) caching of
    # the old inline wrapper and adds parallel prefetch + an optional on-disk
    # cache; numbers are unchanged.
    try:
        # NW-37: the BTS code -> OpenAP code lookup honours the unmapped-aircraft
        # treatment (fleet.openap_code); CachedPerf applies it per call.
        from perf_cache import CachedPerf as _CachedPerf
        perf_fn = _CachedPerf(workers=args.workers, path=args.perf_cache,
                              treatment=args.unmapped_treatment, species=species)
    except Exception as exc:
        print(f"ERROR: could not initialise OpenAP perf function: {exc}",
              file=sys.stderr)
        return 2

    try:
        p2p_params = _p2p_params_from_args(args)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    ground = None
    if args.ground == "on" and not species:
        print("ERROR: --ground on needs a species run (not --species none).", file=sys.stderr)
        return 2
    if args.ground != "off" and species:
        try:
            import ground_emissions
            ground = ground_emissions.GroundPerf(
                species, ground_emissions.GroundParams(
                    taxi_source=args.taxi_source, min_taxi_obs=args.taxi_min_obs,
                    taxi_engine_fraction=args.taxi_engine_fraction, apu=args.apu == "on",
                    apu_vintage=args.apu_vintage),
                treatment=args.unmapped_treatment)
        except Exception as exc:
            print(f"ERROR: could not initialise ground emissions: {exc}", file=sys.stderr)
            return 2

    hybrid_rule = None
    if args.structure == "hybrid" or args.hybrid_rule:
        import hybrid as _hybrid
        if args.structure != "hybrid" or not args.hybrid_rule:
            print("ERROR: --structure hybrid and --hybrid-rule go together.", file=sys.stderr)
            return 2
        try:
            hybrid_rule = _hybrid.load_rule(args.hybrid_rule)
        except (OSError, ValueError, KeyError) as exc:
            print(f"ERROR: hybrid rule {args.hybrid_rule}: {exc}", file=sys.stderr)
            return 2

    from pipeline import run_pipeline
    rc = run_pipeline(
        demand_path=args.demand,
        hubs=hub_codes,
        t100_paths=args.t100_paths,
        out_dir=args.out,
        perf_fn=perf_fn,
        p2p_rule=args.p2p_rule,
        scale=args.scale,
        hub_assign=args.hub_assign,
        unmapped_treatment=args.unmapped_treatment,
        species=species,
        hub_routing=args.hub_routing,
        single_hub_choice=args.single_hub_choice,
        p2p_params=p2p_params,
        leg_mix=args.leg_mix,
        leg_mix_fallback=args.leg_mix_fallback,
        lf_floor=args.lf_floor,
        min_seats_per_departure=args.min_seats,
        ground=ground,
        gauge=args.gauge,
        gauge_scale=args.gauge_scale,
        structure=args.structure,
        hybrid_rule=hybrid_rule,
        hybrid_outside=args.hybrid_outside,
    )
    if args.perf_cache:
        perf_fn.save()
    return rc


# ---------------------------------------------------------------------------
# Annual subcommand (NW-39)
# ---------------------------------------------------------------------------

def _build_real_perf(treatment: Optional[str] = None, species=None):
    """Cached OpenAP perf function (same rounding/cache as main_pipeline).

    NW-36/NW-37: a perf_cache.CachedPerf resolving codes through
    fleet.openap_code(code, treatment).  NW-51: ``species`` (tuple of registered
    names or None) switches on per-species LTO/CCD masses.
    """
    from perf_cache import CachedPerf as _CachedPerf
    return _CachedPerf(treatment=treatment, species=species)


def main_annual(argv: Optional[List[str]] = None) -> int:
    """Per-quarter pipeline runs + annual aggregate (see annual.py).

    Usage::

        python -m cli annual --cache DIR --region BOS,DEN,... --hubs ORD,DEN
                             --out DIR [--year 2019] [--p2p-rule observed]
                             [--hub-assign nearest]
                             [--unmapped-treatment size_class|exclude]
                             [--species all|none|NOx,HC,...]

    Exit codes: 0 success; non-zero (nothing written) on missing input/failure.
    """
    parser = argparse.ArgumentParser(
        prog="cli annual",
        description="Per-quarter pipeline runs and an annual aggregate.",
    )
    parser.add_argument("--cache", required=True,
                        help="Directory with DB1BMarket_YYYY_Q.zip and t100_YYYY_MM.csv.")
    parser.add_argument("--region", required=True,
                        help="Comma-separated airport codes defining the study region.")
    parser.add_argument("--hubs", required=True, help="Comma-separated hub codes.")
    parser.add_argument("--out", required=True, help="Output directory.")
    parser.add_argument("--year", type=int, default=2019)
    parser.add_argument("--p2p-rule", default="observed", dest="p2p_rule",
                        choices=("all", "observed"))
    parser.add_argument("--hub-assign", default="nearest", dest="hub_assign",
                        choices=("nearest", "first"))
    parser.add_argument("--unmapped-treatment", default="size_class", dest="unmapped_treatment",
                        choices=("size_class", "exclude"),
                        help="Aircraft with no OpenAP model (NW-37); see 'pipeline'.")
    parser.add_argument("--species", default="all", help=_SPECIES_HELP)
    args = parser.parse_args(argv)
    try:
        species = _parse_species(args.species)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    region = [c.strip().upper() for c in args.region.split(",") if c.strip()]
    hubs = [c.strip().upper() for c in args.hubs.split(",") if c.strip()]
    if not region or not hubs:
        print("ERROR: --region and --hubs must be non-empty.", file=sys.stderr)
        return 2
    try:
        perf_fn = _build_real_perf(args.unmapped_treatment, species)
    except Exception as exc:
        print(f"ERROR: could not initialise OpenAP perf function: {exc}", file=sys.stderr)
        return 2
    import annual
    return annual.run_annual(
        year=args.year, region=region, hubs=hubs, cache_dir=args.cache,
        out_dir=args.out, perf_fn=perf_fn, p2p_rule=args.p2p_rule,
        hub_assign=args.hub_assign, unmapped_treatment=args.unmapped_treatment,
        species=species,
    )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def _dispatch(argv: Optional[List[str]] = None) -> int:
    """Dispatch to the pipeline subcommand or the legacy main().

    If the first argument is 'pipeline', strip it and call main_pipeline().
    Otherwise fall through to the existing main() which handles
    --demand / --hubs / --out directly.
    """
    if argv is None:
        argv = sys.argv[1:]
    if argv and argv[0] == "pipeline":
        return main_pipeline(argv[1:])
    if argv and argv[0] == "annual":
        return main_annual(argv[1:])
    if argv and argv[0] == "exposure-proxy":      # NW-58 / ADR 0013 (post-processing)
        import exposure_proxy
        return exposure_proxy.main(argv[1:])
    if argv and argv[0] in ("market-table", "market-marginal"):   # NW-59 / ADR 0014 (post-processing)
        import market
        return market.main_table(argv[1:]) if argv[0] == "market-table" else market.main_marginal(argv[1:])
    return main(argv)


if __name__ == "__main__":
    sys.exit(_dispatch())
