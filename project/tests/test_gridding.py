"""
Tests (NW-42): gridding segment emissions onto a parameterised lat/lon/vertical grid.

Scientific contract (written before the implementation)
--------------------------------------------------------
* The module is parameterised by GridDef (lon/lat edges + vertical edges in
  pressure or altitude).  GEOS-Chem 4x5 / 2x2.5 and the 72-level grid appear
  ONLY here as fixtures (gc_grid_fixtures.py); the real adjoint grid is NW-41.
* Mass conservation (AC#2): for every species and phase,
      sum(gridded cells) + mass_outside_domain == segment total   (rel 1e-12).
  Conservation is by construction of the weights; the tests exist to catch
  dropped points (edge/wrap/clip bugs), double counting, unit slips, and
  species cross-talk.
* LTO (AC#3): departure LTO mass is placed in the ORIGIN airport's column,
  arrival LTO mass in the DESTINATION column; cruise/climb/descent (CCD)
  mass follows the great-circle track.  Vertical placement by altitude.
Expected values are hand-derived or from independent formulas (movable-type
great-circle intermediate point, ISA tables) -- never from the code under test.
"""
from __future__ import annotations

import math

import numpy as np
import pytest

import gridding as g
from gc_grid_fixtures import (lon_lat_2x25, lon_lat_4x5, p_edges_72, AP72, BP72)

R = 6_371_000.0


# ── grid constructors ────────────────────────────────────────────────────────
def grid_alt(lon, lat, alt_edges=(0.0, 1000.0, 5000.0, 9000.0, 13000.0, 40000.0)):
    return g.GridDef(tuple(lon), tuple(lat), g.VerticalAxis("altitude_m", tuple(alt_edges)))


def gc4x5(nlev=72):
    lon, lat = lon_lat_4x5()
    return g.GridDef(lon, lat, g.VerticalAxis("pressure_hPa", p_edges_72(nlev)), "gc4x5")


def gc2x25(nlev=72):
    lon, lat = lon_lat_2x25()
    return g.GridDef(lon, lat, g.VerticalAxis("pressure_hPa", p_edges_72(nlev)), "gc2x25")


# ── fixtures sanity ──────────────────────────────────────────────────────────
def test_fixture_grid_shapes():
    assert gc4x5().shape == (72, 46, 72)
    assert gc2x25().shape == (72, 91, 144)
    assert gc4x5(47).shape == (47, 46, 72)


# ── cell areas ───────────────────────────────────────────────────────────────
@pytest.mark.parametrize("mk", [gc4x5, gc2x25])
def test_global_area_is_sphere(mk):
    a = g.cell_areas_m2(mk())
    assert a.shape == mk().shape[1:]
    assert a.sum() == pytest.approx(4 * math.pi * R**2, rel=1e-12)


def test_equatorial_cell_area_hand_calc():
    """1 deg x 1 deg cell straddling the equator: R^2 * (pi/180) * 2 sin(0.5 deg)."""
    grid = grid_alt([0.0, 1.0], [-0.5, 0.5])
    expect = R**2 * math.radians(1.0) * 2 * math.sin(math.radians(0.5))
    assert g.cell_areas_m2(grid)[0, 0] == pytest.approx(expect, rel=1e-12)


# ── ISA / hybrid pressure ────────────────────────────────────────────────────
@pytest.mark.parametrize("z,p", [(0.0, 1013.25), (11000.0, 226.3206), (20000.0, 54.7489)])
def test_isa_pressure_standard_table(z, p):
    assert g.isa_pressure_hpa(z) == pytest.approx(p, rel=1e-5)


def test_isa_pressure_strictly_decreasing_and_rejects_out_of_range():
    z = np.linspace(0, 32000, 200)
    assert np.all(np.diff(g.isa_pressure_hpa(z)) < 0)
    with pytest.raises(ValueError):
        g.isa_pressure_hpa(40000.0)
    with pytest.raises(ValueError):
        g.isa_pressure_hpa(float("nan"))


def test_hybrid_pressure_edges_matches_hand_value():
    """p = Ap + Bp*Ps.  Level edge 1: 0.04804826 + 0.984952*1013.25 = 0.04804826 + 998.002614 = 998.0507."""
    e = g.hybrid_pressure_edges(AP72, BP72, 1013.25)
    assert len(e) == 73
    assert e[0] == pytest.approx(1013.25, rel=1e-14)
    assert e[1] == pytest.approx(998.0507, abs=1e-3)
    assert e[-1] == pytest.approx(0.01, rel=1e-14)
    assert all(np.diff(e) < 0)


def test_lowest_gc_level_boundary_is_about_127_m():
    """Edge 1 = 998.05 hPa.  ISA: p(127 m) = 1013.25*(1-2.25577e-5*127)^5.25588 = 998.09 hPa and
    dp/dz = -0.119 hPa/m, so the edge is at ~127.3 m: 100 m is in level 0, 150 m in level 1."""
    grid = gc4x5()
    iz, *_ = g.locate(grid, np.array([40.0, 40.0]), np.array([0.0, 0.0]), np.array([100.0, 150.0]))
    assert list(iz) == [0, 1]


