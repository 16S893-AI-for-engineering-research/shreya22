"""
NW-58 tests: interim exposure PROXY (ADR 0013): sum over airports of
near-ground emissions x WorldPop population within R km of the airport.

Scientific contract (written before the implementation)
-------------------------------------------------------
* population_within(raster, airport, R) = sum of the persons in cells whose
  CENTRE lies within great-circle distance R (sphere radius 6371 km) of the
  airport.  Hand-computed on a toy raster of 0.1 deg cells near the equator
  (1 deg = 111.195 km, so one cell step = 11.12 km, a diagonal step = 15.73 km,
  (2,1) = 24.86 km, (2,2) = 31.46 km).  Expected sums come from explicit cell
  lists written in this file, not from the function under test.
* The per-airport population is computed once per (WorldPop file hash, R) and
  cached; a cache is never used with a different file; the raster is not read
  when everything is cached.
* proxy[structure, species, R] = sum_airports E[airport] x pop(airport, R);
  E = LTO mass (+ ground columns when present) of segments.csv, split between
  the segment's origin and destination by origin_share (flagged assumption:
  segments.csv does not separate climb-out from approach).  Cruise (CCD) gets
  zero weight.
* Conservation: sum over airports of near-ground mass = sum over segments.
* Every label of every output says 'proxy'; MODEL.txt carries the ADR 0013
  limitations; the sensitivity harness gets the proxy as Metrics plus R axes.
Each test states the mistake it should catch.
"""
from __future__ import annotations

import csv
import json
import math
import pathlib
import sys

import numpy as np
import pytest
from PIL import Image, TiffImagePlugin

_SRC = pathlib.Path(__file__).resolve().parent.parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import exposure_proxy as xp  # noqa: E402
import population as pop  # noqa: E402
import sensitivity as S  # noqa: E402


# ── toy raster: 5x5 cells of 0.1 deg, values 1..25, centred on the airport ──
def write_tif(path, arr, x0, y0, dx, dy):
    ifd = TiffImagePlugin.ImageFileDirectory_v2()
    ifd[33550] = (dx, dy, 0.0); ifd.tagtype[33550] = 12
    ifd[33922] = (0.0, 0.0, 0.0, x0, y0, 0.0); ifd.tagtype[33922] = 12
    ifd[34735] = (1, 1, 0, 3, 1024, 0, 1, 2, 1025, 0, 1, 1, 2048, 0, 1, 4326)
    ifd.tagtype[34735] = 3
    Image.fromarray(np.asarray(arr, dtype="f4"), mode="F").save(path, tiffinfo=ifd)


#: file row 0 is the NORTH row.  Airport at the centre of the middle cell:
#: lat 0.25 (rows span 0.5..0.0), lon 10.25.
TOY = np.arange(1, 26, dtype=float).reshape(5, 5)
AP_LAT, AP_LON = 0.25, 10.25


def _toy_tif(tmp_path, name="toy.tif", arr=TOY):
    p = tmp_path / name
    write_tif(p, arr, x0=10.0, y0=0.5, dx=0.1, dy=0.1)
    return p


def _toy_grid(tmp_path, arr=TOY):
    g, _ = pop.read_geotiff_counts(_toy_tif(tmp_path, arr=arr), 2019, "toy")
    return g


def _cells(arr, offsets):
    """Sum arr at (d_row, d_col) offsets from the centre cell (row 2, col 2)."""
    return float(sum(arr[2 + r, 2 + c] for r, c in offsets))


CROSS = [(0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)]
DIAG = [(1, 1), (1, -1), (-1, 1), (-1, -1)]
KNIGHT = [(2, 1), (2, -1), (-2, 1), (-2, -1), (1, 2), (1, -2), (-1, 2), (-1, -2)]
TWO = [(2, 0), (-2, 0), (0, 2), (0, -2)]
CORNER = [(2, 2), (2, -2), (-2, 2), (-2, -2)]


# ═══ 1. population within R: hand-computed toy raster ═══════════════════════
@pytest.mark.parametrize("R,offsets", [
    (5.0, [(0, 0)]),                       # only the airport's own cell (centre at 0 km)
    (11.0, [(0, 0)]),                      # just below one step (11.12 km): catches <= vs a too-big radius
    (11.5, CROSS),                         # just above one step
    (15.0, CROSS),                         # below the diagonal (15.73 km)
    (16.0, CROSS + DIAG),
    (25.0, CROSS + DIAG + TWO + KNIGHT),   # (2,1) = 24.86 km in; (2,2) = 31.46 km out
    (35.0, CROSS + DIAG + TWO + KNIGHT + CORNER),
])
def test_population_within_hand_computed(tmp_path, R, offsets):
    """Catches: wrong radius units, row/column flip (the toy values are all
    distinct so a flipped raster changes the sum), off-by-one at the boundary."""
    g = _toy_grid(tmp_path)
    assert xp.population_within(g, AP_LAT, AP_LON, R) == pytest.approx(_cells(TOY, offsets), rel=1e-12)


