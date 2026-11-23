"""
population.py — open gridded population: grids, area-conservative regridding,
GeoTIFF reader and a reproducible fetch + manifest (NW-43).

Dataset choice (see data/population-manifest.json for hashes and licence)
------------------------------------------------------------------------
Primary: WorldPop "Unconstrained individual countries 2000-2020 UN adjusted
(1 km)", United States, population year 2019, persons per ~1 km cell
(30 arc-second), CC-BY-4.0, DOI 10.5258/SOTON/WP00670.  The non-UN-adjusted
file is cached too, as a sensitivity alternative.

Why not GPWv4: its downloads at SEDAC need a NASA Earthdata login, so a
reader cannot reproduce the fetch unauthenticated; WorldPop is directly
downloadable over HTTPS.  WorldPop is CC-BY-4.0, so redistributing derived
numbers on the public site is fine with attribution.

ASSUMPTION (flagged, reversible): the file covers the US only.  Population in
Canada/Mexico (downwind of US emissions) is therefore NOT counted in the
population-weighted exposure.

Regridding
----------
Counts are conservative under splitting: a source cell's people are divided
among destination cells in proportion to the overlapping AREA of the
lat/lon cells (area on the sphere is proportional to d(sin lat) * d(lon)),
assuming people are uniformly spread inside a source cell.  Sums, not
averages — ``regrid_counts`` conserves the total whenever the destination
covers the source.  The operator is separable, so it is computed as
``Wlat @ counts @ Wlon.T`` in row chunks (the 1 km file is ~1 GB as float32).

Longitude wrap-around (cells straddling +-180) is not handled; both grids must
use the same longitude convention (-180..180).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
from dataclasses import dataclass
from datetime import date
from typing import Optional

import numpy as np

# --------------------------------------------------------------------------- grids


def _check_edges(name: str, e: np.ndarray, lo: float, hi: float) -> np.ndarray:
    e = np.asarray(e, dtype=float)
    if e.ndim != 1 or e.size < 2:
        raise ValueError(f"{name} must be 1-D with at least 2 edges")
    if not np.all(np.isfinite(e)):
        raise ValueError(f"{name} must be finite")
    if not np.all(np.diff(e) > 0):
        raise ValueError(f"{name} must be strictly increasing")
    if e[0] < lo or e[-1] > hi:
        raise ValueError(f"{name} must lie within [{lo}, {hi}]")
    return e


@dataclass(frozen=True)
class Grid:
    """A regular or irregular lat/lon grid given by cell edges (degrees)."""

    lat_edges: np.ndarray
    lon_edges: np.ndarray

    def __post_init__(self):
        object.__setattr__(self, "lat_edges", _check_edges("lat_edges", self.lat_edges, -90.0, 90.0))
        object.__setattr__(self, "lon_edges", _check_edges("lon_edges", self.lon_edges, -180.0, 360.0))

    @property
    def shape(self) -> tuple[int, int]:
        return (self.lat_edges.size - 1, self.lon_edges.size - 1)

    def cell_area_weights(self) -> np.ndarray:
        """Relative cell areas (unit sphere, steradians)."""
        return np.outer(np.diff(np.sin(np.radians(self.lat_edges))),
                        np.radians(np.diff(self.lon_edges)))


@dataclass(frozen=True)
class PopulationGrid:
    """Persons per cell on a lat/lon grid.  `year` and `source` are carried
    so results can state which population they used."""

    counts: np.ndarray
    lat_edges: np.ndarray
    lon_edges: np.ndarray
    year: int
    source: str

    @property
    def grid(self) -> Grid:
        return Grid(self.lat_edges, self.lon_edges)


# ----------------------------------------------------------------------- regridding


def _overlap_matrix(src: np.ndarray, dst: np.ndarray, transform=None) -> np.ndarray:
    """W[i, j] = fraction of source cell j lying in destination cell i,
    measured in `transform(coordinate)` (identity for lon, sin for lat)."""
    f = (lambda x: x) if transform is None else transform
    s, d = f(src), f(dst)
    lo = np.maximum(d[:-1, None], s[None, :-1])
    hi = np.minimum(d[1:, None], s[None, 1:])
    return np.clip(hi - lo, 0.0, None) / np.diff(s)[None, :]


def regrid_counts(counts, src_lat_edges, src_lon_edges, dst_lat_edges, dst_lon_edges,
                  chunk_rows: int = 256) -> np.ndarray:
    """Conservatively redistribute `counts` (persons per cell) onto a new grid.

    Returns an array of shape (len(dst_lat_edges)-1, len(dst_lon_edges)-1).
    People are split by sin(lat) x lon overlap area.  Destination area that
    does not cover the source simply receives nothing; source people outside
    the destination are dropped (the caller can compare totals).
    """
    counts = np.asarray(counts)
    if counts.ndim != 2:
        raise ValueError("counts must be 2-D (lat, lon)")
    sl = _check_edges("src_lat_edges", src_lat_edges, -90.0, 90.0)
    so = _check_edges("src_lon_edges", src_lon_edges, -180.0, 360.0)
    dl = _check_edges("dst_lat_edges", dst_lat_edges, -90.0, 90.0)
    do = _check_edges("dst_lon_edges", dst_lon_edges, -180.0, 360.0)
    if counts.shape != (sl.size - 1, so.size - 1):
        raise ValueError(f"counts shape {counts.shape} does not match source edges "
                         f"{(sl.size - 1, so.size - 1)}")
    if not np.all(np.isfinite(counts)):
        raise ValueError("counts must be finite")
    wlat = _overlap_matrix(sl, dl, lambda x: np.sin(np.radians(x)))
    wlon = _overlap_matrix(so, do)
    out = np.zeros((dl.size - 1, do.size - 1))
    for a in range(0, counts.shape[0], chunk_rows):
        b = min(a + chunk_rows, counts.shape[0])
        out += wlat[:, a:b] @ (counts[a:b].astype(float) @ wlon.T)
    return out


# ------------------------------------------------------------------- GeoTIFF reader

_TAG_PIXEL_SCALE, _TAG_TIEPOINT, _TAG_GEOKEYS, _TAG_NODATA = 33550, 33922, 34735, 42113


def read_geotiff_counts(path, year: int, source: str) -> tuple[PopulationGrid, dict]:
    """Read a single-band, north-up, geographic (EPSG:4326) GeoTIFF of
    persons-per-cell using Pillow (no GDAL dependency).

    Cells equal to the file's nodata value are set to 0 persons; the number of
    such cells and the raw total are returned in the info dict so nothing is
    dropped silently.  Rows are flipped so latitude edges ascend.
    """
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = None
    im = Image.open(path)
    tags = im.tag_v2
    for t in (_TAG_PIXEL_SCALE, _TAG_TIEPOINT):
        if t not in tags:
            raise ValueError(f"{path}: missing GeoTIFF tag {t}; not a georeferenced north-up raster")
    sx, sy, _ = tags[_TAG_PIXEL_SCALE]
    ti, tj, _, x0, y0, _ = tags[_TAG_TIEPOINT]
    if ti != 0 or tj != 0:
        raise ValueError(f"{path}: tiepoint not at pixel (0,0)")
    keys = list(tags.get(_TAG_GEOKEYS, ()))
    geokeys = {keys[i]: keys[i + 3] for i in range(4, len(keys) - 3, 4)}
    if geokeys.get(1025, 1) != 1:
        raise ValueError(f"{path}: only RasterPixelIsArea rasters are supported")
    if geokeys.get(2048, 4326) != 4326:
        raise ValueError(f"{path}: only geographic WGS84 (EPSG:4326) rasters are supported")
    nodata = float(tags[_TAG_NODATA]) if _TAG_NODATA in tags else None
    a = np.array(im, dtype=np.float32)  # writable copy
    n_nodata = 0
    if nodata is not None:
        mask = a == np.float32(nodata)
        n_nodata = int(mask.sum())
        a[mask] = 0.0
    if not np.all(np.isfinite(a)) or (a < 0).any():
        raise ValueError(f"{path}: non-finite or negative counts after nodata masking")
    nrow, ncol = a.shape
    lat_edges = (y0 - sy * np.arange(nrow + 1))[::-1]
    lon_edges = x0 + sx * np.arange(ncol + 1)
    pg = PopulationGrid(counts=a[::-1], lat_edges=lat_edges, lon_edges=lon_edges,
                        year=year, source=source)
    return pg, {"nodata_value": nodata, "nodata_cells": n_nodata,
                "total_persons": float(a.sum(dtype=np.float64))}


# ------------------------------------------------------------------- fetch + manifest

WORLDPOP_BASE = "https://data.worldpop.org/GIS/Population/Global_2000_2020_1km"
DATASETS = {
    "usa_ppp_2019_1km_Aggregated_UNadj.tif": {
        "url": f"{WORLDPOP_BASE}_UNadj/2019/USA/usa_ppp_2019_1km_Aggregated_UNadj.tif",
        "role": "primary",
        "note": "Country totals adjusted to UN World Population Prospects (sums to ~329.1 M for the US).",
    },
    "usa_ppp_2019_1km_Aggregated.tif": {
        "url": f"{WORLDPOP_BASE}/2019/USA/usa_ppp_2019_1km_Aggregated.tif",
        "role": "sensitivity-alternative",
        "note": "Not UN-adjusted (sums to ~339.4 M for the US, ~3% above Census/UN).",
    },
}
COMMON_METADATA = {
    "dataset": "WorldPop Unconstrained individual countries 2000-2020 (1 km), United States",
    "population_year": 2019,
    "units": "persons per grid cell (30 arc-second, ~1 km)",
    "crs": "EPSG:4326 (WGS84)",
    "licence": "CC-BY-4.0",
    "licence_url": "https://hub.worldpop.org/data/licence.txt",
    "doi": "10.5258/SOTON/WP00670",
    "citation": ("WorldPop (www.worldpop.org - School of Geography and Environmental Science, "
                 "University of Southampton; Department of Geography and Geosciences, University of "
                 "Louisville; Departement de Geographie, Universite de Namur) and Center for "
                 "International Earth Science Information Network (CIESIN), Columbia University "
                 "(2018). Global High Resolution Population Denominators Project - Funded by The "
                 "Bill and Melinda Gates Foundation (OPP1134076). "
                 "https://dx.doi.org/10.5258/SOTON/WP00670"),
    "coverage": "United States only; no population in Canada/Mexico.",
    "gpw_v4_not_used_because": "SEDAC downloads require a NASA Earthdata login (not reproducible unauthenticated).",
}


def write_population_manifest(files_with_urls: dict[str, str], extra: dict[str, dict],
                              out_json) -> None:
    """Add files to the manifest (via bts_fetch.update_manifest, so existing
    entries are never rewritten and a changed file is a loud error), then
    attach licence/year/coverage metadata under 'datasets' and 'common'.
    bts_fetch.verify_manifest still works on the result (extra keys ignored)."""
    import bts_fetch

    out_json = pathlib.Path(out_json)
    bts_fetch.update_manifest(files_with_urls, out_json)
    m = json.loads(out_json.read_text(encoding="utf-8"))
    m["common"] = dict(COMMON_METADATA)
    m["datasets"] = {k: dict(v) for k, v in extra.items()}
    out_json.write_text(json.dumps(m, indent=2, sort_keys=True), encoding="utf-8")


def fetch_population(dest_dir, manifest_path, opener=None) -> list[pathlib.Path]:
    """Download the WorldPop files (skip any already present) and write the manifest."""
    import urllib.request

    dest = pathlib.Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    opener = opener or urllib.request.urlopen
    paths: dict[str, str] = {}
    extra: dict[str, dict] = {}
    for name, d in DATASETS.items():
        p = dest / name
        if not p.exists():
            tmp = p.with_suffix(p.suffix + ".part")
            with opener(d["url"]) as r, open(tmp, "wb") as f:
                while chunk := r.read(1 << 20):
                    f.write(chunk)
            tmp.rename(p)
        paths[str(p)] = d["url"]
        extra[name] = {"role": d["role"], "note": d["note"]}
    write_population_manifest(paths, extra, manifest_path)
    return [pathlib.Path(p) for p in paths]


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Fetch the open WorldPop US population rasters.")
    ap.add_argument("--dest", default="data/bts-cache/population")
    ap.add_argument("--manifest", default="data/population-manifest.json")
    args = ap.parse_args(argv)
    for p in fetch_population(args.dest, args.manifest):
        print(p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
