"""
exposure_proxy.py - interim air-quality PROXY (NW-58, ADR 0013).

What it is
----------
Until the GEOS-Chem adjoint is connected (ADR 0004/0006) the air-quality axis is
a labelled proxy: for each network structure and species,

    proxy = sum over airports a of  E_near_ground(a) x P(a, R)

E_near_ground(a)  kg of the species emitted below 3,000 ft at airport a (the LTO
                  phase of segments.csv; plus taxi/idle/APU columns when NW-55
                  adds them); cruise/climb/descent above 3,000 ft (CCD) gets
                  ZERO weight.
P(a, R)           WorldPop 2019 persons whose 1 km cell CENTRE lies within R km
                  (great circle, sphere radius 6371 km) of the airport.
Unit              kg x persons ("proxy kg-persons").  It is not a concentration,
                  an exposure, or a health burden.

R = 25 km is the default; 10 and 50 km are sensitivity cases (ADR 0013).

Pipeline contract
-----------------
Post-processing only: it reads a run's ``segments.csv`` (columns
``<species>_lto_kg`` / ``<species>_ccd_kg`` from NW-51) and never touches
``pipeline.py``.  Optional NW-55 ground columns are accepted when present:
``<species>_gnd_dep_kg`` (placed at the segment origin), ``<species>_gnd_arr_kg``
(at the destination) and ``<species>_gnd_kg`` (split with ``origin_share``).

Flagged modelling choices (reversible; NOT ADRs)
------------------------------------------------
* ORIGIN SHARE.  segments.csv gives one LTO mass per segment (take-off + climb-out
  at the origin AND approach + landing at the destination); the split between
  the two ends is not recorded.  ``origin_share`` (default 0.5) places that
  fraction at the origin and the rest at the destination.  Because the total is
  conserved and flows are largely two-way, the proxy is not very sensitive to
  it; 0 and 1 are provided as sensitivity bounds.
* CELL-CENTRE INCLUSION.  A 1 km cell is in or out by its centre; the
  boundary error is O(cell size / R) (about 4% of the annulus at R = 25 km).
* The same person within R of several airports is counted once per airport (the
  proxy is a sum over airports).  Population is not de-duplicated.
* Airports outside the raster (Canada, Mexico, Puerto Rico, ...) get zero
  population; they still carry emissions, so the proxy undercounts there.

Per-airport population cache
----------------------------
``AirportPopulation`` computes P(a, R) once and stores it in a JSON cache keyed
by the SHA-256 of the WorldPop file, the algorithm tag and each airport's
coordinates.  A cache written for another file is never reused; the 1 GB raster
is not read when everything asked for is cached.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import pathlib
import sys
from dataclasses import dataclass
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

import population as _pop

EARTH_RADIUS_KM = 6371.0
KM_PER_DEG_LAT = math.radians(1.0) * EARTH_RADIUS_KM
ALGORITHM = "cell-centre-haversine-v1"

DEFAULT_RADIUS_KM = 25.0
DEFAULT_RADII_KM = (10.0, 25.0, 50.0)
DEFAULT_ORIGIN_SHARE = 0.5
#: species the task requires at least; the CLI uses every species found.
PROXY_SPECIES = ("NOx", "nvPM", "SO4", "CO", "HC")

PROXY_LABEL = ("EXPOSURE PROXY (ADR 0013): near-ground emissions x WorldPop population within R km "
               "- not exposure, not health burden")

# Each phrase the tests (and a reader) look for is kept on ONE line.
LIMITATIONS_TEXT = """\
LIMITATIONS OF THE EXPOSURE PROXY (ADR 0013, accepted)
  What it is: the interim air-quality axis until the adjoint is connected.
  Proxy = sum over airports of near-ground emissions (LTO below 3,000 ft, plus
  taxi, idle and APU once implemented) x WorldPop 2019 population within
  radius R of the airport.  R = 25 km is the default; 10 km and 50 km are sensitivity cases.
  Cruise emissions get zero weight in the proxy.
  What it captures: where near-ground emissions are released and how many people
  live close to them (the hub-concentration effect).
  What it ignores: atmospheric transport and chemistry, the cruise contribution
  to surface ozone and PM2.5 (Barrett et al. 2010 find it is large), wind direction,
  and nonlinear ozone chemistry.
  Proxy results must be labelled as proxy results and must not be presented as exposure or health burden.
  When the adjoint is available, the proxy is kept as a comparison and replaced as
  the headline axis.
  Population: WorldPop unconstrained 1 km 2019 USA, UN-adjusted (CC-BY-4.0),
  US only, so Canadian and Mexican population counts as zero.