def test_population_within_asymmetric_raster_is_not_mirrored(tmp_path):
    """Airport NOT at the centre: at the NE corner cell (north row, east col)
    with R = 11.5 km, the cells are (0,0),(south),(west) = file (0,4),(1,4),(0,3).
    Catches north/south or east/west mirroring of the raster."""
    g = _toy_grid(tmp_path)
    lat, lon = 0.45, 10.45     # centre of file cell row 0, col 4
    expected = TOY[0, 4] + TOY[1, 4] + TOY[0, 3]
    assert xp.population_within(g, lat, lon, 11.5) == pytest.approx(expected, rel=1e-12)


def test_population_within_monotone_in_radius_and_bounded_by_total(tmp_path):
    """Property: more radius never loses people; never exceeds the raster total;
    a huge radius gets the total (catches window clipping dropping cells)."""
    g = _toy_grid(tmp_path)
    vals = [xp.population_within(g, AP_LAT, AP_LON, r) for r in (1, 5, 12, 16, 25, 30, 40, 80, 5000)]
    assert all(a <= b for a, b in zip(vals, vals[1:]))
    assert vals[-1] == pytest.approx(TOY.sum(), rel=1e-12)
    assert all(v <= TOY.sum() + 1e-9 for v in vals)


def test_population_within_is_linear_in_counts(tmp_path):
    """Property: persons x 3.5 => population x 3.5 (catches nonlinear use of counts)."""
    g1 = _toy_grid(tmp_path)
    g2 = _toy_grid(tmp_path, arr=TOY * 3.5)
    for r in (11.5, 25.0):
        assert xp.population_within(g2, AP_LAT, AP_LON, r) == pytest.approx(
            3.5 * xp.population_within(g1, AP_LAT, AP_LON, r), rel=1e-12)


def test_population_outside_raster_is_zero_not_an_error(tmp_path):
    """US-only file (ADR 0013): a Canadian/Mexican/ocean airport has 0 population."""
    g = _toy_grid(tmp_path)
    assert xp.population_within(g, 45.0, -75.0, 50.0) == 0.0


@pytest.mark.parametrize("bad", [0.0, -1.0, float("nan"), float("inf")])
def test_population_within_rejects_bad_radius(tmp_path, bad):
    g = _toy_grid(tmp_path)
    with pytest.raises(ValueError):
        xp.population_within(g, AP_LAT, AP_LON, bad)


def test_population_within_high_latitude_longitude_window(tmp_path):
    """At 60 N a degree of longitude is ~55.6 km, so +-0.2 deg lon cells are
    ~22 km apart.  Raster 1x5 cells of 0.2 deg lon x 0.1 deg lat at 60 N:
    distance between adjacent centres = 0.2 deg x 111.195 x cos(60.05) = 11.11 km
    (hand: 0.2*111.195*0.4996 = 11.11).  R = 12 km => centre + 2 neighbours (all
    others are >= 22.2 km).  Catches a longitude window that ignores cos(lat)."""
    arr = np.array([[1.0, 2.0, 4.0, 8.0, 16.0]])
    p = tmp_path / "hi.tif"
    write_tif(p, arr, x0=10.0, y0=60.1, dx=0.2, dy=0.1)
    g, _ = pop.read_geotiff_counts(p, 2019, "toy")
    assert xp.population_within(g, 60.05, 10.5, 12.0) == pytest.approx(2.0 + 4.0 + 8.0)


# ═══ 2. per-airport cache keyed by the WorldPop hash ═════════════════════════
COORDS = {"AAA": (AP_LAT, AP_LON), "BBB": (0.45, 10.45), "FAR": (45.0, -75.0)}


def _ap(tmp_path, **kw):
    return xp.AirportPopulation(_toy_tif(tmp_path), cache_path=tmp_path / "cache.json",
                                coords=COORDS, **kw)


