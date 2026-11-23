"""
Standard GEOS-Chem grids, used ONLY as test fixtures for src/gridding.py (NW-42).

These are NOT "the adjoint grid".  The adjoint grid/domain/vertical levels are
undocumented until NW-41 is resolved; gridding.py is parameterised by GridDef
and must be re-pointed at the real definition then.

Horizontal
    4x5     46 lat x 72 lon.  lon edges -182.5 + 5 k (centres on -180, 0, ...);
            lat edges -90, -88, -84, ..., 84, 88, 90 (half-size polar cells).
    2x2.5   91 lat x 144 lon.  lon edges -181.25 + 2.5 k;
            lat edges -90, -89, -87, ..., 87, 89, 90.
Vertical
    GEOS-5 / MERRA-2 / GEOS-FP 72-level hybrid sigma-pressure: 73 edges
    p_edge = Ap + Bp * Psurf with Psurf = 1013.25 hPa (fixed, fixture only).
    The 47-level reduced grid is the lowest 47 levels (48 edges).
    Ap [hPa], Bp [-] are the published GEOS-5 72-level tables, as copied from
    the AEIC post-processor Reference/GEOS5Pressure.npz.
"""
import numpy as np

AP72 = [0.0, 0.04804826, 6.593752, 13.1348, 19.61311, 26.09201, 32.57081, 38.98201, 45.33901, 51.69611, 58.05321, 64.36264, 70.62198, 78.83422, 89.09992, 99.36521, 109.1817, 118.9586, 128.6959, 142.91, 156.26, 169.609, 181.619, 193.097, 203.259, 212.15, 218.776, 223.898, 224.363, 216.865, 201.192, 176.93, 150.393, 127.837, 108.663, 92.36572, 78.51231, 66.60341, 56.38791, 47.64391, 40.17541, 33.81001, 28.36781, 23.73041, 19.7916, 16.4571, 13.6434, 11.2769, 9.292942, 7.619842, 6.216801, 5.046801, 4.076571, 3.276431, 2.620211, 2.08497, 1.65079, 1.30051, 1.01944, 0.7951341, 0.6167791, 0.4758061, 0.3650411, 0.2785261, 0.211349, 0.159495, 0.119703, 0.08934502, 0.06600001, 0.04758501, 0.0327, 0.02, 0.01]
BP72 = [1.0, 0.984952, 0.963406, 0.941865, 0.920387, 0.898908, 0.877429, 0.856018, 0.8346609, 0.8133039, 0.7919469, 0.7706375, 0.7493782, 0.721166, 0.6858999, 0.6506349, 0.6158184, 0.5810415, 0.5463042, 0.4945902, 0.4437402, 0.3928911, 0.3433811, 0.2944031, 0.2467411, 0.2003501, 0.1562241, 0.1136021, 0.06372006, 0.02801004, 0.006960025, 8.175413e-09] + [0.0] * 41

PSURF_HPA = 1013.25


def p_edges_72(nlev: int = 72):
    ap, bp = np.array(AP72), np.array(BP72)
    return tuple((ap + bp * PSURF_HPA)[: nlev + 1])


def lon_lat_4x5():
    lon = tuple(-182.5 + 5.0 * np.arange(73))
    lat = tuple(np.concatenate([[-90.0], np.arange(-88.0, 88.1, 4.0), [90.0]]))
    return lon, lat


def lon_lat_2x25():
    lon = tuple(-181.25 + 2.5 * np.arange(145))
    lat = tuple(np.concatenate([[-90.0], np.arange(-89.0, 89.1, 2.0), [90.0]]))
    return lon, lat
