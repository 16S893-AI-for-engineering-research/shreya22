"""
market.py - market-level attribution of fuel, emissions and the interim exposure proxy (NW-59, ADR 0014).

A *market* is a directed origin-destination pair with non-zero demand (CONTEXT.md).  The pipeline
routes every market through each structure (hub-and-spoke "hs", constructed point-to-point "p2p")
and writes quantities per LEG (segments.csv).  Legs are shared by many markets, so what a market
"causes" is not unique (ADR 0014).  This module makes the choice explicit and checks it.

Post-processing only.  It replays the routing of a finished run from that run's manifest.json with
the pipeline's own builders (networks / p2p_rule / hubs / lf_guard), REFUSES unless the replayed
leg loads reproduce segments.csv, and never edits pipeline.py.

Attribution methods
-------------------
AVERAGE cost per passenger (default, ``attribute_average``).  A market gets, from every leg of its
route in a structure, the leg's value times (the market's passengers on the leg) / (all passengers
on the leg).  Linear in the leg values, scale-free in passengers, and CONSERVING: summed over
markets every attributed quantity equals the leg total, which equals the network total of that
structure in pipeline_totals.json (checked and recorded in the summary; a failed check is reported,
never hidden).  A market's average value is an allocation of shared legs, not what the network would
save by dropping it.

MARGINAL (the check, ``marginal_check``).  The WHOLE pipeline is rerun without the market and the
difference of network totals is the market's marginal value.  With fixed aircraft mixes
(``--gauge observed``) flights are linear in leg load, so marginal == average to rounding on every
leg; with ``--gauge responsive`` (ADR 0015) aircraft size and load factor respond to load, flights
are concave in load, and the two differ on shared legs.  Reported by structure and metric, together
with how often the two attributions pick the same structure as the lower-impact one for the market.

The interim exposure PROXY of a market (ADR 0013, NW-58) is the same average attribution of the
leg proxy  NG(leg) x (s P(origin, R) + (1 - s) P(destination, R)),  NG = LTO + taxi/idle/APU kg of
the leg, P = WorldPop persons within R km, s = ``origin_share`` (default 0.5).  This is the
exposure_proxy.py convention exactly, so market proxies sum to the NW-58 network proxy.  It is a
proxy: not exposure, not health burden.

Flagged modelling choices (reversible; not ADRs)
------------------------------------------------
* Average cost per passenger on each leg is the DEFAULT attribution (ADR 0014 names it first).
* Airport classes: "hub" = a hub of the run (manifest hubs); "large" = a non-hub whose originating
  passengers are at least ``large_share`` (default 0.25 %, the FAA medium-hub boundary) of all
  originating passengers in the demand file; every other airport is "small".
* Ground emissions are placed with ``origin_share`` like the LTO mass (segments.csv holds one ground
  total per leg, not departure and arrival separately), as in NW-58.  Taxi-out and APU make the
  departure side the larger one, so 0.5 understates the origin airport; origin_share is a parameter.
* Passengers per day = Q1 passengers / ``period_days`` (the run's p2p period, default 90).
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import math
import pathlib
import shutil
import tempfile
from dataclasses import dataclass
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

_Leg = Tuple[str, str]
_Market = Tuple[str, str]
STRUCTURES = (("hs", "hub_spoke"), ("p2p", "p2p"))
SEP = ">"
DEFAULT_ORIGIN_SHARE = 0.5
DEFAULT_LARGE_SHARE = 0.0025
DEFAULT_PERIOD_DAYS = 90.0
REL_TOL = 1e-9
CLASS_ORDER = {"hub": 0, "large": 1, "small": 2}
NUM_FMT = ".12g"


class ReplayMismatch(Exception):
    """The routing replayed from the manifest does not reproduce the run's segments.csv."""


# ═══════════════════════════════════════════════════════════════════════════
# attribution
# ═══════════════════════════════════════════════════════════════════════════
@dataclass
class Attribution:
    keys: List[_Market]
    values: np.ndarray            # (n_markets, n_columns)
    unpriced_legs: np.ndarray     # (n_markets,) legs of the route with no leg value
    columns: Tuple[str, ...]
    leg_load: Dict[_Leg, float]


def attribute_average(routes: Sequence[Tuple[_Market, Sequence[str], float]],
                      legs: Mapping[_Leg, Sequence[float]],
                      columns: Sequence[str]) -> Attribution:
    """Average cost per passenger of every leg, allocated to the markets that use it.

    routes  [(market key, path (airports), passengers)]; one entry per market.
    legs    {(origin, dest): [value per column]}; a leg without an entry is UNPRICED: it contributes
            nothing and is counted per market (``unpriced_legs``), never silently zero.
    """
    columns = tuple(columns)
    k = len(columns)
    for leg, v in legs.items():
        if len(v) != k:
            raise ValueError(f"leg {leg} has {len(v)} values for {k} columns")
    keys: List[_Market] = []
    seen = set()
    load: Dict[_Leg, float] = {}
    for key, path, pax in routes:
        p = float(pax)
        if not (math.isfinite(p) and p > 0.0):
            raise ValueError(f"market {key}: passengers must be finite and > 0, got {pax!r}")
        if key in seen:
            raise ValueError(f"market {key} listed twice")
        if len(path) < 2:
            raise ValueError(f"market {key}: route {tuple(path)} has no leg")
        seen.add(key)
        keys.append(key)
        for a, b in zip(path, path[1:]):
            load[(a, b)] = load.get((a, b), 0.0) + p
    leg_index: Dict[_Leg, int] = {}
    leg_rows: List[Sequence[float]] = []
    for leg in legs:
        leg_index[leg] = len(leg_rows)
        leg_rows.append(legs[leg])
    leg_vals = np.asarray(leg_rows, dtype=np.float64).reshape(len(leg_rows), k)
    mi: List[int] = []
    li: List[int] = []
    share: List[float] = []
    unpriced = np.zeros(len(keys), dtype=np.int64)
    for m, (key, path, pax) in enumerate(routes):
        for a, b in zip(path, path[1:]):
            j = leg_index.get((a, b))
            if j is None:
                unpriced[m] += 1
                continue
            mi.append(m)
            li.append(j)
            share.append(float(pax) / load[(a, b)])
    out = np.zeros((len(keys), k), dtype=np.float64)
    if mi:
        contrib = np.asarray(share)[:, None] * leg_vals[np.asarray(li)]
        np.add.at(out, np.asarray(mi), contrib)
    return Attribution(keys, out, unpriced, columns, load)


# ═══════════════════════════════════════════════════════════════════════════
# characterisation
# ═══════════════════════════════════════════════════════════════════════════
def path_length_nm(path: Sequence[str], distance_fn: Callable[[str, str], float]) -> float:
    return math.fsum(distance_fn(a, b) for a, b in zip(path, path[1:]))


def detour_ratio(path: Sequence[str], distance_fn: Callable[[str, str], float]) -> float:
    """Routed path length / great-circle distance of the market (1.0 for a nonstop)."""
    direct = distance_fn(path[0], path[-1])
    if not (math.isfinite(direct) and direct > 0.0):
        raise ValueError(f"direct distance of {tuple(path)} must be > 0, got {direct!r}")
    return path_length_nm(path, distance_fn) / direct