def test_airport_population_values_and_cache_file(tmp_path):
    ap = _ap(tmp_path)
    got = ap.get(["AAA", "BBB", "FAR"], 11.5)
    assert got["AAA"] == pytest.approx(_cells(TOY, CROSS))
    assert got["BBB"] == pytest.approx(TOY[0, 4] + TOY[1, 4] + TOY[0, 3])
    assert got["FAR"] == 0.0
    c = json.loads((tmp_path / "cache.json").read_text())
    assert c["population_sha256"] == pop_sha(_toy_tif(tmp_path))
    assert "11.5" in c["radii_km"] and set(c["radii_km"]["11.5"]) == {"AAA", "BBB", "FAR"}


def pop_sha(p):
    import hashlib
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()


def test_cache_means_raster_not_read_again(tmp_path, monkeypatch):
    """Computed ONCE: a second object on the same file+cache must not read the raster.
    Catches recomputation (an hour per sensitivity level on the 1 GB file)."""
    _ap(tmp_path).get(["AAA", "BBB"], 25.0)
    def boom(*a, **k):
        raise AssertionError("raster read although cached")
    monkeypatch.setattr(pop, "read_geotiff_counts", boom)
    got = _ap(tmp_path).get(["AAA", "BBB"], 25.0)
    assert got["AAA"] == pytest.approx(_cells(TOY, CROSS + DIAG + TWO + KNIGHT))


def test_cache_extended_with_new_airport_and_radius(tmp_path):
    ap = _ap(tmp_path)
    ap.get(["AAA"], 25.0)
    ap2 = _ap(tmp_path)
    got = ap2.get(["AAA", "BBB"], 11.5)          # new radius, new airport
    assert got["AAA"] == pytest.approx(_cells(TOY, CROSS))
    c = json.loads((tmp_path / "cache.json").read_text())
    assert set(c["radii_km"]) == {"25", "11.5"} and set(c["radii_km"]["25"]) == {"AAA"}


def test_cache_with_other_population_file_is_not_used(tmp_path):
    """Catches serving numbers computed from a different WorldPop file (the
    non-UN-adjusted alternative has +3% people) under the old hash."""
    _ap(tmp_path).get(["AAA"], 25.0)
    other = _toy_tif(tmp_path, "toy2.tif", arr=TOY * 2.0)
    got = xp.AirportPopulation(other, cache_path=tmp_path / "cache.json",
                               coords=COORDS).get(["AAA"], 25.0)
    assert got["AAA"] == pytest.approx(2.0 * _cells(TOY, CROSS + DIAG + TWO + KNIGHT))
    assert json.loads((tmp_path / "cache.json").read_text())["population_sha256"] == pop_sha(other)


def test_cache_entry_with_changed_coordinates_is_recomputed(tmp_path):
    """Catches a stale airport entry when airports.csv coordinates change."""
    _ap(tmp_path).get(["AAA"], 11.5)
    moved = dict(COORDS, AAA=(0.45, 10.45))
    got = xp.AirportPopulation(_toy_tif(tmp_path), cache_path=tmp_path / "cache.json",
                               coords=moved).get(["AAA"], 11.5)
    assert got["AAA"] == pytest.approx(TOY[0, 4] + TOY[1, 4] + TOY[0, 3])


def test_unknown_airport_is_an_error_not_zero(tmp_path):
    """No silent skips: an airport with no coordinates cannot be weighted."""
    with pytest.raises(KeyError, match="ZZZ"):
        _ap(tmp_path).get(["ZZZ"], 25.0)


# ═══ 3. near-ground emissions from segments.csv, and the proxy ═══════════════
HDR = ("structure,origin,dest,passengers,flights,fuel_kg,nox_kg,unmapped_share,"
       "fuel_lto_kg,fuel_ccd_kg,NOx_lto_kg,NOx_ccd_kg,nvPM_lto_kg,nvPM_ccd_kg,mix_source")


def _seg_row(st, o, d, nox_lto, nox_ccd, nvpm_lto=0.0, nvpm_ccd=0.0, fuel_lto=1.0, fuel_ccd=9.0):
    return (f"{st},{o},{d},100.0,2.0,{fuel_lto + fuel_ccd},{nox_lto + nox_ccd},0.0,"
            f"{fuel_lto},{fuel_ccd},{nox_lto},{nox_ccd},{nvpm_lto},{nvpm_ccd},t100")


def _write_segments(tmp_path, rows, header=HDR, name="segments.csv"):
    p = tmp_path / name
    p.write_text(header + "\n" + "\n".join(rows) + "\n")
    return p