# ── locate: horizontal conventions ───────────────────────────────────────────
def _loc(grid, lat, lon, alt=0.0):
    r = g.locate(grid, np.array([lat], float), np.array([lon], float), np.array([alt], float))
    return tuple(int(x[0]) for x in r[:3]) + (bool(r[3][0]),)


def test_locate_4x5_hand_cases():
    grid = gc4x5()
    # lat edges -90,-88,-84,...: lat 0 is an edge -> upper cell (index 23); -89 -> 0; 89 -> 45; 90 inclusive -> 45
    assert _loc(grid, 0.0, 0.0)[1] == 23
    assert _loc(grid, -89.0, 0.0)[1] == 0
    assert _loc(grid, 89.0, 0.0)[1] == 45
    assert _loc(grid, 90.0, 0.0)[1] == 45
    assert _loc(grid, -90.0, 0.0)[1] == 0
    # lon: cell 0 is centred on the dateline [-182.5,-177.5); cell 36 is centred on 0
    assert _loc(grid, 10.0, 0.0)[2] == 36
    assert _loc(grid, 10.0, 180.0)[2] == 0
    assert _loc(grid, 10.0, -180.0)[2] == 0
    assert _loc(grid, 10.0, 179.0)[2] == 0
    assert _loc(grid, 10.0, -179.0)[2] == 0
    assert _loc(grid, 10.0, 175.0)[2] == 71
    assert _loc(grid, 10.0, -175.0)[2] == 1


def test_locate_is_periodic_in_longitude():
    grid = gc4x5()
    for lon in (-123.4, 0.0, 77.7, 179.9):
        assert _loc(grid, 33.0, lon) == _loc(grid, 33.0, lon + 360.0) == _loc(grid, 33.0, lon - 360.0)


def test_locate_regional_grid_flags_outside():
    grid = grid_alt([-130.0, -60.0], [20.0, 55.0])
    assert _loc(grid, 40.0, -100.0)[3] is True
    assert _loc(grid, 40.0, -50.0)[3] is False
    assert _loc(grid, 60.0, -100.0)[3] is False
    assert _loc(grid, 10.0, -100.0)[3] is False
    assert _loc(grid, 40.0, 100.0)[3] is False       # +100 is not -260 inside the box
    assert _loc(grid, 40.0, -100.0, alt=50000.0)[3] is False   # above top edge (40 km)


def test_locate_vertical_altitude_axis_edges():
    grid = grid_alt([0.0, 10.0], [0.0, 10.0])
    for z, lev in [(0.0, 0), (999.9, 0), (1000.0, 1), (4999.0, 1), (9000.0, 3), (40000.0, 4)]:
        assert _loc(grid, 5.0, 5.0, z)[0] == lev, z
    assert _loc(grid, 5.0, 5.0, -1.0)[3] is False


# ── great circle ─────────────────────────────────────────────────────────────
def test_great_circle_meridian_hand_case():
    lat, lon = g.great_circle_points((0.0, 0.0), (0.0, 90.0), np.array([0.0, 0.5, 1.0]))
    assert lat == pytest.approx([0.0, 0.0, 0.0], abs=1e-12)
    assert lon == pytest.approx([0.0, 45.0, 90.0], abs=1e-9)
    lat, lon = g.great_circle_points((0.0, 10.0), (60.0, 10.0), np.array([0.5]))
    assert lat == pytest.approx([30.0], abs=1e-9) and lon == pytest.approx([10.0], abs=1e-9)


def _midpoint_independent(p1, p2):
    """Movable-type 'midpoint' formula (different algebra from slerp)."""
    f1, l1 = map(math.radians, p1)
    f2, l2 = map(math.radians, p2)
    bx = math.cos(f2) * math.cos(l2 - l1)
    by = math.cos(f2) * math.sin(l2 - l1)
    fm = math.atan2(math.sin(f1) + math.sin(f2), math.hypot(math.cos(f1) + bx, by))
    lm = l1 + math.atan2(by, math.cos(f1) + bx)
    return math.degrees(fm), math.degrees(lm)


def test_great_circle_midpoint_bos_sfo_matches_independent_formula():
    bos, sfo = (42.3643, -71.0052), (37.6188, -122.3750)
    lat, lon = g.great_circle_points(bos, sfo, np.array([0.5]))
    elat, elon = _midpoint_independent(bos, sfo)
    assert lat[0] == pytest.approx(elat, abs=1e-9)
    assert lon[0] == pytest.approx(elon, abs=1e-9)
    assert lat[0] > 42.0      # a great circle bulges poleward of the rhumb mid-latitude (~40)


def test_great_circle_fraction_is_distance_fraction_and_endpoints_exact():
    import distance as d
    p1, p2 = (42.3643, -71.0052), (37.6188, -122.3750)
    f = np.linspace(0, 1, 11)
    lat, lon = g.great_circle_points(p1, p2, f)
    tot = d.haversine_nm(*p1, *p2)
    for fi, la, lo in zip(f, lat, lon):
        assert d.haversine_nm(*p1, la, lo) == pytest.approx(fi * tot, rel=1e-9, abs=1e-6)
    assert (lat[0], lon[0]) == pytest.approx(p1, abs=1e-10)
    assert (lat[-1], lon[-1]) == pytest.approx(p2, abs=1e-10)