def classify_airports(origin_pax: Mapping[str, float], hubs: Iterable[str],
                      large_share: float = DEFAULT_LARGE_SHARE) -> Dict[str, str]:
    """'hub' | 'large' | 'small' per airport (module docstring)."""
    if not (math.isfinite(large_share) and 0.0 <= large_share <= 1.0):
        raise ValueError(f"large_share must be in [0, 1], got {large_share!r}")
    hubset = set(hubs)
    total = math.fsum(origin_pax.values())
    out = {}
    for a, p in origin_pax.items():
        if a in hubset:
            out[a] = "hub"
        else:
            out[a] = "large" if total > 0.0 and p >= large_share * total * (1.0 - 1e-12) else "small"
    return out


def endpoint_class(a: str, b: str) -> str:
    """Unordered pair of airport classes, hub < large < small ('hub-small', 'large-small', ...)."""
    x, y = sorted((a, b), key=lambda c: CLASS_ORDER[c])
    return f"{x}-{y}"


def routing_case(hs_path: Sequence[str], p2p_path: Sequence[str]) -> str:
    hs, pp = tuple(hs_path), tuple(p2p_path)
    if hs == pp:
        return "identical_nonstop" if len(hs) == 2 else "identical_connecting"
    if len(pp) == 2 and len(hs) > 2:
        return "p2p_nonstop_hs_connecting"
    if len(hs) == 2 and len(pp) > 2:
        return "hs_nonstop_p2p_connecting"
    return "different_connecting"


# ═══════════════════════════════════════════════════════════════════════════
# leg values from segments.csv
# ═══════════════════════════════════════════════════════════════════════════
def _fnum(x: str, what: str) -> float:
    v = float(x)
    if not math.isfinite(v) or v < 0.0:
        raise ValueError(f"{what}: expected a finite non-negative number, got {x!r}")
    return v


def _lower(sp: str) -> str:
    return sp.lower()


def leg_value_spec(header: Sequence[str], only: Optional[Sequence[str]] = None
                   ) -> Tuple[List[Tuple[str, str]], Tuple[str, ...], bool]:
    """([(column suffix, segments.csv column)], species, has_ground) for a segments.csv header.

    flights, fuel_kg, nox_kg (flight LTO + CCD); with species: fuel_lto_kg, <sp>_lto_kg; with ground:
    fuel_gnd_kg, <sp>_gnd_kg.  Species are those with a ``<sp>_lto_kg`` column.
    """
    h = list(header)
    species = tuple(c[:-len("_lto_kg")] for c in h if c.endswith("_lto_kg") and c != "fuel_lto_kg")
    if only is not None:
        bad = [n for n in only if n not in species]
        if bad:
            raise ValueError(f"species_columns {bad} not in the run's species {list(species)}")
        species = tuple(n for n in species if n in set(only))
    ground = "fuel_gnd_kg" in h and all(f"{s}_gnd_kg" in h for s in species)
    spec = [("flights", "flights"), ("fuel_kg", "fuel_kg"), ("nox_kg", "nox_kg")]
    if species:
        spec.append(("fuel_lto_kg", "fuel_lto_kg"))
    if ground:
        spec.append(("fuel_gnd_kg", "fuel_gnd_kg"))
    for s in species:
        spec.append((f"{_lower(s)}_lto_kg", f"{s}_lto_kg"))
        if ground:
            spec.append((f"{_lower(s)}_gnd_kg", f"{s}_gnd_kg"))
    return spec, species, ground


@dataclass
class LegTable:
    columns: Tuple[str, ...]                          # value columns, then proxy columns
    legs: Dict[str, Dict[_Leg, List[float]]]          # structure -> leg -> values
    passengers: Dict[str, Dict[_Leg, float]]          # structure -> leg -> passengers
    species: Tuple[str, ...]
    ground: bool
    proxy_columns: Tuple[Tuple[str, str, float], ...]  # (column suffix, species, R)


def proxy_suffix(species: str, r: float) -> str:
    return f"proxy_{species}_R{float(r):g}"


def load_segments(segments_csv, *, pops: Optional[Mapping[float, Mapping[str, float]]] = None,
                  proxy_species: Optional[Sequence[str]] = None,
                  origin_share: float = DEFAULT_ORIGIN_SHARE,
                  species_columns: Optional[Sequence[str]] = None) -> LegTable:
    """Per structure and leg: the value columns plus, if ``pops`` is given, the leg proxy columns.

    ``species_columns`` restricts the species columns (and the default proxy species) to a subset."""
    s = float(origin_share)
    if not (math.isfinite(s) and 0.0 <= s <= 1.0):
        raise ValueError(f"origin_share must be in [0, 1], got {origin_share!r}")
    path = pathlib.Path(segments_csv)
    legs: Dict[str, Dict[_Leg, List[float]]] = {}
    pax: Dict[str, Dict[_Leg, float]] = {}
    with open(path, newline="", encoding="utf-8") as f:
        rd = csv.DictReader(f)
        spec, species, ground = leg_value_spec(rd.fieldnames or [], species_columns)
        pcols: List[Tuple[str, str, float]] = []
        if pops:
            if not species:
                raise ValueError(f"{path}: no <species>_lto_kg columns; the proxy needs a --species run "
                                 "(total NOx is cruise-dominated and must not be population-weighted)")
            names = tuple(species) if proxy_species is None else tuple(proxy_species)
            absent = [n for n in names if n not in species]
            if absent:
                raise ValueError(f"{path}: proxy species {absent} not in run species {list(species)}")
            for r in sorted(pops):
                for n in names:
                    pcols.append((proxy_suffix(n, r), n, float(r)))
        for ln, row in enumerate(rd, start=2):
            st, o, d = row["structure"], row["origin"], row["dest"]
            vals = [_fnum(row[src], f"{path.name} line {ln} {src}") for _, src in spec]
            for suffix, n, r in pcols:
                ng = _fnum(row[f"{n}_lto_kg"], f"{path.name} line {ln}")
                if ground:
                    ng += _fnum(row[f"{n}_gnd_kg"], f"{path.name} line {ln}")
                try:
                    po, pd_ = float(pops[r][o]), float(pops[r][d])
                except KeyError as exc:
                    raise KeyError(f"no population for airport {exc.args[0]!r} at R={r:g} km") from None
                vals.append(ng * (s * po + (1.0 - s) * pd_))
            if (o, d) in legs.setdefault(st, {}):
                raise ValueError(f"{path.name} line {ln}: leg {(o, d)} listed twice for {st}")
            legs[st][(o, d)] = vals
            pax.setdefault(st, {})[(o, d)] = float(row["passengers"])
    cols = tuple(c for c, _ in spec) + tuple(c for c, _, _ in pcols)
    return LegTable(cols, legs, pax, species, ground, tuple(pcols))


# alias kept for the module's public vocabulary
leg_values_from_segments = load_segments


# ═══════════════════════════════════════════════════════════════════════════
# replay of the routing
# ═══════════════════════════════════════════════════════════════════════════
def _sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 22):
            h.update(chunk)
    return h.hexdigest()


def _p2p_params_from_manifest(d: Optional[Mapping]):
    from p2p_rule import P2PParams
    from payload_range import RangeParams
    if not d:
        return None
    return P2PParams(band_edges_nm=tuple(d["band_edges_nm"]), floor_pax_per_day=d["floor_pax_per_day"],
                     period_days=d["period_days"], payload_load_factor=d.get("payload_load_factor"),
                     pool_prior_departures=d.get("pool_prior_departures", 0.0),      # NW-63 (absent = ADR 0009)
                     pool_halfwidth_nm=d.get("pool_halfwidth_nm", 0.0),
                     range_params=RangeParams(**d["range_params"]))


def load_manifest(run_dir) -> Dict:
    p = pathlib.Path(run_dir) / "manifest.json"
    if not p.is_file():
        raise FileNotFoundError(f"{p} not found")
    return json.loads(p.read_text(encoding="utf-8"))