def test_read_near_ground_hand_values_and_cruise_gets_zero_weight(tmp_path):
    """Hand: p2p A->B NOx LTO 10 (CCD 1000), A->C LTO 4; origin_share 0.5:
    A = 5 + 2 = 7, B = 5, C = 2.  Cruise (1000) must not appear anywhere."""
    p = _write_segments(tmp_path, [_seg_row("p2p", "A", "B", 10.0, 1000.0),
                                   _seg_row("p2p", "A", "C", 4.0, 77.0)])
    e = xp.read_near_ground(p, origin_share=0.5)
    assert e.emissions["p2p"]["A"]["NOx"] == pytest.approx(7.0)
    assert e.emissions["p2p"]["B"]["NOx"] == pytest.approx(5.0)
    assert e.emissions["p2p"]["C"]["NOx"] == pytest.approx(2.0)
    assert sum(v for d in e.emissions["p2p"].values() for sp, v in d.items() if sp == "NOx") == pytest.approx(14.0)
    assert e.phases == ("lto",)


@pytest.mark.parametrize("share", [0.0, 0.3, 0.5, 1.0])
def test_read_near_ground_conserves_total(tmp_path, share):
    """Property: whatever the origin/destination split, total near-ground mass
    per structure and species equals the sum of the LTO column."""
    rows = [_seg_row("p2p", "A", "B", 10.0, 0.0, 1.0), _seg_row("p2p", "B", "C", 3.0, 0.0, 2.5),
            _seg_row("hub_spoke", "A", "H", 7.0, 0.0), _seg_row("hub_spoke", "H", "B", 5.0, 0.0)]
    e = xp.read_near_ground(_write_segments(tmp_path, rows), origin_share=share)
    for st, nox, nvpm in (("p2p", 13.0, 3.5), ("hub_spoke", 12.0, 0.0)):
        assert sum(d["NOx"] for d in e.emissions[st].values()) == pytest.approx(nox)
        assert sum(d["nvPM"] for d in e.emissions[st].values()) == pytest.approx(nvpm)


def test_read_near_ground_origin_share_extremes(tmp_path):
    p = _write_segments(tmp_path, [_seg_row("p2p", "A", "B", 10.0, 0.0)])
    e1 = xp.read_near_ground(p, origin_share=1.0)
    assert e1.emissions["p2p"]["A"]["NOx"] == pytest.approx(10.0)
    assert e1.emissions["p2p"].get("B", {}).get("NOx", 0.0) == 0.0
    e0 = xp.read_near_ground(p, origin_share=0.0)
    assert e0.emissions["p2p"]["B"]["NOx"] == pytest.approx(10.0)


@pytest.mark.parametrize("bad", [-0.1, 1.1, float("nan")])
def test_read_near_ground_rejects_bad_origin_share(tmp_path, bad):
    p = _write_segments(tmp_path, [_seg_row("p2p", "A", "B", 10.0, 0.0)])
    with pytest.raises(ValueError):
        xp.read_near_ground(p, origin_share=bad)


def test_read_near_ground_ground_phase_columns_accepted(tmp_path):
    """NW-55 (taxi/idle/APU) may add <species>_gnd_dep_kg (at the origin) and
    <species>_gnd_arr_kg (at the destination).  Hand: LTO 10 split 0.5/0.5 plus
    dep 4 at A and arr 2 at B => A = 5+4 = 9, B = 5+2 = 7.  Catches ignoring the
    ground phase or placing it at the wrong end."""
    hdr = ("structure,origin,dest,passengers,flights,fuel_kg,nox_kg,unmapped_share,"
           "fuel_lto_kg,fuel_ccd_kg,NOx_lto_kg,NOx_ccd_kg,NOx_gnd_dep_kg,NOx_gnd_arr_kg")
    row = "p2p,A,B,100.0,2.0,10.0,10.0,0.0,1.0,9.0,10.0,0.0,4.0,2.0"
    e = xp.read_near_ground(_write_segments(tmp_path, [row], header=hdr), origin_share=0.5)
    assert e.emissions["p2p"]["A"]["NOx"] == pytest.approx(9.0)
    assert e.emissions["p2p"]["B"]["NOx"] == pytest.approx(7.0)
    assert set(e.phases) == {"lto", "gnd_dep", "gnd_arr"}


def test_read_near_ground_species_selection_and_missing_species(tmp_path):
    p = _write_segments(tmp_path, [_seg_row("p2p", "A", "B", 10.0, 0.0)])
    e = xp.read_near_ground(p, species=("NOx",))
    assert set(e.species) == {"NOx"}
    with pytest.raises(ValueError, match="SO4"):
        xp.read_near_ground(p, species=("NOx", "SO4"))