def test_great_circle_degenerate_and_antipodal():
    lat, lon = g.great_circle_points((10.0, 20.0), (10.0, 20.0), np.array([0.0, 0.3, 1.0]))
    assert list(lat) == [10.0] * 3 and list(lon) == [20.0] * 3
    with pytest.raises(ValueError):
        g.great_circle_points((0.0, 0.0), (0.0, 180.0), np.array([0.5]))


# ── synthetic profile: hand-calculated segment gridding ──────────────────────
def prof(frac, alt_m, role, **mass):
    return g.FlightProfile(frac=np.array(frac, float), alt_m=np.array(alt_m, float),
                           role=np.array(role, int), mass={k: np.array(v, float) for k, v in mass.items()})


DEP, ARR, CCD = g.LTO_DEP, g.LTO_ARR, g.CCD


def _toy_profile():
    # 4 intervals: departure LTO @100 m (w 1), arrival LTO @100 m (w 3),
    #              CCD @frac .3 / 10 km (w 1), CCD @frac .8 / 10 km (w 3).
    # (fracs chosen off cell edges: on an equatorial 40-deg track they are lon 12 and 32)
    return prof([0.0, 1.0, 0.3, 0.8], [100, 100, 10000, 10000], [DEP, ARR, CCD, CCD],
                NOx=[1, 3, 1, 3], fuel=[1, 3, 1, 3])


def test_grid_segment_hand_calculation():
    """Equator (0,0)->(0,40), 10-degree lon cells over [0,40], lat cells [-5,5].
    Segment NOx: LTO 8 kg, CCD 4 kg.  LTO weights 1:3 -> 2 kg at origin cell, 6 kg at
    destination cell.  CCD 1:3 at frac .3 (lon 12 -> cell 1) and .8 (lon 32 -> cell 3):
    1 kg and 3 kg, at altitude 10 km -> level 3 ([9000,13000))."""
    grid = grid_alt([0, 10, 20, 30, 40], [-5.0, 5.0])
    out = g.GriddedEmissions.empty(grid)
    g.grid_segment(out, _toy_profile(), (0.0, 0.0), (0.0, 40.0), {"NOx": {"LTO": 8.0, "CCD": 4.0}})
    lto = out.fields["NOx"]["LTO"]
    ccd = out.fields["NOx"]["CCD"]
    assert lto[0, 0, 0] == pytest.approx(2.0, rel=1e-14)
    assert lto[0, 0, 3] == pytest.approx(6.0, rel=1e-14)       # lon 40 is the inclusive top edge
    assert lto.sum() == pytest.approx(8.0, rel=1e-14)
    assert ccd[3, 0, 1] == pytest.approx(1.0, rel=1e-14)
    assert ccd[3, 0, 3] == pytest.approx(3.0, rel=1e-14)
    assert ccd.sum() == pytest.approx(4.0, rel=1e-14)
    assert out.outside_kg("NOx") == 0.0


def test_grid_segment_outside_mass_is_tracked_not_dropped():
    grid = grid_alt([0, 10, 20], [-5.0, 5.0])      # destination (lon 40) lies outside
    out = g.GriddedEmissions.empty(grid)
    g.grid_segment(out, _toy_profile(), (0.0, 0.0), (0.0, 40.0), {"NOx": {"LTO": 8.0, "CCD": 4.0}})
    assert out.total_kg("NOx") == pytest.approx(2.0 + 1.0, rel=1e-14)      # origin LTO + CCD@lon 12
    assert out.outside_kg("NOx") == pytest.approx(6.0 + 3.0, rel=1e-14)
    assert out.total_kg("NOx") + out.outside_kg("NOx") == pytest.approx(12.0, rel=1e-14)


def test_species_do_not_cross_talk():
    grid = grid_alt([0, 10, 20, 30, 40], [-5.0, 5.0])
    p = prof([0.0, 1.0, 0.5], [100, 100, 10000], [DEP, ARR, CCD],
             A=[1, 1, 1], B=[1, 0, 0], fuel=[1, 1, 1])
    out = g.GriddedEmissions.empty(grid)
    g.grid_segment(out, p, (0.0, 0.0), (0.0, 40.0), {"A": {"LTO": 2.0, "CCD": 5.0}, "B": {"LTO": 7.0}})
    assert out.fields["B"]["LTO"][0, 0, 0] == pytest.approx(7.0)
    assert out.fields["B"]["LTO"].sum() == pytest.approx(7.0)      # B has no arrival weight
    assert "CCD" not in out.fields["B"] or out.fields["B"]["CCD"].sum() == 0.0
    assert out.fields["A"]["LTO"][0, 0, 3] == pytest.approx(1.0)