"""


# ═══════════════════════════════════════════════════════════════════════════
# population within R
# ═══════════════════════════════════════════════════════════════════════════
def _check_radius(radius_km: float) -> float:
    r = float(radius_km)
    if not (math.isfinite(r) and r > 0.0):
        raise ValueError(f"radius_km must be finite and > 0, got {radius_km!r}")
    return r


def population_within(pg: "_pop.PopulationGrid", lat: float, lon: float, radius_km: float) -> float:
    """Persons in cells of ``pg`` whose centre is within ``radius_km`` of (lat, lon).

    Great-circle (haversine) distance on a sphere of radius 6371 km.  Cells
    outside the raster contribute nothing (an airport outside it gets 0.0).
    Longitude wrap-around at +-180 is not handled (US-only raster).
    """
    r = _check_radius(radius_km)
    lat, lon = float(lat), float(lon)
    if not (math.isfinite(lat) and math.isfinite(lon) and -90.0 <= lat <= 90.0):
        raise ValueError(f"bad airport coordinates ({lat!r}, {lon!r})")
    dlat = math.degrees(r / EARTH_RADIUS_KM)
    la0, la1 = max(lat - dlat, -90.0), min(lat + dlat, 90.0)
    cmax = math.cos(math.radians(max(abs(la0), abs(la1))))
    dlon = 180.0 if cmax < 1e-6 else min(180.0, math.degrees(r / EARTH_RADIUS_KM) / cmax)
    le, oe = pg.lat_edges, pg.lon_edges
    i0 = max(int(np.searchsorted(le, la0, side="right")) - 1, 0)
    i1 = min(int(np.searchsorted(le, la1, side="left")), le.size - 1)
    j0 = max(int(np.searchsorted(oe, lon - dlon, side="right")) - 1, 0)
    j1 = min(int(np.searchsorted(oe, lon + dlon, side="left")), oe.size - 1)
    if i1 <= i0 or j1 <= j0:
        return 0.0
    clat = np.radians(0.5 * (le[i0:i1] + le[i0 + 1:i1 + 1]))
    clon = np.radians(0.5 * (oe[j0:j1] + oe[j0 + 1:j1 + 1]))
    p1, l1 = math.radians(lat), math.radians(lon)
    a = (np.sin((clat - p1) / 2.0)[:, None] ** 2
         + math.cos(p1) * np.cos(clat)[:, None] * np.sin((clon - l1) / 2.0)[None, :] ** 2)
    dist = 2.0 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))
    block = np.asarray(pg.counts[i0:i1, j0:j1], dtype=np.float64)
    return float(block[dist <= r].sum())


def _sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 22):
            h.update(chunk)
    return h.hexdigest()


def _rkey(r: float) -> str:
    return f"{float(r):g}"


def default_cache_path(population_path) -> pathlib.Path:
    p = pathlib.Path(population_path)
    return p.parent / f"airport_population_proxy_{_sha256_file(p)[:12]}.json"


class AirportPopulation:
    """P(airport, R) for a WorldPop file, computed once and cached (see module doc)."""

    def __init__(self, population_path, cache_path=None, coords: Optional[Mapping] = None,
                 year: int = 2019, source: str = "WorldPop USA 1 km UN-adjusted"):
        self.path = pathlib.Path(population_path)
        self.sha256 = _sha256_file(self.path)
        self.cache_path = pathlib.Path(cache_path) if cache_path is not None else None
        self._coords = coords
        self.year, self.source = year, source
        self._grid: Optional["_pop.PopulationGrid"] = None
        self._cache: Dict = {"population_sha256": self.sha256, "population_file": self.path.name,
                             "algorithm": ALGORITHM, "radii_km": {}}
        if self.cache_path is not None and self.cache_path.exists():
            c = json.loads(self.cache_path.read_text(encoding="utf-8"))
            if c.get("population_sha256") == self.sha256 and c.get("algorithm") == ALGORITHM:
                self._cache = c

    def coords(self) -> Mapping:
        if self._coords is not None:
            return self._coords
        import distance
        return distance.AIRPORT_COORDS

    def _load(self):
        if self._grid is None:
            self._grid, _ = _pop.read_geotiff_counts(self.path, self.year, self.source)
        return self._grid

    def get(self, airports: Iterable[str], radius_km: float) -> Dict[str, float]:
        """{airport: persons within radius_km}; KeyError names airports without coordinates."""
        r = _check_radius(radius_km)
        coords = self.coords()
        airports = sorted(set(airports))
        missing = [a for a in airports if a not in coords]
        if missing:
            raise KeyError(f"airports without coordinates (cannot be population-weighted): {missing}")
        table = self._cache["radii_km"].setdefault(_rkey(r), {})
        todo = []
        for a in airports:
            lat, lon = (float(x) for x in coords[a])
            e = table.get(a)
            if e is None or e["lat"] != lat or e["lon"] != lon:
                todo.append((a, lat, lon))
        if todo:
            g = self._load()
            for a, lat, lon in todo:
                table[a] = {"lat": lat, "lon": lon, "persons": population_within(g, lat, lon, r)}
            self._save()
        return {a: float(table[a]["persons"]) for a in airports}

    def _save(self) -> None:
        if self.cache_path is None:
            return
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(json.dumps(self._cache, indent=1, sort_keys=True) + "\n",
                                   encoding="utf-8")

    def provenance(self) -> Dict:
        return {"file": self.path.name, "sha256": self.sha256, "year": self.year,
                "source": self.source, "algorithm": ALGORITHM}


# ═══════════════════════════════════════════════════════════════════════════
# near-ground emissions from segments.csv
# ═══════════════════════════════════════════════════════════════════════════
@dataclass(frozen=True)
class NearGround:
    """emissions[structure][airport][species] = kg placed at that airport."""
    emissions: Dict[str, Dict[str, Dict[str, float]]]
    species: Tuple[str, ...]
    phases: Tuple[str, ...]
    origin_share: float


def _num(x: str, what: str) -> float:
    v = float(x)
    if not math.isfinite(v) or v < 0.0:
        raise ValueError(f"{what}: expected a finite non-negative mass, got {x!r}")
    return v


def read_near_ground(segments_csv, *, origin_share: float = DEFAULT_ORIGIN_SHARE,
                     species: Optional[Sequence[str]] = None) -> NearGround:
    """Per structure, airport and species: near-ground kg (LTO [+ ground phases]).

    Cruise (``_ccd_kg``) is never read.  ``species`` None = every species with an
    ``_lto_kg`` column (except fuel); a named species with no column is an error.
    """
    s = float(origin_share)
    if not (math.isfinite(s) and 0.0 <= s <= 1.0):
        raise ValueError(f"origin_share must be in [0, 1], got {origin_share!r}")
    path = pathlib.Path(segments_csv)
    with open(path, newline="", encoding="utf-8") as f:
        rd = csv.DictReader(f)
        cols = list(rd.fieldnames or [])
        found = tuple(c[:-len("_lto_kg")] for c in cols if c.endswith("_lto_kg") and c != "fuel_lto_kg")
        if not found:
            raise ValueError(f"{path}: no <species>_lto_kg columns; run the pipeline with species "
                             "(--species all, NW-51): total NOx is cruise-dominated and must not be "
                             "population-weighted")
        names = tuple(species) if species is not None else found
        absent = [n for n in names if n not in found]
        if absent:
            raise ValueError(f"{path}: species {absent} have no <species>_lto_kg column (found {list(found)})")
        gnd = {"gnd_dep": {n: f"{n}_gnd_dep_kg" for n in names if f"{n}_gnd_dep_kg" in cols},
               "gnd_arr": {n: f"{n}_gnd_arr_kg" for n in names if f"{n}_gnd_arr_kg" in cols},
               "gnd": {n: f"{n}_gnd_kg" for n in names if f"{n}_gnd_kg" in cols}}
        phases = ("lto",) + tuple(k for k, v in gnd.items() if v)
        out: Dict[str, Dict[str, Dict[str, float]]] = {}
        for ln, row in enumerate(rd, start=2):
            st, o, d = row["structure"], row["origin"], row["dest"]
            tbl = out.setdefault(st, {})
            def put(ap: str, sp: str, kg: float) -> None:
                a = tbl.setdefault(ap, {})
                a[sp] = a.get(sp, 0.0) + kg
            for n in names:
                what = f"{path.name} line {ln} {n}"
                lto = _num(row[f"{n}_lto_kg"], what)
                put(o, n, s * lto)
                put(d, n, (1.0 - s) * lto)
                if n in gnd["gnd_dep"]:
                    put(o, n, _num(row[gnd["gnd_dep"][n]], what))
                if n in gnd["gnd_arr"]:
                    put(d, n, _num(row[gnd["gnd_arr"][n]], what))
                if n in gnd["gnd"]:
                    g = _num(row[gnd["gnd"][n]], what)
                    put(o, n, s * g)
                    put(d, n, (1.0 - s) * g)
    return NearGround(emissions=out, species=names, phases=phases, origin_share=s)


# ═══════════════════════════════════════════════════════════════════════════
# the proxy
# ═══════════════════════════════════════════════════════════════════════════
def airports_of(ng: NearGround) -> List[str]:
    return sorted({a for st in ng.emissions.values() for a in st})


def _pop_for(pops: Mapping, r: float, a: str) -> float:
    try:
        return float(pops[r][a])
    except KeyError:
        raise KeyError(f"no population for airport {a!r} at R={r:g} km") from None


def airport_rows(ng: NearGround, pops: Mapping[float, Mapping[str, float]]) -> List[Dict]:
    """One row per (structure, species, R, airport) with non-zero emission, sorted."""
    rows = []
    for st in sorted(ng.emissions):
        for r in sorted(pops):
            for sp in ng.species:
                for a in sorted(ng.emissions[st]):
                    kg = ng.emissions[st][a].get(sp, 0.0)
                    p = _pop_for(pops, r, a)
                    rows.append({"structure": st, "species": sp, "radius_km": r, "airport": a,
                                 "kg": kg, "persons": p, "proxy": kg * p})
    return rows


def compute_proxy(ng: NearGround, pops: Mapping[float, Mapping[str, float]]) -> Dict:
    """result[structure][species][R] = {proxy_kg_person, proxy_near_ground_kg,
    proxy_mean_population_persons (emission-weighted), proxy_airports_n}."""
    res: Dict = {}
    for st in sorted(ng.emissions):
        for sp in ng.species:
            for r in sorted(pops):
                kgs, prox, n = [], [], 0
                for a in sorted(ng.emissions[st]):
                    kg = ng.emissions[st][a].get(sp, 0.0)
                    p = _pop_for(pops, r, a)
                    kgs.append(kg)
                    prox.append(kg * p)
                    n += kg > 0.0
                k, v = math.fsum(kgs), math.fsum(prox)
                res.setdefault(st, {}).setdefault(sp, {})[r] = {
                    "proxy_kg_person": v, "proxy_near_ground_kg": k,
                    "proxy_mean_population_persons": v / k if k > 0.0 else 0.0,
                    "proxy_airports_n": n}
    return res


def proxy_value(segments_csv, ap: AirportPopulation, species: str, radius_km: float,
                origin_share: float) -> Tuple[float, float]:
    """(p2p, hub_spoke) proxy kg-persons for one species: the sensitivity metric."""
    ng = read_near_ground(segments_csv, origin_share=origin_share, species=(species,))
    pops = {float(radius_km): ap.get(airports_of(ng), radius_km)}
    res = compute_proxy(ng, pops)
    return tuple(res.get(st, {}).get(species, {}).get(float(radius_km), {}).get("proxy_kg_person", 0.0)
                 for st in ("p2p", "hub_spoke"))


# ═══════════════════════════════════════════════════════════════════════════
# outputs
# ═══════════════════════════════════════════════════════════════════════════
def _g(x: float) -> str:
    return repr(float(x))


def _ratio(num: float, den: float) -> str:
    return "" if den == 0.0 else _g(num / den)


def model_text(prov: Mapping, ng: NearGround, radii: Sequence[float], default_r: float,
               run_name: str) -> str:
    return "\n".join([
        "EXPOSURE PROXY - exposure_proxy.py (NW-58, ADR 0013)",
        "====================================================",
        "Every number in this directory is a PROXY: kg of near-ground emissions x persons within",
        "R km of the airport, summed over airports.  It is NOT exposure and NOT health burden.",
        "",
        f"Run read           : {run_name}/segments.csv",
        f"Species            : {', '.join(ng.species)}",
        f"Near-ground phases : {', '.join(ng.phases)}  (lto = below 3,000 ft; cruise = ccd gets zero weight)",
        f"Radii R (km)       : {', '.join(_rkey(r) for r in radii)}; default {_rkey(default_r)}",
        f"origin_share       : {ng.origin_share:g}  (fraction of each segment's LTO mass placed at its origin,",
        "                     the rest at its destination; segments.csv does not separate take-off from",
        "                     approach, so this is a flagged, reversible choice; 0 and 1 are the bounds)",
        f"Population         : {prov['source']}, year {prov['year']}, file {prov['file']}",
        f"                     sha256 {prov['sha256']}",
        f"Inclusion rule     : a 1 km cell counts if its centre is within R km (great circle, sphere 6371 km)",
        "Double counting    : a person within R of several airports is counted once per airport.",
        "Outside the raster : an airport outside the WorldPop file has zero population.",
        "",
        LIMITATIONS_TEXT,
    ])


def write_outputs(out_dir, ng: NearGround, pops: Mapping[float, Mapping[str, float]], coords: Mapping,
                  prov: Mapping, default_r: float, run_name: str) -> None:
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    res = compute_proxy(ng, pops)
    radii = sorted(pops)

    with open(out / "exposure_proxy_by_structure.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["structure", "species", "radius_km", "proxy_near_ground_kg", "proxy_kg_person",
                    "proxy_mean_population_persons", "proxy_airports_n"])
        for st in sorted(res):
            for sp in ng.species:
                for r in radii:
                    v = res[st][sp][r]
                    w.writerow([st, sp, _rkey(r), _g(v["proxy_near_ground_kg"]), _g(v["proxy_kg_person"]),
                                _g(v["proxy_mean_population_persons"]), v["proxy_airports_n"]])

    with open(out / "exposure_proxy_by_airport.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["structure", "species", "radius_km", "airport", "lat", "lon", "proxy_near_ground_kg",
                    "proxy_population_within_radius_persons", "proxy_kg_person"])
        for x in airport_rows(ng, pops):
            if x["kg"] == 0.0:
                continue
            lat, lon = coords[x["airport"]]
            w.writerow([x["structure"], x["species"], _rkey(x["radius_km"]), x["airport"], _g(lat), _g(lon),
                        _g(x["kg"]), _g(x["persons"]), _g(x["proxy"])])

    ratios = []
    with open(out / "exposure_proxy_hs_over_p2p.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["species", "radius_km", "proxy_hs_over_p2p", "proxy_raw_near_ground_hs_over_p2p",
                    "proxy_population_weighting_factor"])
        if "p2p" in res and "hub_spoke" in res:
            for sp in ng.species:
                for r in radii:
                    p, h = res["p2p"][sp][r], res["hub_spoke"][sp][r]
                    pr = _ratio(h["proxy_kg_person"], p["proxy_kg_person"])
                    rr = _ratio(h["proxy_near_ground_kg"], p["proxy_near_ground_kg"])
                    wf = ("" if pr == "" or rr == "" or float(rr) == 0.0 else _g(float(pr) / float(rr)))
                    w.writerow([sp, _rkey(r), pr, rr, wf])
                    ratios.append({"species": sp, "radius_km": r,
                                   "proxy_hs_over_p2p": float(pr) if pr else None,
                                   "proxy_raw_near_ground_hs_over_p2p": float(rr) if rr else None})

    js = {
        "label": PROXY_LABEL,
        "run": run_name,
        "default_radius_km": default_r,
        "radii_km": radii,
        "origin_share": ng.origin_share,
        "species": list(ng.species),
        "near_ground_phases": list(ng.phases),
        "population": dict(prov),
        "units": "proxy kg-persons = kg near-ground emission x persons within R km, summed over airports",
        "proxy_by_structure": {st: {sp: {_rkey(r): res[st][sp][r] for r in radii} for sp in ng.species}
                               for st in sorted(res)},
        "proxy_hs_over_p2p": ratios,
        "limitations": LIMITATIONS_TEXT.splitlines(),
    }
    (out / "exposure_proxy.json").write_text(json.dumps(js, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    (out / "MODEL.txt").write_text(model_text(prov, ng, radii, default_r, run_name), encoding="utf-8")


# ═══════════════════════════════════════════════════════════════════════════
# CLI:  python -m cli exposure-proxy --run DIR --out DIR
# ═══════════════════════════════════════════════════════════════════════════
def _repo_root() -> pathlib.Path:
    return pathlib.Path(__file__).resolve().parents[2]


DEFAULT_POPULATION = "data/bts-cache/population/usa_ppp_2019_1km_Aggregated_UNadj.tif"


def _floats(text: str) -> List[float]:
    return [float(x) for x in text.split(",") if x.strip()]


def main(argv: Optional[Sequence[str]] = None, coords: Optional[Mapping] = None) -> int:
    """Exit codes: 0 ok, 2 bad usage / inputs."""
    ap = argparse.ArgumentParser(
        prog="cli exposure-proxy",
        description="Interim exposure PROXY (ADR 0013): near-ground emissions x population within R km.")
    ap.add_argument("--run", required=True, help="pipeline output directory containing segments.csv")
    ap.add_argument("--out", required=True, help="output directory (created)")
    ap.add_argument("--population", default=str(_repo_root() / DEFAULT_POPULATION),
                    help="WorldPop GeoTIFF (default: the UN-adjusted 2019 US 1 km file in data/bts-cache)")
    ap.add_argument("--cache", default=None,
                    help="per-airport population cache (default: next to the population file, named by its hash)")
    ap.add_argument("--radii", default=",".join(_rkey(r) for r in DEFAULT_RADII_KM),
                    help="comma-separated R in km (default 10,25,50)")
    ap.add_argument("--default-radius", type=float, default=DEFAULT_RADIUS_KM, dest="default_radius",
                    help="the headline R in km (default 25)")
    ap.add_argument("--origin-share", type=float, default=DEFAULT_ORIGIN_SHARE, dest="origin_share",
                    help="fraction of a segment's LTO mass placed at its origin (default 0.5)")
    ap.add_argument("--species", default="all", help="'all' (every species in segments.csv) or comma list")
    args = ap.parse_args(list(argv) if argv is not None else None)

    run = pathlib.Path(args.run)
    seg = run / "segments.csv"
    if not seg.is_file():
        print(f"ERROR: {seg} not found", file=sys.stderr)
        return 2
    pop_path = pathlib.Path(args.population)
    if not pop_path.is_file():
        print(f"ERROR: population file {pop_path} not found", file=sys.stderr)
        return 2
    try:
        radii = sorted(set(_floats(args.radii)) | {float(args.default_radius)})
        for r in radii:
            _check_radius(r)
        species = None if args.species.strip().lower() == "all" else tuple(
            s.strip() for s in args.species.split(",") if s.strip())
        ng = read_near_ground(seg, origin_share=args.origin_share, species=species)
        cache = pathlib.Path(args.cache) if args.cache else default_cache_path(pop_path)
        apop = AirportPopulation(pop_path, cache_path=cache, coords=coords)
        airports = airports_of(ng)
        pops = {r: apop.get(airports, r) for r in radii}
        write_outputs(args.out, ng, pops, apop.coords(), apop.provenance(), float(args.default_radius),
                      run.name)
    except (ValueError, KeyError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


# ═══════════════════════════════════════════════════════════════════════════
# sensitivity harness (NW-46) integration
# ═══════════════════════════════════════════════════════════════════════════
UNIT = "proxy kg-persons"


def sensitivity_metrics(population_path, *, cache_path=None, coords: Optional[Mapping] = None,
                        species: Sequence[str] = PROXY_SPECIES,
                        radius_km: float = DEFAULT_RADIUS_KM,
                        extra_radii: Sequence[float] = (10.0, 50.0),
                        origin_share: float = DEFAULT_ORIGIN_SHARE,
                        origin_shares: Sequence[float] = (0.0, 1.0)):
    """Metrics for ``sensitivity.run_sensitivity``: per species the baseline proxy
    ``exposure_proxy_<sp>`` (R = radius_km, origin_share) plus HIDDEN variants
    ``exposure_proxy_<sp>@R<r>`` and ``exposure_proxy_<sp>@origin<s>`` that the
    axes from :func:`proxy_radius_axis` / :func:`proxy_origin_share_axis` report
    under the baseline name.  The run must have been made with species."""
    import sensitivity as S

    apop = AirportPopulation(population_path, cache_path=cache_path, coords=coords)
    seen: Dict[tuple, Dict] = {}

    def make(sp: str, r: float, s: float, name: str, hidden: bool) -> "S.Metric":
        def extract(run) -> Tuple[float, float]:
            seg = pathlib.Path(run.out_dir) / "segments.csv"
            return proxy_value(seg, apop, sp, r, s)
        return S.Metric(name=name, unit=UNIT, extract=extract, hidden=hidden,
                        model_note=LIMITATIONS_TEXT)

    out = []
    for sp in species:
        out.append(make(sp, radius_km, origin_share, f"exposure_proxy_{sp}", False))
        for r in extra_radii:
            out.append(make(sp, r, origin_share, f"exposure_proxy_{sp}@R{_rkey(r)}", True))
        for s in origin_shares:
            out.append(make(sp, radius_km, s, f"exposure_proxy_{sp}@origin{_rkey(s)}", True))
    return out


def proxy_radius_axis(base, *, radii: Sequence[float] = (10.0, 50.0),
                      species: Sequence[str] = PROXY_SPECIES):
    """Axis 'proxy_radius_R': the proxy at other radii (ADR 0013: 10 and 50 km).
    Re-reads the baseline run (no extra pipeline run); needs sensitivity_metrics
    built with the same ``extra_radii``/``species``."""
    import sensitivity as S
    levels = tuple(S.Level(f"R = {_rkey(r)} km (proxy)", (base,),
                           f"proxy with population within {_rkey(r)} km instead of the default",
                           alias=tuple((f"exposure_proxy_{sp}", f"exposure_proxy_{sp}@R{_rkey(r)}")
                                       for sp in species))
                   for r in radii)
    return S.Axis("proxy_radius_R", "exposure proxy: radius R of the population weighting (ADR 0013)", levels)


def proxy_origin_share_axis(base, *, shares: Sequence[float] = (0.0, 1.0),
                            species: Sequence[str] = PROXY_SPECIES):
    """Axis 'proxy_origin_share': where a segment's LTO mass is placed (all at the
    destination / all at the origin), the flagged NW-58 assumption."""
    import sensitivity as S
    levels = tuple(S.Level(f"origin_share = {_rkey(s)} (proxy)", (base,),
                           "fraction of each segment's LTO mass placed at its origin",
                           alias=tuple((f"exposure_proxy_{sp}", f"exposure_proxy_{sp}@origin{_rkey(s)}")
                                       for sp in species))
                   for s in shares)
    return S.Axis("proxy_origin_share", "exposure proxy: origin/destination split of LTO mass (NW-58)", levels)


if __name__ == "__main__":
    sys.exit(main())
