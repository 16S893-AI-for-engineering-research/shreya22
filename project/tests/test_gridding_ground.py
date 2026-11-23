"""
NW-55 AC3: ground (GND) emissions are placed at the AIRPORT location for gridding.

Contract
--------
A network_perf result with ground (per segment {'dep','arr'} movement sums) is gridded so that
  * the departure side of segment (o, d) goes to the cell containing o at the surface,
  * the arrival side goes to the cell containing d at the surface,
  * the phase is 'GND' (separate from LTO / CCD, which are unchanged),
  * mass is conserved: sum(cells) + outside == segment sum, per species, for GND too.
Surface = the lowest vertical level (altitude 0 m: the ground source is on the ground; the OpenAP
trajectory has no taxi, so there is no profile to follow).

Toy: AAA (0, 0) and BBB (0, 40) on a 4 x 1 degree grid, 2 vertical levels [0, 1000) [1000, 40000].
Segment AAA->BBB: dep ground NOx 3.0, fuel 30 (all at AAA); arr NOx 1.0, fuel 10 (all at BBB).
Mistakes caught: dep/arr swapped, ground following the great-circle track, ground aloft,
conservation break, flight phases changed.
"""
from __future__ import annotations

import pathlib
import sys

import numpy as np
import pytest

_SRC = pathlib.Path(__file__).resolve().parent.parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import gridding as g  # noqa: E402
from test_gridding import COORDS, _toy_perf, _toy_profile, grid_alt  # noqa: E402


def _perf_with_ground():
    p = _toy_perf()
    seg = p["segments"][("AAA", "BBB")]
    seg["ground"] = {
        "dep": {"fuel_kg": 30.0, "species_kg": {"NOx": 3.0}},
        "arr": {"fuel_kg": 10.0, "species_kg": {"NOx": 1.0}},
    }
    p["total_ground"] = {"fuel_kg": 40.0, "species_kg": {"NOx": 4.0}}
    return p


def _grid():
    return grid_alt([0, 10, 20, 30, 40], [-5.0, 5.0], alt_edges=(0.0, 1000.0, 40000.0))


def _run(**kw):
    return g.grid_network(_grid(), _perf_with_ground(), lambda o, d, s: _toy_profile(), COORDS, **kw)


def test_ground_mass_lands_in_the_surface_cell_of_origin_and_destination():
    out = _run()
    gnd = out.fields["NOx"]["GND"]
    assert gnd.shape == _grid().shape
    # AAA lon 0 is on the edge of the first cell [0, 10) (east of the edge); BBB lon 40 is the last
    # edge, inclusive -> last cell.  Surface level = index 0.  Lat 0 -> the one lat cell.
    assert gnd[0, 0, 0] == pytest.approx(3.0, rel=1e-14)
    assert gnd[0, 0, 3] == pytest.approx(1.0, rel=1e-14)
    assert gnd.sum() == pytest.approx(4.0, rel=1e-14)
    assert out.fields["fuel"]["GND"][0, 0, 0] == pytest.approx(30.0)
    assert out.fields["fuel"]["GND"][0, 0, 3] == pytest.approx(10.0)
    assert np.count_nonzero(gnd) == 2                          # nothing along the track or aloft


def test_flight_phases_are_unchanged_by_ground():
    base = g.grid_network(_grid(), _toy_perf(), lambda o, d, s: _toy_profile(), COORDS)
    out = _run()
    for sp in ("NOx", "fuel"):
        for ph in ("LTO", "CCD"):
            assert np.array_equal(out.fields[sp][ph], base.fields[sp][ph]), (sp, ph)
    assert "GND" not in base.fields["NOx"]


def test_conservation_includes_ground_and_detects_ground_tampering():
    out = _run()
    rep = g.check_conservation(out, _perf_with_ground())
    assert rep["NOx"] < 1e-13
    out.fields["NOx"]["GND"][0, 0, 0] *= 0.99
    with pytest.raises(g.ConservationError, match="NOx"):
        g.check_conservation(out, _perf_with_ground())


def test_ground_outside_the_grid_domain_goes_to_the_outside_ledger():
    small = grid_alt([0, 10], [-5.0, 5.0], alt_edges=(0.0, 1000.0, 40000.0))
    out = g.grid_network(small, _perf_with_ground(), lambda o, d, s: _toy_profile(), COORDS, check=False)
    assert out.total_kg("NOx", "GND") == pytest.approx(3.0)            # only AAA is inside
    assert out.outside_kg("NOx", "GND") == pytest.approx(1.0)
    g.check_conservation(out, _perf_with_ground())


def test_pressure_axis_surface_is_the_lowest_level():
    from gc_grid_fixtures import lon_lat_4x5, p_edges_72
    lon, lat = lon_lat_4x5()
    grid = g.GridDef(lon, lat, g.VerticalAxis("pressure_hPa", p_edges_72(72)))
    out = g.grid_network(grid, _perf_with_ground(), lambda o, d, s: _toy_profile(), COORDS)
    z = np.nonzero(out.fields["NOx"]["GND"])[0]
    assert set(z.tolist()) == {0}


def test_ground_species_not_in_the_flight_profile_is_still_placed():
    """A ground-only species (e.g. one with no flight rate) needs no profile mass: ground is placed
    by location, not by profile."""
    p = _perf_with_ground()
    p["segments"][("AAA", "BBB")]["ground"]["dep"]["species_kg"]["HC"] = 0.5
    out = g.grid_network(_grid(), p, lambda o, d, s: _toy_profile(), COORDS, check=False)
    assert out.fields["HC"]["GND"][0, 0, 0] == pytest.approx(0.5)


def test_negative_or_nonfinite_ground_mass_rejected():
    for bad in (-1.0, float("nan")):
        p = _perf_with_ground()
        p["segments"][("AAA", "BBB")]["ground"]["dep"]["species_kg"]["NOx"] = bad
        with pytest.raises(ValueError):
            g.grid_network(_grid(), p, lambda o, d, s: _toy_profile(), COORDS)


def test_npz_round_trip_keeps_the_ground_phase(tmp_path):
    out = _run()
    p = tmp_path / "f.npz"
    out.to_npz(p)
    back = g.GriddedEmissions.from_npz(p)
    assert np.array_equal(back.fields["NOx"]["GND"], out.fields["NOx"]["GND"])