def test_linearity_in_totals():
    grid = grid_alt([0, 10, 20, 30, 40], [-5.0, 5.0])
    a, b = g.GriddedEmissions.empty(grid), g.GriddedEmissions.empty(grid)
    g.grid_segment(a, _toy_profile(), (0, 0), (0, 40), {"NOx": {"LTO": 8.0, "CCD": 4.0}})
    g.grid_segment(b, _toy_profile(), (0, 0), (0, 40), {"NOx": {"LTO": 24.0, "CCD": 12.0}})
    for ph in ("LTO", "CCD"):
        assert b.fields["NOx"][ph] == pytest.approx(3.0 * a.fields["NOx"][ph], rel=1e-14)


# ── input validation ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("lon,lat,vert", [
    ((0, 10, 5), (0, 1), g.VerticalAxis("altitude_m", (0, 1))),            # non-monotonic lon
    ((0, 400), (0, 1), g.VerticalAxis("altitude_m", (0, 1))),              # span > 360
    ((0, 10), (-91, 1), g.VerticalAxis("altitude_m", (0, 1))),             # lat beyond pole
    ((0, 10), (0, float("nan")), g.VerticalAxis("altitude_m", (0, 1))),    # non-finite
    ((0,), (0, 1), g.VerticalAxis("altitude_m", (0, 1))),                  # single edge
    ((0, 10), (0, 1), g.VerticalAxis("altitude_m", (1, 0))),               # altitude must increase
    ((0, 10), (0, 1), g.VerticalAxis("pressure_hPa", (100, 1000))),        # pressure must decrease
    ((0, 10), (0, 1), g.VerticalAxis("pressure_hPa", (1000, -1))),         # non-positive pressure
    ((0, 10), (0, 1), g.VerticalAxis("sigma", (1, 0))),                    # unknown kind
])
def test_griddef_rejects_invalid(lon, lat, vert):
    with pytest.raises(ValueError):
        g.GridDef(tuple(lon), tuple(lat), vert)


def test_grid_segment_rejects_bad_inputs():
    grid = grid_alt([0, 10, 20, 30, 40], [-5.0, 5.0])
    out = g.GriddedEmissions.empty(grid)
    with pytest.raises(ValueError, match="phase"):
        g.grid_segment(out, _toy_profile(), (0, 0), (0, 40), {"NOx": {"TAXI": 1.0}})
    with pytest.raises(ValueError, match="negative|finite"):
        g.grid_segment(out, _toy_profile(), (0, 0), (0, 40), {"NOx": {"LTO": -1.0}})
    with pytest.raises(ValueError, match="finite"):
        g.grid_segment(out, _toy_profile(), (0, 0), (0, 40), {"NOx": {"LTO": float("nan")}})
    with pytest.raises(KeyError, match="SO2"):
        g.grid_segment(out, _toy_profile(), (0, 0), (0, 40), {"SO2": {"LTO": 1.0}})
    p0 = prof([0.0, 1.0, 0.5], [100, 100, 10000], [DEP, ARR, CCD], NOx=[1, 1, 0])
    with pytest.raises(ValueError, match="no CCD weight"):
        g.grid_segment(out, p0, (0, 0), (0, 40), {"NOx": {"CCD": 1.0}})
    # zero target with zero weight is fine (nothing to place)
    g.grid_segment(out, p0, (0, 0), (0, 40), {"NOx": {"CCD": 0.0}})


def test_profile_validation():
    with pytest.raises(ValueError):
        prof([0.0, 1.5], [0, 0], [DEP, CCD], NOx=[1, 1])          # frac outside [0,1]
    with pytest.raises(ValueError):
        prof([0.0, 1.0], [0, 0], [DEP, 7], NOx=[1, 1])            # unknown role
    with pytest.raises(ValueError):
        prof([0.0, 1.0], [0, 0], [DEP, CCD], NOx=[1, -1])         # negative mass
    with pytest.raises(ValueError):
        prof([0.0, 1.0], [0, 0], [DEP, CCD], NOx=[1, 1, 1])       # length mismatch


# ── conservation: property tests (seeded random grids, routes, profiles) ─────
def _antipodal(o, d):
    import distance as dd
    return dd.haversine_nm(*o, *d) > 10700.0      # within ~50 nm of pi*R (10 807 nm)


def _rand_grid(rng):
    glob = rng.random() < 0.4
    if glob:
        lon0 = rng.uniform(-200, -150)
        lon = lon0 + np.sort(np.concatenate([[0.0, 360.0], rng.uniform(5, 355, rng.integers(2, 30))]))
        lat = np.sort(np.concatenate([[-90.0, 90.0], rng.uniform(-89, 89, rng.integers(1, 25))]))
    else:
        lon = np.sort(rng.uniform(-170, 170, rng.integers(3, 12)))
        lat = np.sort(rng.uniform(-60, 70, rng.integers(3, 12)))
    alt = np.sort(np.concatenate([[0.0], rng.uniform(100, 14000, rng.integers(2, 12))]))
    if rng.random() < 0.5:
        return g.GridDef(tuple(lon), tuple(lat), g.VerticalAxis("altitude_m", tuple(alt)))
    p = g.isa_pressure_hpa(alt)
    return g.GridDef(tuple(lon), tuple(lat), g.VerticalAxis("pressure_hPa", tuple(p)))


