"""
NW-43 tests: population dataset reader, fetch and manifest.

Contract: (1) the GeoTIFF reader reproduces a hand-built raster's geometry
(north-up flip, edges), masks nodata and reports it, and rejects non-WGS84 /
georeference-less files; (2) the fetch writes a manifest with licence, year
and sha256 and never rewrites an existing entry; (3) when the real cached
WorldPop file exists, its total matches the independently known US population
magnitude and the committed manifest verifies against it, and regridding it to
the 2 x 2.5 degree GEOS-Chem grid conserves the total.
"""
from __future__ import annotations

import hashlib
import io
import json
import pathlib
import sys

import numpy as np
import pytest
from PIL import Image, TiffImagePlugin

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "project" / "src"))

import bts_fetch  # noqa: E402
import population as pop  # noqa: E402

MANIFEST = ROOT / "data" / "population-manifest.json"
CACHE = ROOT / "data" / "bts-cache" / "population"


def write_tif(path, arr, x0, y0, dx, dy, nodata=None, epsg=4326):
    ifd = TiffImagePlugin.ImageFileDirectory_v2()
    ifd[33550] = (dx, dy, 0.0); ifd.tagtype[33550] = 12
    ifd[33922] = (0.0, 0.0, 0.0, x0, y0, 0.0); ifd.tagtype[33922] = 12
    ifd[34735] = (1, 1, 0, 3, 1024, 0, 1, 2, 1025, 0, 1, 1, 2048, 0, 1, epsg)
    ifd.tagtype[34735] = 3
    if nodata is not None:
        ifd[42113] = str(nodata); ifd.tagtype[42113] = 2
    Image.fromarray(np.asarray(arr, dtype="f4"), mode="F").save(path, tiffinfo=ifd)


def test_reader_geometry_flip_and_nodata(tmp_path):
    a = np.array([[1.0, 2.0, 3.0], [4.0, -99999.0, 6.0]])   # top row first (north)
    p = tmp_path / "t.tif"
    write_tif(p, a, x0=10.0, y0=21.0, dx=0.5, dy=0.5, nodata=-99999)
    g, info = pop.read_geotiff_counts(p, 2019, "synthetic")
    np.testing.assert_allclose(g.lat_edges, [20.0, 20.5, 21.0])
    np.testing.assert_allclose(g.lon_edges, [10.0, 10.5, 11.0, 11.5])
    np.testing.assert_allclose(g.counts, [[4, 0, 6], [1, 2, 3]])     # flipped, nodata -> 0
    assert info["nodata_cells"] == 1
    assert info["total_persons"] == pytest.approx(16.0)
    assert (g.year, g.source) == (2019, "synthetic")


def test_reader_rejects_projected_crs(tmp_path):
    p = tmp_path / "t.tif"
    write_tif(p, np.ones((2, 2)), 0, 1, 0.5, 0.5, epsg=3857)
    with pytest.raises(ValueError, match="4326"):
        pop.read_geotiff_counts(p, 2019, "x")


def test_reader_rejects_ungeoreferenced(tmp_path):
    p = tmp_path / "t.tif"
    Image.fromarray(np.ones((2, 2), dtype="f4"), mode="F").save(p)
    with pytest.raises(ValueError, match="georeferenced"):
        pop.read_geotiff_counts(p, 2019, "x")


class FakeResp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): self.close()


def test_fetch_writes_manifest_with_licence_year_hash(tmp_path):
    payloads = {}

    def opener(url):
        payloads[url] = ("bytes for " + url).encode()
        return FakeResp(payloads[url])

    manifest = tmp_path / "m.json"
    paths = pop.fetch_population(tmp_path / "cache", manifest, opener=opener)
    m = json.loads(manifest.read_text())
    assert m["common"]["licence"] == "CC-BY-4.0"
    assert m["common"]["population_year"] == 2019
    for p in paths:
        e = m["files"][p.name]
        raw = p.read_bytes()
        assert e["sha256"] == hashlib.sha256(raw).hexdigest()      # independent re-hash
        assert e["byte_size"] == len(raw)
        assert e["source_url"] in payloads
    bts_fetch.verify_manifest(manifest)                             # same verifier as BTS files
    # primary dataset is identified
    assert [k for k, v in m["datasets"].items() if v["role"] == "primary"] == [
        "usa_ppp_2019_1km_Aggregated_UNadj.tif"]


def test_fetch_second_run_does_not_redownload_or_rewrite(tmp_path):
    calls = []

    def opener(url):
        calls.append(url)
        return FakeResp(b"abc" + url.encode())

    pop.fetch_population(tmp_path / "c", tmp_path / "m.json", opener=opener)
    first = (tmp_path / "m.json").read_text()
    n = len(calls)
    pop.fetch_population(tmp_path / "c", tmp_path / "m.json", opener=opener)
    assert len(calls) == n
    assert (tmp_path / "m.json").read_text() == first


def test_fetch_changed_file_is_loud(tmp_path):
    def opener(url):
        return FakeResp(b"abc")
    paths = pop.fetch_population(tmp_path / "c", tmp_path / "m.json", opener=opener)
    paths[0].write_bytes(b"tampered")
    with pytest.raises(bts_fetch.ManifestMismatchError):
        pop.fetch_population(tmp_path / "c", tmp_path / "m.json", opener=opener)


# ---------------------------------------------------------------- real data
real = pytest.mark.skipif(not (CACHE / "usa_ppp_2019_1km_Aggregated_UNadj.tif").exists(),
                          reason="population cache not present (run python -m population)")


def test_committed_manifest_records_dataset_year_licence():
    m = json.loads(MANIFEST.read_text())
    assert m["common"]["population_year"] == 2019
    assert m["common"]["licence"] == "CC-BY-4.0"
    assert m["common"]["doi"] == "10.5258/SOTON/WP00670"
    for name, e in m["files"].items():
        assert len(e["sha256"]) == 64 and e["byte_size"] > 0 and e["source_url"].startswith("https://")


@real
def test_real_cache_matches_committed_manifest():
    bts_fetch.verify_manifest(MANIFEST)


@real
def test_real_us_total_is_us_population_scale_and_regrids_conservatively():
    g, info = pop.read_geotiff_counts(CACHE / "usa_ppp_2019_1km_Aggregated_UNadj.tif", 2019, "WorldPop")
    # US 2019 resident population was ~328-330 million (Census/UN): independent magnitude check
    assert 3.2e8 < info["total_persons"] < 3.4e8
    assert g.lat_edges[0] < 20 and g.lat_edges[-1] > 70        # includes Hawaii and Alaska
    # 2 x 2.5 degree GEOS-Chem-like grid covering the raster extent
    dl = np.arange(np.floor(g.lat_edges[0] / 2) * 2, g.lat_edges[-1] + 2, 2.0)
    do = np.arange(-180.0, 180.0 + 2.5, 2.5)
    out = pop.regrid_counts(g.counts, g.lat_edges, g.lon_edges, dl, do)
    assert out.sum() == pytest.approx(info["total_persons"], rel=1e-6)