def check_inputs(manifest: Mapping, demand_path, t100_paths) -> None:
    want = manifest["inputs"]
    got = _sha256(demand_path)
    if got != want["demand"]["sha256"]:
        raise ReplayMismatch(f"demand file {demand_path} (sha256 {got[:12]}) is not the run's "
                             f"{want['demand']['path']} (sha256 {want['demand']['sha256'][:12]})")
    t_want = [(x["path"], x["sha256"]) for x in want["t100"]]
    t_got = [(pathlib.Path(p).name, _sha256(p)) for p in t100_paths]
    if t_got != t_want:
        raise ReplayMismatch("T-100 files differ from the run's inputs (names or sha256, in order)")


def replay_routes(manifest: Mapping, demand_path, t100_paths):
    """Rebuild the routes of both structures exactly as pipeline.run_pipeline steps 1-4 did.

    Returns (p2p_routes, hs_routes, demand): lists of networks.RouteFlow, demand records (after
    scaling and the coordinate filter).
    """
    import distance as _dist
    from distance import distance_nm
    from fleet import aircraft_mix, load_t100, openap_code
    from hubs import assign_hubs
    import lf_guard
    import p2p_rule
    import pipeline
    from networks import (ODDemand, build_routes_hub_spoke, build_routes_point_to_point, load_demand)
    from scaling import drop_degenerate_segments, split_by_coordinates

    prm = manifest["parameters"]
    hubs = [h.upper() for h in manifest["hubs"]]
    raw = load_demand(str(demand_path))
    scale = float(manifest.get("scale_factor", 1.0))
    demand = [ODDemand(r.origin, r.destination, r.passengers * scale) for r in raw] if scale != 1.0 else raw
    demand, _ = split_by_coordinates(demand, _dist.AIRPORT_COORDS)
    t100 = load_t100([str(p) for p in t100_paths])
    region = {r.origin for r in demand} | {r.destination for r in demand} | set(hubs)
    mix = aircraft_mix(t100, region)
    mix, _ = drop_degenerate_segments(mix)
    lf_floor = float(prm.get("lf_floor", 0.0))
    min_seats = float(prm.get("min_seats_per_departure", 0.0))
    mix, _ = lf_guard.floor_mix(mix, lf_floor=lf_floor, min_seats=min_seats)

    if manifest["hub_assign"] == "nearest":
        assign = assign_hubs(list(region), hubs, distance_nm)
    else:
        assign = None
    hub_kwargs = {"assign": assign, "hub_routing": manifest["hub_routing"],
                  "single_hub_choice": manifest["single_hub_choice"], "distance_fn": distance_nm}
    rule = manifest["p2p_rule"]
    if rule == "all":
        p2p = build_routes_point_to_point(demand)
    elif rule == "adr0009":
        params = _p2p_params_from_manifest(prm["p2p_params"]) or p2p_rule.P2PParams()
        p2p, _, _, _ = p2p_rule.build_p2p_adr0009(
            demand, mix, t100, region, hubs=hubs, hub_kwargs=hub_kwargs, distance_fn=distance_nm,
            params=params, model_for_code=lambda c: openap_code(c, "size_class"), lf_floor=lf_floor)
    elif rule == "observed":
        p2p, _ = pipeline._build_p2p_observed(demand, hubs, set(mix.keys()), hub_kwargs)
    else:
        raise ValueError(f"unknown p2p_rule {rule!r}")
    hs = build_routes_hub_spoke(demand, hubs=hubs, **hub_kwargs)
    return p2p, hs, demand


def segment_loads(routes) -> Dict[_Leg, float]:
    from network_perf import segment_loads as _sl
    return _sl(routes)


def check_replay(manifest: Mapping, leg_table: LegTable, routes_by_structure: Mapping[str, Sequence]) -> None:
    """Replayed leg loads must equal segments.csv; legs only in the replay must be in manifest
    missing_segments (unpriced).  Raises ReplayMismatch."""
    missing = {tuple(x) for x in manifest.get("missing_segments", [])}
    for st, routes in routes_by_structure.items():
        loads = segment_loads(routes)
        seg = leg_table.passengers.get(st, {})
        extra = set(seg) - set(loads)
        if extra:
            raise ReplayMismatch(f"{st}: segments.csv has legs the replayed routing does not use, "
                                 f"e.g. {sorted(extra)[:3]}")
        for leg, q in loads.items():
            if leg not in seg:
                if leg not in missing:
                    raise ReplayMismatch(f"{st}: replayed leg {leg} is missing from segments.csv "
                                         "and not listed in the manifest's missing_segments")
                continue
            if abs(seg[leg] - q) > REL_TOL * max(abs(q), 1.0):
                raise ReplayMismatch(f"{st}: leg {leg} carries {seg[leg]!r} passengers in segments.csv "
                                     f"but the replayed routing gives {q!r}")


# ═══════════════════════════════════════════════════════════════════════════
# the table
# ═══════════════════════════════════════════════════════════════════════════
def _fmt(x: float, digits: int = 12) -> str:
    return format(float(x), f".{digits}g")


class MarketTable:
    """Per-market table (see ``build_market_table``)."""

    def __init__(self, meta: Dict, keys: List[_Market], strs: Dict[str, List[str]],
                 nums: Dict[str, np.ndarray], conservation: List[Dict], groups: Dict):
        self.meta = meta
        self.keys = keys
        self._strs = strs
        self._nums = nums
        self.conservation = conservation
        self._groups = groups
        self.columns: List[str] = list(meta["column_order"])
        self.index = {k: i for i, k in enumerate(keys)}

    # -- access ----------------------------------------------------------
    def num(self, column: str) -> np.ndarray:
        return self._nums[column]

    def strs(self, column: str) -> List[str]:
        return self._strs[column]

    def value(self, structure: str, suffix: str, market: _Market) -> float:
        """Average-attributed value of the market ('hub_spoke' or 'p2p', e.g. 'fuel_kg')."""
        pre = dict((s, p) for p, s in STRUCTURES)[structure]
        return float(self._nums[f"{pre}_{suffix}"][self.index[market]])

    def _cell(self, column: str, i: int) -> str:
        if column in self._strs:
            return self._strs[column][i]
        v = self._nums[column][i]
        if self.meta["int_columns"].count(column):
            return str(int(v))
        return _fmt(v, self.meta["digits"])

    def num_columns(self) -> List[str]:
        return list(self._nums)

    def rows(self) -> List[Dict[str, str]]:
        return [{c: self._cell(c, i) for c in self.columns} for i in range(len(self.keys))]

    def summary(self) -> Dict:
        return {**self.meta["summary_head"], "conservation": self.conservation, "groups": self._groups}

    # -- output ----------------------------------------------------------
    def write(self, out_dir) -> None:
        out = pathlib.Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        buf = io.BytesIO()
        with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0, filename="") as gz:
            txt = io.TextIOWrapper(gz, encoding="utf-8", newline="")
            w = csv.writer(txt, lineterminator="\n")
            w.writerow(self.columns)
            for i in range(len(self.keys)):
                w.writerow([self._cell(c, i) for c in self.columns])
            txt.flush()
            txt.detach()
        (out / "market_table.csv.gz").write_bytes(buf.getvalue())
        (out / "market_summary.json").write_text(json.dumps(self.summary(), indent=2) + "\n", encoding="utf-8")
        (out / "MODEL.txt").write_text(model_text(self.meta), encoding="utf-8")


def _band(values: np.ndarray, edges: Sequence[float]) -> np.ndarray:
    return np.searchsorted(np.asarray(edges, dtype=float), values, side="right")