def test_read_near_ground_requires_species_columns(tmp_path):
    """A pre-NW-51 run (legacy fuel/NOx only) has no LTO split: refuse loudly
    rather than weight total (cruise-dominated) NOx by population."""
    hdr = "structure,origin,dest,passengers,flights,fuel_kg,nox_kg,unmapped_share"
    p = _write_segments(tmp_path, ["p2p,A,B,100.0,2.0,10.0,1.0,0.0"], header=hdr)
    with pytest.raises(ValueError, match="species"):
        xp.read_near_ground(p)


def test_read_near_ground_rejects_negative_or_nonfinite(tmp_path):
    for bad in ("-1.0", "nan"):
        p = _write_segments(tmp_path, [_seg_row("p2p", "A", "B", float(bad), 0.0)], name=f"s{bad}.csv")
        with pytest.raises(ValueError):
            xp.read_near_ground(p)


def test_compute_proxy_hand_values(tmp_path):
    """Hand: populations A=100, B=1000, H=1e4.  p2p A->B NOx LTO 10, share 0.5:
    proxy = 5*100 + 5*1000 = 5500 kg-persons; share 1.0 => 10*100 = 1000.
    hub_spoke A->H, 10 kg: 5*100 + 5*1e4 = 50500."""
    p = _write_segments(tmp_path, [_seg_row("p2p", "A", "B", 10.0, 9999.0),
                                   _seg_row("hub_spoke", "A", "H", 10.0, 9999.0)])
    pops = {25.0: {"A": 100.0, "B": 1000.0, "H": 1e4}}
    r = xp.compute_proxy(xp.read_near_ground(p, origin_share=0.5), pops)
    assert r["p2p"]["NOx"][25.0]["proxy_kg_person"] == pytest.approx(5500.0)
    assert r["hub_spoke"]["NOx"][25.0]["proxy_kg_person"] == pytest.approx(50500.0)
    assert r["p2p"]["NOx"][25.0]["proxy_near_ground_kg"] == pytest.approx(10.0)
    assert r["p2p"]["NOx"][25.0]["proxy_mean_population_persons"] == pytest.approx(550.0)
    r1 = xp.compute_proxy(xp.read_near_ground(p, origin_share=1.0), pops)
    assert r1["p2p"]["NOx"][25.0]["proxy_kg_person"] == pytest.approx(1000.0)


def test_compute_proxy_properties(tmp_path):
    """Properties: (a) doubling every emission doubles the proxy; (b) permuting
    segment rows changes nothing; (c) uniform population P everywhere gives
    proxy = P x total near-ground mass (limiting case: the proxy collapses to
    the raw emission, so HS/P2P proxy ratio = raw ratio)."""
    rows = [_seg_row("p2p", "A", "B", 10.0, 5.0), _seg_row("p2p", "B", "C", 3.0, 5.0),
            _seg_row("hub_spoke", "A", "H", 6.0, 5.0), _seg_row("hub_spoke", "H", "C", 9.0, 5.0)]
    pops = {25.0: {"A": 7.0, "B": 11.0, "C": 13.0, "H": 17.0}}
    base = xp.compute_proxy(xp.read_near_ground(_write_segments(tmp_path, rows)), pops)
    rows2 = [_seg_row(r.split(",")[0], r.split(",")[1], r.split(",")[2],
                      2 * float(r.split(",")[10]), 2 * float(r.split(",")[11]),
                      fuel_lto=2.0, fuel_ccd=18.0) for r in rows][::-1]
    dbl = xp.compute_proxy(xp.read_near_ground(_write_segments(tmp_path, rows2, name="s2.csv")), pops)
    for st in ("p2p", "hub_spoke"):
        assert dbl[st]["NOx"][25.0]["proxy_kg_person"] == pytest.approx(
            2 * base[st]["NOx"][25.0]["proxy_kg_person"], rel=1e-12)
    uni = {25.0: {a: 5.0 for a in "ABCH"}}
    ru = xp.compute_proxy(xp.read_near_ground(_write_segments(tmp_path, rows, name="s3.csv")), uni)
    assert ru["p2p"]["NOx"][25.0]["proxy_kg_person"] == pytest.approx(5.0 * 13.0)
    assert ru["hub_spoke"]["NOx"][25.0]["proxy_kg_person"] == pytest.approx(5.0 * 15.0)


def test_compute_proxy_missing_population_for_an_airport_is_an_error(tmp_path):
    p = _write_segments(tmp_path, [_seg_row("p2p", "A", "B", 10.0, 0.0)])
    with pytest.raises(KeyError, match="B"):
        xp.compute_proxy(xp.read_near_ground(p), {25.0: {"A": 1.0}})