def _rand_profile(rng, species):
    n = int(rng.integers(5, 60))
    role = rng.integers(0, 3, n)
    role[:3] = [DEP, ARR, CCD]
    mass = {s: rng.random(n) * (rng.random(n) < 0.8) + 1e-6 for s in species}
    return g.FlightProfile(frac=rng.random(n), alt_m=rng.uniform(0, 13000, n), role=role, mass=mass)


@pytest.mark.parametrize("seed", range(40))
def test_conservation_random_grids_routes_profiles(seed):
    rng = np.random.default_rng(seed)
    grid = _rand_grid(rng)
    sp = ["NOx", "nvPM", "SO2"]
    out = g.GriddedEmissions.empty(grid)
    expected = {s: {"LTO": 0.0, "CCD": 0.0} for s in sp}
    for _ in range(int(rng.integers(1, 6))):
        o = (rng.uniform(-80, 80), rng.uniform(-180, 180))
        d = (rng.uniform(-80, 80), rng.uniform(-180, 180))
        if _antipodal(o, d):
            continue
        tot = {s: {"LTO": 10 ** rng.uniform(-3, 4), "CCD": 10 ** rng.uniform(-3, 5)} for s in sp}
        g.grid_segment(out, _rand_profile(rng, sp), o, d, tot)
        for s in sp:
            for ph in tot[s]:
                expected[s][ph] += tot[s][ph]
    for s in sp:
        for ph in ("LTO", "CCD"):
            got = float(out.fields[s][ph].sum()) + out.outside_kg(s, ph)
            assert got == pytest.approx(expected[s][ph], rel=1e-12), (seed, s, ph)


def test_global_grid_has_nothing_outside():
    """A global lat/lon grid with a vertical axis spanning all flight altitudes loses nothing."""
    lon, lat = lon_lat_4x5()
    grid = g.GridDef(lon, lat, g.VerticalAxis("altitude_m", (0.0, 3000.0, 20000.0)))
    out = g.GriddedEmissions.empty(grid)
    rng = np.random.default_rng(0)
    for _ in range(20):
        o = (rng.uniform(-85, 85), rng.uniform(-180, 180))
        d = (rng.uniform(-85, 85), rng.uniform(-180, 180))
        if _antipodal(o, d):
            continue
        g.grid_segment(out, _rand_profile(rng, ["NOx"]), o, d, {"NOx": {"LTO": 1.0, "CCD": 2.0}})
    assert out.outside_kg("NOx") == 0.0


def test_rotation_by_one_cell_rolls_field():
    """Metamorphic: shifting every longitude by one cell width (5 deg) on the periodic 4x5 grid
    rolls the field by exactly one lon index (great circles are rotation-covariant)."""
    grid = gc4x5()
    rng = np.random.default_rng(3)
    prof_ = _rand_profile(rng, ["NOx"])
    o, d = (30.3, -100.7), (48.1, -20.2)
    a, b = g.GriddedEmissions.empty(grid), g.GriddedEmissions.empty(grid)
    tot = {"NOx": {"LTO": 5.0, "CCD": 9.0}}
    g.grid_segment(a, prof_, o, d, tot)
    g.grid_segment(b, prof_, (o[0], o[1] + 5.0), (d[0], d[1] + 5.0), tot)
    for ph in ("LTO", "CCD"):
        assert np.array_equal(np.roll(a.fields["NOx"][ph], 1, axis=2), b.fields["NOx"][ph])


def test_nested_coarse_grid_equals_aggregated_fine_grid():
    """Metamorphic: a coarse grid built from every other fine edge (horizontal and vertical)
    gives exactly the fine field summed over 2x2x2 blocks."""
    rng = np.random.default_rng(11)
    lon = np.linspace(-120, -60, 13)
    lat = np.linspace(20, 56, 13)
    alt = np.array([0, 500, 1000, 3000, 5000, 7000, 9000, 11000, 13000.0])
    fine = grid_alt(lon, lat, alt)
    coarse = grid_alt(lon[::2], lat[::2], alt[::2])
    pf = _rand_profile(rng, ["NOx"])
    pf.alt_m[:] = rng.uniform(0, 12999, len(pf.alt_m))
    a, b = g.GriddedEmissions.empty(fine), g.GriddedEmissions.empty(coarse)
    tot = {"NOx": {"LTO": 4.0, "CCD": 11.0}}
    o, d = (30.0, -115.0), (50.0, -65.0)
    g.grid_segment(a, pf, o, d, tot)
    g.grid_segment(b, pf, o, d, tot)
    for ph in ("LTO", "CCD"):
        f = a.fields["NOx"][ph]
        agg = f.reshape(4, 2, 6, 2, 6, 2).sum(axis=(1, 3, 5))
        assert agg == pytest.approx(b.fields["NOx"][ph], rel=1e-12, abs=1e-15)


# ── conservation checker and round trip ──────────────────────────────────────
def _toy_perf(scale=1.0):
    seg = {"passengers": 1.0, "flights": 1.0, "fuel_kg": 4.0 * scale, "nox_kg": 12.0 * scale,
           "unmapped_share": 0.0,
           "fuel_phase_kg": {"LTO": 1.0 * scale, "CCD": 3.0 * scale},
           "species_kg": {"NOx": {"LTO": 8.0 * scale, "CCD": 4.0 * scale}}}
    return {"segments": {("AAA", "BBB"): seg},
            "total_species_kg": {"NOx": {"LTO": 8.0 * scale, "CCD": 4.0 * scale}},
            "total_fuel_phase_kg": {"LTO": 1.0 * scale, "CCD": 3.0 * scale}}