def _band_label(i: int, edges: Sequence[float], unit: str) -> str:
    if i == 0:
        return f"<{edges[0]:g} {unit}"
    if i == len(edges):
        return f">={edges[-1]:g} {unit}"
    return f"{edges[i - 1]:g}-{edges[i]:g} {unit}"


DISTANCE_EDGES_NM = (250.0, 500.0, 750.0, 1000.0, 1500.0, 2000.0, 2500.0, 3500.0)
DEMAND_EDGES_PER_DAY = (1.0, 3.0, 10.0, 30.0, 100.0)
DETOUR_EDGES = (1.0001, 1.1, 1.25, 1.5, 2.0)


def _group_stats(mask: np.ndarray, t: "MarketTable_", metrics: Sequence[str]) -> Dict:
    n = int(mask.sum())
    d: Dict = {"n_markets": n, "passengers": float(t["passengers"][mask].sum())}
    for m in metrics:
        hs, pp = t[f"hs_{m}"][mask], t[f"p2p_{m}"][mask]
        shs, spp = float(hs.sum()), float(pp.sum())
        d[f"hs_{m}"] = shs
        d[f"p2p_{m}"] = spp
        d[f"hs_over_p2p_{m}"] = (shs / spp) if spp > 0.0 else None
        d[f"share_markets_p2p_lower_{m}"] = float((pp < hs).mean()) if n else None
    return d


MarketTable_ = Mapping[str, np.ndarray]


def build_market_table(run_dir, demand_path, t100_paths, *, pops: Optional[Mapping[float, Mapping[str, float]]] = None,
                       proxy_species: Optional[Sequence[str]] = None,
                       origin_share: float = DEFAULT_ORIGIN_SHARE,
                       large_share: float = DEFAULT_LARGE_SHARE,
                       period_days: Optional[float] = None,
                       species_columns: Optional[Sequence[str]] = None,
                       digits: int = 12) -> MarketTable:
    """The per-market table of one pipeline run (module docstring).

    run_dir     pipeline output directory (segments.csv, manifest.json, pipeline_totals.json).
    pops        {R km: {airport: persons within R}} for the proxy columns; None = no proxy.
    species_columns  keep only these species' lto/gnd/proxy columns (smaller committed tables).
    digits      significant digits written for numbers (the checks use the unrounded values).
    Raises ReplayMismatch when the demand/T-100 inputs or the replayed leg loads differ from the run,
    ValueError for unusable inputs, KeyError for an airport without population.
    """
    from distance import distance_nm
    if not (isinstance(digits, int) and 1 <= digits <= 17):
        raise ValueError(f"digits must be an integer in 1..17, got {digits!r}")
    run = pathlib.Path(run_dir)
    manifest = load_manifest(run)
    from networks import load_demand
    raw = load_demand(str(demand_path))
    seen = set()
    for r in raw:
        if (r.origin, r.destination) in seen:
            raise ValueError(f"demand lists market {(r.origin, r.destination)} twice")
        seen.add((r.origin, r.destination))
    check_inputs(manifest, demand_path, t100_paths)
    leg_table = load_segments(run / "segments.csv", pops=pops, proxy_species=proxy_species,
                              origin_share=origin_share, species_columns=species_columns)
    p2p_routes, hs_routes, demand = replay_routes(manifest, demand_path, t100_paths)
    routes_by = {"p2p": p2p_routes, "hub_spoke": hs_routes}
    check_replay(manifest, leg_table, routes_by)

    if period_days is None:
        pp = (manifest.get("parameters", {}).get("p2p_params") or {})
        period_days = float(pp.get("period_days", DEFAULT_PERIOD_DAYS))
    hubs = set(h.upper() for h in manifest["hubs"])
    origin_pax: Dict[str, float] = {}
    for r in demand:
        origin_pax[r.origin] = origin_pax.get(r.origin, 0.0) + r.passengers
        origin_pax.setdefault(r.destination, 0.0)
    cls = classify_airports(origin_pax, hubs, large_share)

    cols = leg_table.columns
    attr = {}
    for pre, st in STRUCTURES:
        routes = [((r.origin, r.destination), r.route, r.passengers) for r in routes_by[st]]
        attr[pre] = attribute_average(routes, leg_table.legs.get(st, {}), cols)
    keys = sorted(attr["hs"].keys)
    order = {k: i for i, k in enumerate(attr["hs"].keys)}
    perm = np.asarray([order[k] for k in keys], dtype=np.int64)
    for pre in attr:
        a = attr[pre]
        if a.keys != attr["hs"].keys:
            raise ReplayMismatch("the two structures route different markets")
    pax_of = {(r.origin, r.destination): r.passengers for r in demand}
    path_hs = {(r.origin, r.destination): tuple(r.route) for r in hs_routes}
    path_pp = {(r.origin, r.destination): tuple(r.route) for r in p2p_routes}

    strs: Dict[str, List[str]] = {c: [] for c in (
        "origin", "dest", "origin_class", "dest_class", "endpoint_class", "hs_route", "p2p_route",
        "routing_case", "routing_identical")}
    nums: Dict[str, np.ndarray] = {}
    passengers = np.asarray([pax_of[k] for k in keys])
    dist = np.asarray([distance_nm(*k) for k in keys])
    hs_det = np.asarray([detour_ratio(path_hs[k], distance_nm) for k in keys])
    pp_det = np.asarray([detour_ratio(path_pp[k], distance_nm) for k in keys])
    for o, d in keys:
        strs["origin"].append(o)
        strs["dest"].append(d)
        strs["origin_class"].append(cls[o])
        strs["dest_class"].append(cls[d])
        strs["endpoint_class"].append(endpoint_class(cls[o], cls[d]))
        strs["hs_route"].append(SEP.join(path_hs[(o, d)]))
        strs["p2p_route"].append(SEP.join(path_pp[(o, d)]))
        case = routing_case(path_hs[(o, d)], path_pp[(o, d)])
        strs["routing_case"].append(case)
        strs["routing_identical"].append("1" if path_hs[(o, d)] == path_pp[(o, d)] else "0")
    nums["passengers"] = passengers
    nums["passengers_per_day"] = passengers / period_days
    nums["distance_nm"] = dist
    nums["hs_detour"] = hs_det
    nums["p2p_detour"] = pp_det
    int_cols = []
    for pre, _ in STRUCTURES:
        nums[f"{pre}_legs"] = np.asarray([len(path_hs[k] if pre == "hs" else path_pp[k]) - 1 for k in keys])
        nums[f"{pre}_unpriced_legs"] = attr[pre].unpriced_legs[perm]
        int_cols += [f"{pre}_legs", f"{pre}_unpriced_legs"]
    for pre, _ in STRUCTURES:
        for j, c in enumerate(cols):
            nums[f"{pre}_{c}"] = attr[pre].values[perm, j]

    column_order = (["origin", "dest", "passengers", "passengers_per_day", "distance_nm", "origin_class",
                     "dest_class", "endpoint_class", "hs_route", "p2p_route", "hs_detour", "p2p_detour",
                     "hs_legs", "p2p_legs", "routing_case", "routing_identical",
                     "hs_unpriced_legs", "p2p_unpriced_legs"]
                    + [f"{pre}_{c}" for pre, _ in STRUCTURES for c in cols])

    # ── conservation: attributed sum == leg sum == network total (pipeline_totals.json) ──
    totals = None
    tp = run / "pipeline_totals.json"
    if tp.is_file():
        totals = json.loads(tp.read_text(encoding="utf-8"))
    cons: List[Dict] = []

    def add_check(st: str, what: str, attributed: float, reference: float, source: str) -> None:
        ok = abs(attributed - reference) <= REL_TOL * max(abs(reference), 1e-300) + 1e-12 * 0.0
        cons.append({"structure": st, "quantity": what, "attributed_sum": attributed,
                     "reference": reference, "reference_source": source,
                     "rel_diff": (attributed - reference) / reference if reference else 0.0, "passed": bool(ok)})

    for pre, st in STRUCTURES:
        legsum = np.zeros(len(cols))
        for v in leg_table.legs.get(st, {}).values():
            legsum += np.asarray(v)
        for j, c in enumerate(cols):
            att = float(math.fsum(nums[f"{pre}_{c}"]))
            add_check(st, c, att, float(legsum[j]), "segments.csv leg sum")
            if totals is not None:
                tot = totals[st]
                ref = None
                if c == "flights":
                    ref = tot["flights"]
                elif c == "fuel_kg":
                    ref = tot["fuel_kg"]
                elif c == "nox_kg":
                    ref = tot["nox_kg"]
                elif c == "fuel_lto_kg" and "fuel_phase_kg" in tot:
                    ref = tot["fuel_phase_kg"]["LTO"]
                elif c == "fuel_gnd_kg" and "ground" in tot:
                    ref = tot["ground"]["fuel_kg"]
                else:
                    for sp in leg_table.species:
                        if c == f"{_lower(sp)}_lto_kg" and "species_kg" in tot:
                            ref = tot["species_kg"][sp]["LTO"]
                        elif c == f"{_lower(sp)}_gnd_kg" and "ground" in tot:
                            ref = tot["ground"]["species_kg"][sp]
                if ref is not None:
                    add_check(st, c, att, float(ref), "pipeline_totals.json")
        # passengers: every market placed once; passenger-legs equal the network's
        add_check(st, "passengers", float(math.fsum(passengers)),
                  float(totals[st]["passengers"]) if totals else float(math.fsum(passengers)),
                  "pipeline_totals.json" if totals else "demand")
        pl = float(math.fsum(nums["passengers"] * nums[f"{pre}_legs"]))
        add_check(st, "passenger_legs", pl, float(totals[st]["passenger_legs"]) if totals else pl,
                  "pipeline_totals.json" if totals else "routes")

    # ── group summaries (descriptive; the conditions map itself is NW-61) ──
    gm = ["fuel_kg", "nox_kg", "flights"]
    if pops:
        r0 = 25.0 if 25.0 in pops else sorted(pops)[0]
        sp0 = "NOx" if any(c == proxy_suffix("NOx", r0) for c in cols) else None
        if sp0:
            gm.append(proxy_suffix("NOx", r0))
    stack = {**nums}
    groups: Dict = {}
    case = np.asarray(strs["routing_case"])
    endp = np.asarray(strs["endpoint_class"])
    for name, labels in (("by_routing_case", case), ("by_endpoint_class", endp)):
        groups[name] = {str(u): _group_stats(labels == u, stack, gm) for u in sorted(set(labels))}
    for name, vals, edges, unit in (
            ("by_distance_band", dist, DISTANCE_EDGES_NM, "nm"),
            ("by_demand_per_day", nums["passengers_per_day"], DEMAND_EDGES_PER_DAY, "pax/day"),
            ("by_hs_detour", hs_det, DETOUR_EDGES, "x direct")):
        b = _band(vals, edges)
        groups[name] = {_band_label(i, edges, unit): _group_stats(b == i, stack, gm)
                        for i in range(len(edges) + 1) if (b == i).any()}
    identical = np.asarray(strs["routing_identical"]) == "1"
    head = {
        "n_markets": len(keys),
        "passengers": float(passengers.sum()),
        "period_days": period_days,
        "routing_identical": {"n_markets": int(identical.sum()),
                              "share_of_markets": float(identical.mean()) if len(keys) else 0.0,
                              "share_of_passengers": float(passengers[identical].sum() / passengers.sum())},
        "network_totals": {pre: {c: float(math.fsum(nums[f"{pre}_{c}"])) for c in cols} for pre, _ in STRUCTURES},
    }
    meta = {
        "column_order": column_order, "int_columns": int_cols, "digits": int(digits),
        "summary_head": {
            "label": "Market table (NW-59, ADR 0014). Proxy columns are an interim PROXY (ADR 0013), "
                     "not exposure or health burden.",
            "run": run.name, "attribution": "average cost per passenger on each leg",
            "p2p_rule": manifest["p2p_rule"],
            "gauge": "responsive" if manifest["parameters"].get("gauge") else "observed",
            "hubs": manifest["hubs"], "hub_routing": manifest["hub_routing"],
            "species": list(leg_table.species), "species_columns": list(leg_table.species),
            "digits": int(digits), "ground": leg_table.ground,
            "proxy": ({"origin_share": origin_share, "radii_km": sorted(pops),
                       "species": sorted({n for _, n, _ in leg_table.proxy_columns},
                                         key=list(leg_table.species).index)} if pops else None),
            "large_share_of_originating_passengers": large_share,
            "airport_class_counts": {c: int(sum(1 for v in cls.values() if v == c)) for c in ("hub", "large", "small")},
            "columns": column_order, **head},
        "model": {"origin_share": origin_share, "large_share": large_share, "period_days": period_days,
                  "proxy": bool(pops), "species": list(leg_table.species), "ground": leg_table.ground,
                  "p2p_rule": manifest["p2p_rule"], "gauge": "responsive" if manifest["parameters"].get("gauge")
                  else "observed"},
    }
    return MarketTable(meta, keys, strs, nums, cons, groups)