# ═══ 4. outputs: labels say proxy; MODEL.txt carries the ADR 0013 limits ═════
def _make_run(tmp_path):
    """A 'run' dir: segments.csv with A, B in the toy raster and H outside it."""
    run = tmp_path / "run"
    run.mkdir()
    _write_segments(run, [_seg_row("p2p", "AAA", "BBB", 10.0, 9999.0, 2.0),
                          _seg_row("hub_spoke", "AAA", "FAR", 10.0, 9999.0, 2.0),
                          _seg_row("hub_spoke", "FAR", "BBB", 10.0, 9999.0, 2.0)])
    return run


def _run_cli(tmp_path, *extra):
    run = _make_run(tmp_path) if not (tmp_path / "run").exists() else tmp_path / "run"
    out = tmp_path / "out"
    rc = xp.main(["--run", str(run), "--out", str(out),
                  "--population", str(_toy_tif(tmp_path)), "--cache", str(tmp_path / "c.json"),
                  "--radii", "11.5,25", "--default-radius", "25", *extra], coords=COORDS)
    return rc, out


def test_cli_writes_outputs_with_proxy_labels(tmp_path):
    rc, out = _run_cli(tmp_path)
    assert rc == 0
    names = sorted(p.name for p in out.iterdir())
    assert names == ["MODEL.txt", "exposure_proxy.json", "exposure_proxy_by_airport.csv",
                     "exposure_proxy_by_structure.csv", "exposure_proxy_hs_over_p2p.csv"]
    for n in names:
        assert "proxy" in n or n == "MODEL.txt"
    assert (out / "MODEL.txt").read_text().startswith("EXPOSURE PROXY")
    for n in names:
        if n.endswith(".csv"):
            header = (out / n).read_text().splitlines()[0]
            for col in header.split(","):
                # every quantity column says proxy; only identifiers do not
                if col not in ("structure", "species", "radius_km", "airport", "lat", "lon"):
                    assert "proxy" in col, (n, col)
    js = json.loads((out / "exposure_proxy.json").read_text())
    assert "proxy" in js["label"].lower() and "not exposure" in js["label"].lower()


def test_cli_by_structure_numbers_hand_computed(tmp_path):
    """Hand: P(AAA, 25) = sum(CROSS+DIAG+TWO+KNIGHT), P(BBB, 25) from the NE cell, FAR = 0.
    p2p NOx: 5*P(A) + 5*P(B).  hub: A->FAR: 5*P(A) + 0; FAR->B: 0 + 5*P(B): same sum
    => equal proxies (the hub at a zero-population airport changes nothing here)."""
    rc, out = _run_cli(tmp_path)
    pa = _cells(TOY, CROSS + DIAG + TWO + KNIGHT)
    rows = list(csv.DictReader(open(out / "exposure_proxy_by_structure.csv")))
    got = {(r["structure"], r["species"], float(r["radius_km"])): float(r["proxy_kg_person"]) for r in rows}
    # P(BBB, 25): independent hand list of cells within 24.9 km of file cell (0,4):
    # (0,4)=0 km; (1,4),(0,3)=11.12; (1,3)=15.73; (2,4),(0,2)=22.24; (2,3),(1,2)=24.86
    pb = float(TOY[0, 4] + TOY[1, 4] + TOY[0, 3] + TOY[1, 3] + TOY[2, 4] + TOY[0, 2] + TOY[2, 3] + TOY[1, 2])
    assert got[("p2p", "NOx", 25.0)] == pytest.approx(5.0 * pa + 5.0 * pb, rel=1e-12)
    assert got[("hub_spoke", "NOx", 25.0)] == pytest.approx(5.0 * pa + 5.0 * pb, rel=1e-12)
    ratio_rows = list(csv.DictReader(open(out / "exposure_proxy_hs_over_p2p.csv")))
    r = [x for x in ratio_rows if x["species"] == "NOx" and float(x["radius_km"]) == 25.0][0]
    assert float(r["proxy_hs_over_p2p"]) == pytest.approx(1.0)
    # raw (unweighted) near-ground ratio: hub 20 vs p2p 10 -> 2.0 : the proxy and raw ratios differ
    assert float(r["proxy_raw_near_ground_hs_over_p2p"]) == pytest.approx(2.0)