COORDS = {"AAA": (0.0, 0.0), "BBB": (0.0, 40.0), "HUB": (30.0, 20.0)}


def test_grid_network_conserves_and_includes_fuel():
    grid = grid_alt([0, 10, 20, 30, 40], [-5.0, 5.0])
    out = g.grid_network(grid, _toy_perf(), lambda o, d, seg: _toy_profile(), COORDS)
    assert out.total_kg("NOx") == pytest.approx(12.0, rel=1e-14)
    assert out.total_kg("fuel") == pytest.approx(4.0, rel=1e-14)
    assert g.conservation_report(out, _toy_perf())["NOx"] < 1e-13


def test_grid_network_scales_linearly():
    grid = grid_alt([0, 10, 20, 30, 40], [-5.0, 5.0])
    a = g.grid_network(grid, _toy_perf(1.0), lambda o, d, s: _toy_profile(), COORDS)
    b = g.grid_network(grid, _toy_perf(7.0), lambda o, d, s: _toy_profile(), COORDS)
    assert b.field("NOx") == pytest.approx(7.0 * a.field("NOx"), rel=1e-13)


def test_check_conservation_detects_tampering():
    """Mutation guard: if a cell loses 1% of mass, the checker must raise."""
    grid = grid_alt([0, 10, 20, 30, 40], [-5.0, 5.0])
    out = g.grid_network(grid, _toy_perf(), lambda o, d, s: _toy_profile(), COORDS)
    out.fields["NOx"]["CCD"][3, 0, 3] *= 0.99
    with pytest.raises(g.ConservationError, match="NOx"):
        g.check_conservation(out, _toy_perf())
    out.fields["NOx"]["CCD"][3, 0, 3] /= 0.99
    g.check_conservation(out, _toy_perf())
    out.outside["NOx"]["LTO"] = 0.5          # fabricated outside mass also detected
    with pytest.raises(g.ConservationError):
        g.check_conservation(out, _toy_perf())


def test_grid_network_unknown_airport_is_explicit():
    grid = grid_alt([0, 10, 20, 30, 40], [-5.0, 5.0])
    with pytest.raises(KeyError, match="BBB"):
        g.grid_network(grid, _toy_perf(), lambda o, d, s: _toy_profile(), {"AAA": (0.0, 0.0)})


def test_npz_round_trip(tmp_path):
    grid = grid_alt([0, 10, 20, 30, 40], [-5.0, 5.0])
    out = g.grid_network(grid, _toy_perf(), lambda o, d, s: _toy_profile(), COORDS)
    out.outside["NOx"]["CCD"] = 0.25
    p = tmp_path / "f.npz"
    out.to_npz(p)
    back = g.GriddedEmissions.from_npz(p)
    assert back.grid == out.grid
    assert back.outside_kg("NOx", "CCD") == 0.25
    for sp in out.fields:
        for ph in out.fields[sp]:
            assert np.array_equal(back.fields[sp][ph], out.fields[sp][ph])


def test_hub_vs_direct_differ_spatially_not_by_construction():
    """Same pax, routed A->B direct vs A->HUB->B: with the same per-leg profile the hub
    network puts mass in the HUB column that the direct network never touches."""
    grid = grid_alt([0, 10, 20, 30, 40], [-5.0, 35.0])
    direct = _toy_perf()
    seg = _toy_perf()["segments"][("AAA", "BBB")]
    hub = {"segments": {("AAA", "HUB"): seg, ("HUB", "BBB"): seg}}
    a = g.grid_network(grid, direct, lambda o, d, s: _toy_profile(), COORDS, check=False)
    b = g.grid_network(grid, hub, lambda o, d, s: _toy_profile(), COORDS, check=False)
    assert b.field("NOx")[0, 0, 2] > 0.0          # LTO at the hub column
    assert a.field("NOx")[0, 0, 2] == 0.0


# ── OpenAP trajectory profile (real) ─────────────────────────────────────────
import flight_emissions as fe


@pytest.fixture(scope="module")
def b738_profile():
    return g.openap_profile("b738", 1200.0)


def test_openap_profile_totals_equal_flight_species(b738_profile):
    """The per-interval profile integrates to the NW-40 phase totals (pins the duplicated
    fuel-flow/rate path in gridding to flight_emissions.flight_species)."""
    ref = fe.flight_species("b738", 1200.0)
    p = b738_profile
    lto = p.role != CCD
    for sp in fe.DEFAULT_SPECIES:
        assert p.mass[sp][lto].sum() == pytest.approx(ref["species_kg"][sp]["LTO"], rel=1e-9)
        assert p.mass[sp][~lto].sum() == pytest.approx(ref["species_kg"][sp]["CCD"], rel=1e-9)
    assert p.mass["fuel"][lto].sum() == pytest.approx(ref["fuel_kg"]["LTO"], rel=1e-9)
    assert p.mass["fuel"][~lto].sum() == pytest.approx(ref["fuel_kg"]["CCD"], rel=1e-9)