# ═══════════════════════════════════════════════════════════════════════════
# average vs marginal
# ═══════════════════════════════════════════════════════════════════════════
def sample_markets(tab: MarketTable, *, quantiles: Sequence[float] = (1.0 / 3.0, 2.0 / 3.0),
                   per_stratum_cap: int = 3) -> List[_Market]:
    """Deterministic stratified sample for the marginal check.

    Strata: routing case x demand bin (edges at the given passenger quantiles).  Within a stratum
    markets are ordered by passengers then name and ``per_stratum_cap`` evenly spaced ranks are
    taken.  Markets with an endpoint that appears in no other market are skipped (removing them
    would change the airport set, hence the T-100 mix region, not just the demand).
    """
    deg: Dict[str, int] = {}
    for o, d in tab.keys:
        for a in {o, d}:
            deg[a] = deg.get(a, 0) + 1
    pax = tab.num("passengers")
    edges = [float(np.quantile(pax, q)) for q in quantiles]
    bins = _band(pax, edges) if edges else np.zeros(len(pax), dtype=int)
    case = tab.strs("routing_case")
    strata: Dict[Tuple[str, int], List[int]] = {}
    for i, (o, d) in enumerate(tab.keys):
        if deg[o] < 2 or deg[d] < 2:
            continue
        strata.setdefault((case[i], int(bins[i])), []).append(i)
    out: List[_Market] = []
    for key in sorted(strata):
        idx = sorted(strata[key], key=lambda i: (pax[i], tab.keys[i]))
        n = len(idx)
        take = sorted({idx[int(round(j * (n - 1) / max(per_stratum_cap - 1, 1)))] for j in range(min(per_stratum_cap, n))}
                      if per_stratum_cap > 1 else {idx[n // 2]})
        out.extend(tab.keys[i] for i in take)
    return out


@dataclass
class MarginalResult:
    rows: List[Dict]
    meta: Dict

    def summary(self) -> Dict:
        by: Dict = {}
        for st in sorted({r["structure"] for r in self.rows}):
            by[st] = {}
            for m in sorted({r["metric"] for r in self.rows}):
                rs = [r for r in self.rows if r["structure"] == st and r["metric"] == m]
                if not rs:
                    continue
                rel = [abs(r["marginal"] - r["average"]) / max(abs(r["average"]), 1e-300) if r["average"] else
                       (0.0 if r["marginal"] == 0 else float("inf")) for r in rs]
                sa = math.fsum(r["average"] for r in rs)
                sm = math.fsum(r["marginal"] for r in rs)
                by[st][m] = {"n_markets": len(rs), "sum_average": sa, "sum_marginal": sm,
                             "sum_marginal_over_sum_average": (sm / sa) if sa else None,
                             "median_abs_rel_diff": float(np.median(rel)), "max_abs_rel_diff": float(max(rel)),
                             "share_within_1e-6": float(np.mean([x <= 1e-6 for x in rel]))}
        # winner agreement: does (hub_spoke - p2p) have the same sign under both attributions?
        agree: Dict = {}
        for m in sorted({r["metric"] for r in self.rows}):
            per: Dict[_Market, Dict[str, Dict]] = {}
            for r in self.rows:
                if r["metric"] == m:
                    per.setdefault((r["origin"], r["dest"]), {})[r["structure"]] = r
            same, n, flips = 0, 0, []
            for mk_, d in per.items():
                if "hub_spoke" not in d or "p2p" not in d:
                    continue
                da = d["hub_spoke"]["average"] - d["p2p"]["average"]
                dm = d["hub_spoke"]["marginal"] - d["p2p"]["marginal"]
                n += 1
                scale = max(abs(d["hub_spoke"]["average"]), abs(d["p2p"]["average"]),
                            abs(d["hub_spoke"]["marginal"]), abs(d["p2p"]["marginal"]), 1e-300)
                sa = 0 if abs(da) <= TIE_REL * scale else (1 if da > 0 else -1)      # rounding-level = tie
                sm = 0 if abs(dm) <= TIE_REL * scale else (1 if dm > 0 else -1)
                ok = sa == sm
                same += ok
                if not ok:
                    flips.append(list(mk_))
            agree[m] = {"n_markets": n, "share_same_winner": (same / n) if n else None, "flipped": flips}
        return {"label": "average vs marginal attribution (NW-59)", "meta": self.meta,
                "by_structure": by, "sign_agreement": agree,
                "tie_rule": f"|HS - P2P| <= {TIE_REL:g} x the larger value counts as a tie (sign 0)"}


#: differences below this fraction of the values are ties (summation order over ~1e5 legs, not signal)
TIE_REL = 1e-6
METRIC_DEFAULT = ("flights", "fuel_kg", "nox_kg", "nox_lto_kg", "proxy_NOx_R25")


def marginal_check(tab: MarketTable, base_run, runner, *, markets: Sequence[_Market], pops=None,
                   metrics: Sequence[str] = METRIC_DEFAULT,
                   origin_share: float = DEFAULT_ORIGIN_SHARE) -> MarginalResult:
    """Marginal value of each market = base network total - total of the rerun without the market.

    ``runner(market)`` -> directory of a pipeline run on the demand without that market (or an object
    with ``run_many(markets)`` -> {market: dir}).  The metric values (table column suffixes) are read
    from the reruns' segments.csv with the same code that builds the table.
    """
    for m in markets:
        if m not in tab.index:
            raise KeyError(f"market {m} is not in the table")
    base_tot = _network_totals(pathlib.Path(base_run) / "segments.csv", metrics, pops, origin_share)
    runs = runner.run_many(list(markets)) if hasattr(runner, "run_many") else {m: runner(m) for m in markets}
    rows: List[Dict] = []
    for m in markets:
        sub = _network_totals(pathlib.Path(runs[m]) / "segments.csv", metrics, pops, origin_share)
        for pre, st in STRUCTURES:
            for met in metrics:
                rows.append({"origin": m[0], "dest": m[1], "structure": st, "metric": met,
                             "average": tab.value(st, met, m),
                             "marginal": base_tot[st][met] - sub[st][met]})
    return MarginalResult(rows, {"n_markets": len(markets), "metrics": list(metrics),
                                 "attribution_default": "average cost per passenger",
                                 "marginal": "whole-pipeline rerun without the market"})


def _network_totals(segments_csv, metrics: Sequence[str], pops, origin_share: float) -> Dict[str, Dict[str, float]]:
    want_proxy = [m for m in metrics if m.startswith("proxy_")]
    sp = sorted({m.split("_")[1] for m in want_proxy})
    lt = load_segments(segments_csv, pops=pops if want_proxy else None,
                       proxy_species=sp if want_proxy else None, origin_share=origin_share)
    out: Dict[str, Dict[str, float]] = {}
    for st, legs in lt.legs.items():
        arr = np.asarray(list(legs.values())).reshape(len(legs), len(lt.columns))
        sums = arr.sum(axis=0) if len(legs) else np.zeros(len(lt.columns))
        out[st] = {}
        for m in metrics:
            if m not in lt.columns:
                raise KeyError(f"metric {m!r} not available; columns: {list(lt.columns)}")
            out[st][m] = float(sums[lt.columns.index(m)])
    for _, st in STRUCTURES:
        out.setdefault(st, {m: 0.0 for m in metrics})
    return out


# ═══════════════════════════════════════════════════════════════════════════
# rerun without a market (whole pipeline)
# ═══════════════════════════════════════════════════════════════════════════
def pipeline_kwargs_from_manifest(manifest: Mapping, ground=None) -> Dict:
    """run_pipeline keyword arguments that reproduce a run (everything except perf_fn / paths)."""
    import gauge as _gauge
    from ground_emissions import GroundParams, GroundPerf
    prm = manifest["parameters"]
    species = prm.get("species")
    kw: Dict = dict(p2p_rule=manifest["p2p_rule"], scale=float(manifest.get("scale_factor", 1.0)),
                    hub_assign=manifest["hub_assign"], unmapped_treatment=manifest["unmapped_treatment"],
                    species=species, hub_routing=manifest["hub_routing"],
                    single_hub_choice=manifest["single_hub_choice"],
                    p2p_params=_p2p_params_from_manifest(prm.get("p2p_params")),
                    leg_mix=prm.get("leg_mix", "t100"), lf_floor=float(prm.get("lf_floor", 0.0)),
                    min_seats_per_departure=float(prm.get("min_seats_per_departure", 0.0)))
    if prm.get("gauge") == "responsive":
        kw["gauge"] = "responsive"
        kw["gauge_params"] = _gauge.GaugeParams.from_dict(prm["gauge_params"])
    else:
        kw["gauge"] = "observed"
    if prm.get("ground") and ground is not None:
        kw["ground"] = ground
    elif prm.get("ground"):
        gp = dict(manifest["ground"]["params"])
        gp["no_apu_models"] = tuple(gp.get("no_apu_models", ()))
        kw["ground"] = GroundPerf(species, GroundParams(**gp), treatment=manifest["unmapped_treatment"])
    return kw


class PipelineRerun:
    """Reruns the whole pipeline of a base run on the demand without one market (picklable)."""

    def __init__(self, run_dir, demand_path, t100_paths, work_dir, *, perf_cache=None, workers: int = 1,
                 reuse: bool = False, perf_fn=None, ground=None):
        self.reuse = bool(reuse)
        self.perf_fn = perf_fn          # tests inject fakes; None = the run's OpenAP perf / GroundPerf
        self.ground = ground
        self.run_dir = str(run_dir)
        self.demand_path = str(demand_path)
        self.t100_paths = [str(p) for p in t100_paths]
        self.work_dir = str(work_dir)
        self.perf_cache = str(perf_cache) if perf_cache else None
        self.workers = int(workers)

    def __call__(self, market: _Market) -> str:
        from networks import load_demand
        import pipeline
        from perf_cache import CachedPerf
        manifest = load_manifest(self.run_dir)
        demand = [r for r in load_demand(self.demand_path) if (r.origin, r.destination) != tuple(market)]
        out = pathlib.Path(self.work_dir) / f"without_{market[0]}_{market[1]}"
        stamp = {"market": list(market), "base_segments_sha256": _sha256(pathlib.Path(self.run_dir) / "segments.csv"),
                 "demand_sha256": _sha256(self.demand_path)}
        sp = out / "run" / "rerun_stamp.json"
        if self.reuse and sp.is_file() and (out / "run" / "segments.csv").is_file() \
                and json.loads(sp.read_text(encoding="utf-8")) == stamp:
            return str(out / "run")
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        dpath = out / "demand_without.csv"
        with open(dpath, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(["origin", "destination", "passengers"])
            for r in demand:
                w.writerow([r.origin, r.destination, repr(r.passengers)])
        kw = (pipeline_kwargs_from_manifest(manifest, ground=self.ground) if self.ground is not None
              else pipeline_kwargs_from_manifest(manifest))
        perf = self.perf_fn or CachedPerf(path=self.perf_cache, treatment=manifest["unmapped_treatment"],
                                          species=manifest["parameters"].get("species"))
        rd = out / "run"
        rd.mkdir()
        rc = pipeline.run_pipeline(str(dpath), manifest["hubs"], self.t100_paths, str(rd), perf, **kw)
        if rc != 0:
            raise RuntimeError(f"pipeline rerun without {market} exited {rc}")
        for p in rd.iterdir():            # keep only what the check reads (segment_species.csv is large)
            if p.name not in ("segments.csv", "pipeline_totals.json"):
                p.unlink()
        (rd / "rerun_stamp.json").write_text(json.dumps(stamp, sort_keys=True) + "\n", encoding="utf-8")
        dpath.unlink()
        return str(rd)

    def run_many(self, markets: Sequence[_Market]) -> Dict[_Market, str]:
        if self.workers <= 1 or len(markets) <= 1:
            return {m: self(m) for m in markets}
        import concurrent.futures as cf
        import multiprocessing as mp
        with cf.ProcessPoolExecutor(max_workers=self.workers, mp_context=mp.get_context("spawn")) as ex:
            futs = {m: ex.submit(self, m) for m in markets}
            return {m: f.result() for m, f in futs.items()}


# ═══════════════════════════════════════════════════════════════════════════
# text
# ═══════════════════════════════════════════════════════════════════════════
def model_text(meta: Mapping) -> str:
    m = meta["model"]
    return "\n".join([
        "MARKET TABLE - market.py (NW-59, ADR 0014)",
        "==========================================",
        "A market is a directed origin-destination pair with non-zero demand.  Each row attributes the",
        "fuel, flights, NOx and species of both structures (hs = hub-and-spoke, p2p = constructed",
        "point-to-point) to the market, and characterises the market.",
        "",
        "ATTRIBUTION (non-unique: shared legs serve many markets).  Default = AVERAGE COST PER PASSENGER on",
        "each leg: a market gets, from every leg of its route, the leg's value x (market passengers on the",
        "leg) / (all passengers on the leg).  Summed over markets every column equals the structure's",
        "network total (checked in market_summary.json, 'conservation').  This allocates shared legs; it is",
        "not what the network would save by dropping the market.  The MARGINAL attribution (whole-pipeline",
        "rerun without the market) is the check, reported separately by 'cli market-marginal' on a stated",
        "sample.  With --gauge observed the two agree to rounding; with --gauge responsive they differ on",
        "shared legs.",
        "",
        "COLUMNS  hs_/p2p_ prefixes.  flights; fuel_kg, nox_kg = flight (LTO + CCD); fuel_lto_kg and",
        "<species>_lto_kg = below 3,000 ft; fuel_gnd_kg and <species>_gnd_kg = taxi/idle + APU (ground,",
        "NOT inside fuel_kg or nox_kg).  proxy_<species>_R<km> = the interim exposure PROXY (ADR 0013).",
        "Cruise (CCD) mass of species other than NOx is not carried (the proxy gives it zero weight).",
        f"Numbers in the file have {meta['digits']} significant digits (checks use unrounded values).",
        "Species columns present: " + (", ".join(m["species"]) or "none") + " (the run may carry more; the full",
        "table is regenerated by 'cli market-table' without --species-columns).",
        "",
        "EXPOSURE PROXY (interim, ADR 0013): near-ground kg (LTO + ground) of the leg x persons within R km",
        "(WorldPop 2019 USA 1 km, UN-adjusted) of the leg's airports, split between origin and destination",
        f"by origin_share = {m['origin_share']:g} (segments.csv has one LTO and one ground total per leg;",
        "taxi-out and APU make the departure side larger, so 0.5 understates the origin airport).  A person",
        "within R of several airports counts once per airport.  It is NOT exposure and NOT health burden:",
        "it ignores atmospheric transport and chemistry, the cruise contribution to surface ozone and PM2.5",
        "(Barrett et al. 2010), wind and nonlinear ozone chemistry.  Proxy columns present: "
        + ("yes" if m["proxy"] else "no") + ".",
        "",
        "CHARACTERISATION  distance_nm (great circle); passengers_per_day = Q1 passengers / "
        f"{m['period_days']:g}; hs_detour / p2p_detour = routed path length / direct distance;",
        "origin_class / dest_class: hub = a hub of the run; large = non-hub with at least "
        f"{m['large_share']:.2%} of all originating passengers (FAA medium-hub boundary, a",
        "flagged choice); small = every other airport; endpoint_class = the unordered pair.",
        "routing_case: identical_nonstop | identical_connecting | different_connecting |",
        "p2p_nonstop_hs_connecting | hs_nonstop_p2p_connecting; routing_identical = 1 when the two",
        "structures route the market over the same airports (values still differ because leg loads do).",
        "hs_unpriced_legs / p2p_unpriced_legs count route legs with no aircraft mix (contribute nothing).",
        "",
        f"RUN  p2p_rule {m['p2p_rule']}, gauge {m['gauge']}, species {', '.join(m['species']) or 'none'}, "
        f"ground {'on' if m['ground'] else 'off'}.",
        "The routing is REPLAYED from the run's manifest.json with the pipeline's own builders and the table",
        "is refused unless the replayed leg loads equal segments.csv.",
        "",
    ])


# ═══════════════════════════════════════════════════════════════════════════
# CLI:  python -m cli market-table | market-marginal
# ═══════════════════════════════════════════════════════════════════════════
import argparse
import sys


def _repo_root() -> pathlib.Path:
    return pathlib.Path(__file__).resolve().parents[2]


def _floats(text: str) -> List[float]:
    return [float(x) for x in text.split(",") if x.strip()]


def _airports_of_segments(segments_csv) -> List[str]:
    s = set()
    with open(segments_csv, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            s.add(r["origin"])
            s.add(r["dest"])
    return sorted(s)


def _common_args(ap: argparse.ArgumentParser) -> None:
    import exposure_proxy as xp
    ap.add_argument("--run", required=True, help="pipeline output directory (segments.csv, manifest.json, ...)")
    ap.add_argument("--demand", required=True, help="the demand CSV the run used (sha256-checked)")
    ap.add_argument("--t100", required=True, nargs="+", dest="t100_paths",
                    help="the T-100 CSVs the run used, in the run's order (sha256-checked)")
    ap.add_argument("--out", required=True, help="output directory (created)")
    ap.add_argument("--no-proxy", action="store_true", dest="no_proxy",
                    help="fuel/NOx/species columns only (no WorldPop proxy columns)")
    ap.add_argument("--population", default=str(_repo_root() / xp.DEFAULT_POPULATION),
                    help="WorldPop GeoTIFF for the proxy (default: the UN-adjusted 2019 US 1 km file)")
    ap.add_argument("--cache", default=None, help="per-airport population cache (default: next to the file)")
    ap.add_argument("--radii", default="10,25,50", help="proxy radii R in km (default 10,25,50; 25 = default R)")
    ap.add_argument("--origin-share", type=float, default=DEFAULT_ORIGIN_SHARE, dest="origin_share",
                    help="fraction of a leg's near-ground mass placed at its origin (default 0.5, as NW-58)")
    ap.add_argument("--proxy-species", default="all", dest="proxy_species",
                    help="'all' (every species of the run) or a comma list, e.g. NOx,nvPM")
    ap.add_argument("--species-columns", default=None, dest="species_columns",
                    help="keep only these species' columns, comma list (default: every species of the run)")
    ap.add_argument("--digits", type=int, default=12,
                    help="significant digits written (default 12; 9 for the committed tables)")
    ap.add_argument("--large-share", type=float, default=DEFAULT_LARGE_SHARE, dest="large_share",
                    help="a non-hub is 'large' when it originates at least this share of all passengers "
                         "(default 0.0025)")


def _species_cols(args) -> Optional[List[str]]:
    return [s.strip() for s in args.species_columns.split(",") if s.strip()] if args.species_columns else None


def _pops_from_args(args, run: pathlib.Path):
    if args.no_proxy:
        return None, None
    import exposure_proxy as xp
    pop_path = pathlib.Path(args.population)
    if not pop_path.is_file():
        raise FileNotFoundError(f"population file {pop_path} not found (use --no-proxy to skip the proxy)")
    radii = _floats(args.radii)
    for r in radii:
        xp._check_radius(r)
    cache = pathlib.Path(args.cache) if args.cache else xp.default_cache_path(pop_path)
    apop = xp.AirportPopulation(pop_path, cache_path=cache)
    airports = _airports_of_segments(run / "segments.csv")
    pops = {float(r): apop.get(airports, r) for r in radii}
    species = None if args.proxy_species.strip().lower() == "all" else [
        s.strip() for s in args.proxy_species.split(",") if s.strip()]
    return pops, species


def main_table(argv: Optional[Sequence[str]] = None) -> int:
    """Exit codes: 0 ok, 2 bad usage / inputs / replay mismatch (nothing written)."""
    ap = argparse.ArgumentParser(
        prog="cli market-table",
        description="Per-market attribution of fuel, emissions and the interim exposure PROXY (NW-59, ADR 0014).")
    _common_args(ap)
    args = ap.parse_args(list(argv) if argv is not None else None)
    run = pathlib.Path(args.run)
    try:
        if not (run / "segments.csv").is_file():
            raise FileNotFoundError(f"{run / 'segments.csv'} not found")
        pops, species = _pops_from_args(args, run)
        tab = build_market_table(run, args.demand, args.t100_paths, pops=pops, proxy_species=species,
                                 origin_share=args.origin_share, large_share=args.large_share,
                                 species_columns=_species_cols(args), digits=args.digits)
        tab.write(args.out)
    except (OSError, ValueError, KeyError, ReplayMismatch) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    bad = [c for c in tab.conservation if not c["passed"]]
    if bad:
        print(f"WARNING: {len(bad)} conservation checks FAILED (see market_summary.json)", file=sys.stderr)
        return 3
    return 0


def main_marginal(argv: Optional[Sequence[str]] = None) -> int:
    """Average vs marginal attribution on a sample of markets (whole-pipeline reruns)."""
    ap = argparse.ArgumentParser(
        prog="cli market-marginal",
        description="Marginal (leave-one-market-out, whole pipeline) vs average attribution on a sample.")
    _common_args(ap)
    ap.add_argument("--markets", default=None,
                    help="explicit sample, 'ORIG-DEST,ORIG-DEST,...' (default: deterministic stratified sample)")
    ap.add_argument("--per-stratum", type=int, default=3, dest="per_stratum",
                    help="markets per stratum (routing case x demand tercile) in the default sample")
    ap.add_argument("--metrics", default=",".join(METRIC_DEFAULT),
                    help="table column suffixes to compare (default %(default)s)")
    ap.add_argument("--workers", type=int, default=1, help="parallel pipeline reruns")
    ap.add_argument("--perf-cache", default=None, dest="perf_cache",
                    help="the perf cache of the base run (read by every rerun; avoids OpenAP recomputation)")
    ap.add_argument("--reuse", action="store_true",
                    help="reuse reruns already in --work-dir (only if their stamp matches this base run, "
                         "demand and market)")
    ap.add_argument("--work-dir", default=None, dest="work_dir",
                    help="where reruns are written (default: a temporary directory, removed afterwards)")
    args = ap.parse_args(list(argv) if argv is not None else None)
    run = pathlib.Path(args.run)
    try:
        if not (run / "segments.csv").is_file():
            raise FileNotFoundError(f"{run / 'segments.csv'} not found")
        pops, species = _pops_from_args(args, run)
        tab = build_market_table(run, args.demand, args.t100_paths, pops=pops, proxy_species=species,
                                 origin_share=args.origin_share, large_share=args.large_share,
                                 species_columns=_species_cols(args))
        if args.markets:
            markets = []
            for tok in args.markets.split(","):
                o, _, d = tok.strip().partition("-")
                markets.append((o.upper(), d.upper()))
        else:
            markets = sample_markets(tab, per_stratum_cap=args.per_stratum)
        metrics = tuple(m.strip() for m in args.metrics.split(",") if m.strip())
        work = pathlib.Path(args.work_dir) if args.work_dir else pathlib.Path(tempfile.mkdtemp(prefix="nw59_"))
        runner = PipelineRerun(run, args.demand, args.t100_paths, work, perf_cache=args.perf_cache,
                               workers=args.workers, reuse=args.reuse)
        res = marginal_check(tab, run, runner, markets=markets, pops=pops, metrics=metrics,
                             origin_share=args.origin_share)
    except (OSError, ValueError, KeyError, ReplayMismatch, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    finally:
        if not args.work_dir and "work" in locals():
            shutil.rmtree(work, ignore_errors=True)
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    cols = ["origin", "dest", "structure", "metric", "average", "marginal"]
    with open(out / "marginal_vs_average.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(cols)
        for r in res.rows:
            w.writerow([r["origin"], r["dest"], r["structure"], r["metric"], _fmt(r["average"]), _fmt(r["marginal"])])
    summ = res.summary()
    summ["meta"]["sample"] = [list(m) for m in markets]
    summ["meta"]["run"] = run.name
    summ["meta"]["gauge"] = tab.meta["model"]["gauge"]
    summ["meta"]["sampling"] = ("explicit" if args.markets else
                                f"stratified: routing case x demand tercile, {args.per_stratum} per stratum, "
                                "markets whose endpoint appears in no other market skipped")
    (out / "marginal_summary.json").write_text(json.dumps(summ, indent=2) + "\n", encoding="utf-8")
    return 0