def test_cli_by_airport_rows_sum_to_structure_totals(tmp_path):
    """Additivity property: per-airport proxy rows sum to the per-structure proxy."""
    rc, out = _run_cli(tmp_path)
    st = {(r["structure"], r["species"], r["radius_km"]): float(r["proxy_kg_person"])
          for r in csv.DictReader(open(out / "exposure_proxy_by_structure.csv"))}
    acc = {}
    for r in csv.DictReader(open(out / "exposure_proxy_by_airport.csv")):
        k = (r["structure"], r["species"], r["radius_km"])
        acc[k] = acc.get(k, 0.0) + float(r["proxy_kg_person"])
    assert set(acc) == set(st)
    for k in st:
        assert acc[k] == pytest.approx(st[k], rel=1e-12)


def test_model_txt_has_adr0013_limitations(tmp_path):
    rc, out = _run_cli(tmp_path)
    t = (out / "MODEL.txt").read_text()
    for must in ("PROXY", "atmospheric transport", "cruise", "wind direction", "nonlinear ozone",
                 "not exposure", "WorldPop", "Canadian and Mexican population counts as zero",
                 "origin_share"):
        assert must.lower() in t.lower(), must


def test_limitations_text_constant_names_every_adr_limitation():
    L = xp.LIMITATIONS_TEXT.lower()
    for must in ("atmospheric transport", "chemistry", "cruise", "barrett", "wind direction",
                 "nonlinear ozone", "must not be presented as exposure", "r = 25 km"):
        assert must in L, must


def test_cli_is_deterministic_byte_identical(tmp_path):
    rc, out = _run_cli(tmp_path)
    first = {p.name: p.read_bytes() for p in out.iterdir()}
    import shutil
    shutil.rmtree(out)
    rc, out = _run_cli(tmp_path)
    assert {p.name: p.read_bytes() for p in out.iterdir()} == first


def test_cli_bad_run_dir_exit_2(tmp_path):
    rc = xp.main(["--run", str(tmp_path / "nope"), "--out", str(tmp_path / "o"),
                  "--population", str(_toy_tif(tmp_path))], coords=COORDS)
    assert rc == 2


# ═══ 5. sensitivity harness integration ══════════════════════════════════════
def _fake_run_output(tmp_path):
    run = _make_run(tmp_path)
    cfg = S.RunConfig(demand_path="d", t100_paths=("t",), hubs=("AAA",))
    return S.RunOutput(totals={}, out_dir=run, config=cfg)


def _metrics(tmp_path, **kw):
    return xp.sensitivity_metrics(_toy_tif(tmp_path), cache_path=tmp_path / "c.json",
                                  coords=COORDS, **kw)


def test_sensitivity_metrics_cover_species_and_say_proxy(tmp_path):
    ms = _metrics(tmp_path, species=("NOx", "nvPM"), extra_radii=(11.5,), origin_shares=(1.0,))
    names = [m.name for m in ms]
    assert all("proxy" in n for n in names)
    assert {"exposure_proxy_NOx", "exposure_proxy_nvPM"} <= set(names)
    assert "exposure_proxy_NOx@R11.5" in names and "exposure_proxy_NOx@origin1" in names
    base = [m for m in ms if m.name == "exposure_proxy_NOx"][0]
    assert not base.hidden and "proxy" in base.unit
    assert [m for m in ms if m.name == "exposure_proxy_NOx@R11.5"][0].hidden
    assert xp.LIMITATIONS_TEXT in base.model_note


def test_sensitivity_metric_extract_matches_cli_numbers(tmp_path):
    ms = {m.name: m for m in _metrics(tmp_path, species=("NOx",), extra_radii=(11.5,), origin_shares=(1.0,))}
    run = _fake_run_output(tmp_path)
    pa, pb = _cells(TOY, CROSS + DIAG + TWO + KNIGHT), float(
        TOY[0, 4] + TOY[1, 4] + TOY[0, 3] + TOY[1, 3] + TOY[2, 4] + TOY[0, 2] + TOY[2, 3] + TOY[1, 2])
    p2p, hs = ms["exposure_proxy_NOx"].extract(run)
    assert p2p == pytest.approx(5 * pa + 5 * pb) and hs == pytest.approx(5 * pa + 5 * pb)
    p2p, hs = ms["exposure_proxy_NOx@origin1"].extract(run)
    assert p2p == pytest.approx(10 * pa)           # all at the origin AAA
    assert hs == pytest.approx(10 * pa + 0.0)      # A->FAR all at A; FAR->B all at FAR (0 persons)
    pa11 = _cells(TOY, CROSS)
    p2p, hs = ms["exposure_proxy_NOx@R11.5"].extract(run)
    assert p2p == pytest.approx(5 * pa11 + 5 * float(TOY[0, 4] + TOY[1, 4] + TOY[0, 3]))