def test_openap_profile_structure(b738_profile):
    p = b738_profile
    assert np.all(np.diff(p.frac) >= 0) and p.frac[0] >= 0 and p.frac[-1] <= 1
    dep, arr = np.where(p.role == DEP)[0], np.where(p.role == ARR)[0]
    assert len(dep) > 10 and len(arr) > 10
    assert dep.max() < arr.min()                      # all departure LTO precedes all arrival LTO
    assert np.all(p.alt_m[p.role != CCD] <= 3000 * 0.3048 + 100)   # LTO is low (midpoint alt of <=3000 ft rows)
    assert p.alt_m.max() > 9000                       # a 1200 nm flight cruises above FL300
    assert np.all(p.frac[p.role == DEP] < 0.1) and np.all(p.frac[p.role == ARR] > 0.9)
    # CCD mass is dominated by cruise levels, not by the low climb
    ccd = p.role == CCD
    assert (p.mass["fuel"][ccd] * p.alt_m[ccd]).sum() / p.mass["fuel"][ccd].sum() > 5000


def test_mix_profiles_weights_and_validation():
    a = prof([0.1], [100], [DEP], NOx=[2.0], fuel=[2.0])
    b = prof([0.9], [200], [ARR], NOx=[4.0], fuel=[4.0])
    m = g.mix_profiles([a, b], [0.25, 0.75])
    assert list(m.mass["NOx"]) == [0.5, 3.0]
    with pytest.raises(ValueError):
        g.mix_profiles([a, b], [0.0, 0.0])
    with pytest.raises(ValueError):
        g.mix_profiles([a, b], [1.0])


# ── known route end-to-end: BOS -> SFO on both GEOS-Chem fixture grids ───────
BOS, SFO = (42.3643, -71.0052), (37.6188, -122.3750)


@pytest.fixture(scope="module")
def bos_sfo_perf():
    import distance as d
    nm = d.haversine_nm(*BOS, *SFO)
    ref = fe.flight_species("b738", round(nm / 10) * 10)
    flights = 10.0
    sp = {s: {ph: v * flights for ph, v in ph_.items()} for s, ph_ in ref["species_kg"].items()}
    fuel = {ph: v * flights for ph, v in ref["fuel_kg"].items()}
    seg = {"passengers": 1.0, "flights": flights, "fuel_phase_kg": fuel, "species_kg": sp,
           "fuel_kg": sum(fuel.values()), "nox_kg": sum(sp["NOx"].values()), "unmapped_share": 0.0}
    return {"segments": {("BOS", "SFO"): seg}}, round(nm / 10) * 10


@pytest.mark.parametrize("mk", [gc4x5, gc2x25])
def test_known_route_bos_sfo(mk, bos_sfo_perf):
    perf, nm = bos_sfo_perf
    grid = mk()
    prof_ = g.openap_profile("b738", nm)
    out = g.grid_network(grid, perf, lambda o, d, s: prof_, {"BOS": BOS, "SFO": SFO})

    # AC#2 per species and phase (grid_network checks too; re-assert here explicitly)
    for sp, ph_ in perf["segments"][("BOS", "SFO")]["species_kg"].items():
        for ph, kg in ph_.items():
            assert out.fields[sp][ph].sum() + out.outside_kg(sp, ph) == pytest.approx(kg, rel=1e-12)
    assert all(out.outside_kg(sp) == 0.0 for sp in out.fields)       # global grid, nothing lost

    # AC#3a: LTO lands only in the BOS and SFO columns, split by the profile weights
    ilat_b, ilon_b = _loc(grid, *BOS)[1:3]
    ilat_s, ilon_s = _loc(grid, *SFO)[1:3]
    for sp in ("NOx", "nvPM", "HC"):
        lto = out.fields[sp]["LTO"]
        col_b, col_s = lto[:, ilat_b, ilon_b].sum(), lto[:, ilat_s, ilon_s].sum()
        assert col_b + col_s == pytest.approx(lto.sum(), rel=1e-12)
        p = prof_
        w_dep = p.mass[sp][p.role == DEP].sum() / p.mass[sp][p.role != CCD].sum()
        assert col_b / lto.sum() == pytest.approx(w_dep, rel=1e-9)
        # LTO is vertically low: nothing above ~700 hPa (ISA ~3 km)
        assert lto.sum(axis=(1, 2))[_levels_above(grid, 3200.0):].sum() == 0.0

    # AC#3b: CCD is spread along the track, in many cells, all near the great circle
    ccd = out.fields["NOx"]["CCD"]
    cols = ccd.sum(axis=0) > 0
    n_cells = int(cols.sum())
    assert n_cells >= (10 if mk is gc4x5 else 20)   # 51 deg of longitude / cell width
    lat_c = 0.5 * (np.array(grid.lat_edges[:-1]) + np.array(grid.lat_edges[1:]))
    lon_c = 0.5 * (np.array(grid.lon_edges[:-1]) + np.array(grid.lon_edges[1:]))
    L = np.array(grid.lon_edges)
    for i, j in zip(*np.where(cols)):
        assert _xtrack_km(BOS, SFO, lat_c[i], lon_c[j]) < (350.0 if mk is gc4x5 else 220.0), (i, j)
    # most CCD mass is far from the airports: cruise, not the airport column
    near = ccd[:, ilat_b, ilon_b].sum() + ccd[:, ilat_s, ilon_s].sum()
    assert near / ccd.sum() < 0.35
    # mass-weighted CCD longitude lies between the endpoints (-122.4 .. -71.0)
    lon_mass = (ccd.sum(axis=(0, 1)) * lon_c).sum() / ccd.sum()
    assert -122.4 < lon_mass < -71.0
    # cruise levels: >60% of CCD mass between 150 and 350 hPa
    p_mid = np.sqrt(np.array(grid.vertical.edges[:-1]) * np.array(grid.vertical.edges[1:]))
    sel = (p_mid > 150) & (p_mid < 350)
    assert ccd.sum(axis=(1, 2))[sel].sum() / ccd.sum() > 0.6