def test_sensitivity_run_has_proxy_rows_and_r_axis_and_limitations(tmp_path):
    """End to end with the real pipeline and a fake species perf: baseline proxy,
    the R axis rows (proxy only, hidden metrics not tabulated as their own rows),
    and the limitations in the sensitivity MODEL.txt."""
    import pipeline  # noqa: F401
    from test_species_wiring import _fake_species_perf_for, _T100_HEADER
    names = ("NOx", "nvPM")
    demand = tmp_path / "d.csv"
    demand.write_text("origin,destination,passengers\nAAA,BBB,100.0\nBBB,FAR,80.0\nAAA,FAR,60.0\n")
    t100 = tmp_path / "t.csv"
    t100.write_text(_T100_HEADER +
                    "10.0,1500.0,1200.0,867.0,120.0,UA,AAA,BBB,614,1,2019,1\n"
                    "8.0,1200.0,960.0,1600.0,230.0,UA,BBB,FAR,614,1,2019,1\n"
                    "5.0,750.0,600.0,2704.0,390.0,UA,AAA,FAR,614,1,2019,1\n"
                    "10.0,1500.0,1190.0,867.0,120.0,UA,BBB,AAA,614,1,2019,1\n"
                    "8.0,1200.0,950.0,1600.0,230.0,UA,FAR,BBB,614,1,2019,1\n"
                    "5.0,750.0,595.0,2704.0,390.0,UA,FAR,AAA,614,1,2019,1\n")
    base = S.RunConfig(demand_path=str(demand), t100_paths=(str(t100),), hubs=("BBB",),
                       extra=(("species", names),))
    # airports.csv has no AAA/BBB/FAR: run_pipeline needs real coordinates, so use real codes
    pytest.importorskip("distance")
    import distance
    saved = dict(distance.AIRPORT_COORDS)
    try:
        distance.AIRPORT_COORDS.update(COORDS)
        ms = _metrics(tmp_path, species=names, extra_radii=(11.5,), origin_shares=(1.0,))
        axes = [xp.proxy_radius_axis(base, radii=(11.5,), species=names), xp.proxy_origin_share_axis(base, shares=(1.0,), species=names)]
        table = S.run_sensitivity(base, axes, [S.FUEL] + ms, _fake_species_perf_for(names), tmp_path / "w")
    finally:
        distance.AIRPORT_COORDS.clear(); distance.AIRPORT_COORDS.update(saved)
    assert "exposure_proxy_NOx" in table["baseline"]
    rrows = [r for r in table["rows"] if r["axis"] == "proxy_radius_R"]
    assert {r["metric"] for r in rrows} == {"exposure_proxy_NOx", "exposure_proxy_nvPM"}
    assert all(r["level"] == "R = 11.5 km (proxy)" for r in rrows)
    assert not [r for r in table["rows"] if "@" in r["metric"]]
    # R axis row value equals the hidden metric's baseline value
    hid = table["baseline"]["exposure_proxy_NOx@R11.5"]
    r = [x for x in rrows if x["metric"] == "exposure_proxy_NOx"][0]
    assert r["p2p"] == pytest.approx(hid["p2p"]) and r["hub_spoke"] == pytest.approx(hid["hub_spoke"])
    out = tmp_path / "tbl"
    out.mkdir()
    S.write_outputs(table, out)
    assert xp.LIMITATIONS_TEXT in (out / "MODEL.txt").read_text()
    assert "must not be presented as exposure" in (out / "MODEL.txt").read_text()


# ═══ 6. wiring ═══════════════════════════════════════════════════════════════
def test_cli_dispatch_routes_exposure_proxy_subcommand(tmp_path, monkeypatch):
    """`cli exposure-proxy ...` reaches exposure_proxy.main with the remaining argv
    (catches a subcommand that falls through to the legacy comparison parser)."""
    import cli
    seen = {}
    monkeypatch.setattr(xp, "main", lambda argv=None, coords=None: seen.setdefault("argv", list(argv)) and 0)
    assert cli._dispatch(["exposure-proxy", "--run", "X", "--out", "Y"]) == 0
    assert seen["argv"] == ["--run", "X", "--out", "Y"]


def test_run_sensitivity_script_parses_proxy_flag():
    """The script's --proxy flag exists (smoke: help text)."""
    import subprocess
    r = subprocess.run([sys.executable, str(_SRC.parent / "scripts" / "run_sensitivity.py"), "--help"],
                       capture_output=True, text=True)
    assert r.returncode == 0 and "--proxy" in r.stdout