def _levels_above(grid, z_m):
    edges = np.array(grid.vertical.edges)
    p = g.isa_pressure_hpa(z_m)
    return int(np.searchsorted(-edges, -p, side="right"))      # first level whose bottom edge is above z


def _xtrack_km(p1, p2, lat, lon):
    """Cross-track distance of (lat,lon) from the great circle p1->p2 (spherical formula)."""
    f1, l1, f2, l2, f3, l3 = map(math.radians, (*p1, *p2, lat, lon))

    def brg(fa, la, fb, lb):
        return math.atan2(math.sin(lb - la) * math.cos(fb),
                          math.cos(fa) * math.sin(fb) - math.sin(fa) * math.cos(fb) * math.cos(lb - la))

    def ang(fa, la, fb, lb):
        h = math.sin((fb - fa) / 2) ** 2 + math.cos(fa) * math.cos(fb) * math.sin((lb - la) / 2) ** 2
        return 2 * math.asin(math.sqrt(h))

    d13 = ang(f1, l1, f3, l3)
    return abs(math.asin(math.sin(d13) * math.sin(brg(f1, l1, f3, l3) - brg(f1, l1, f2, l2)))) * R / 1000.0


def test_openap_profile_altitude_units_ft_to_m(b738_profile):
    """Altitudes are ft in OpenAP; interval midpoints are converted at exactly 0.3048 m/ft.
    A flat cruise interval's altitude must equal the trajectory altitude * 0.3048 (<0.1 %)."""
    import openap_perf as op
    df = op.trajectory_for_distance("b738", 1200.0)
    cruise_ft = float(df["altitude"].max())
    p = b738_profile
    assert p.alt_m.max() == pytest.approx(cruise_ft * 0.3048, rel=1e-3)
    assert 9500.0 < p.alt_m.max() < 13000.0      # sanity: FL310-FL410 in metres, not feet


def test_end_to_end_network_perf_to_grid_conserves():
    """network_perf (real OpenAP species perf) -> grid_network with make_profile_fn on a global
    4x5 grid, for a direct and a hub routing of the same demand: per-species conservation
    holds for both, and the hub network deposits LTO mass in the hub column."""
    from fleet import BTS_TO_OPENAP
    from network_perf import network_perf
    from networks import RouteFlow
    import distance as d

    code = next(c for c, a in BTS_TO_OPENAP.items() if a == "b738")
    nodes = {"BOS": d.AIRPORT_COORDS["BOS"], "ORD": d.AIRPORT_COORDS["ORD"], "SFO": d.AIRPORT_COORDS["SFO"]}

    def run(routes):
        segs = {(a, b) for r in routes for a, b in zip(r.route[:-1], r.route[1:])}
        mix = {s: {"shares": {code: 1.0}, "seats_per_departure": 150.0, "load_factor": 0.8,
                   "_total_departures": 1.0} for s in segs}
        res = network_perf(routes, mix, fe.make_species_perf(), d.distance_nm)
        out = g.grid_network(gc4x5(), res, g.make_profile_fn(mix, d.distance_nm), nodes)
        return res, out

    r_direct, o_direct = run([RouteFlow("BOS", "SFO", ("BOS", "SFO"), 1200.0)])
    r_hub, o_hub = run([RouteFlow("BOS", "SFO", ("BOS", "ORD", "SFO"), 1200.0)])
    for res, out in ((r_direct, o_direct), (r_hub, o_hub)):
        for sp, ph in res["total_species_kg"].items():
            for p, kg in ph.items():
                assert out.total_kg(sp, p) + out.outside_kg(sp, p) == pytest.approx(kg, rel=1e-12)
        assert out.total_kg("fuel") == pytest.approx(res["total_fuel_kg"], rel=1e-12)
    ilat, ilon = _loc(gc4x5(), *nodes["ORD"])[1:3]
    assert o_direct.field("NOx", "LTO")[:, ilat, ilon].sum() == 0.0
    assert o_hub.field("NOx", "LTO")[:, ilat, ilon].sum() > 0.0
