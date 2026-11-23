"""
Build data/payload-range/openap_fuel_grid.json (NW-33, ADR 0009).

For every OpenAP model the pipeline can use (fleet.BTS_TO_OPENAP values and
fleet.FALLBACK_OPENAP values) evaluate the SAME per-flight OpenAP trajectory/fuel
model that the pipeline uses (openap_perf.flight_fuel_nox) on a grid of
(stage length, aircraft mass / MTOW), and store the fuel burned together with the
model's MTOW/OEW/MFC/MLW/cruise Mach.  payload_range.RangeModel interpolates this
table, so there are no Breguet constants to fit: the table IS the calibration.
Also stores a validation block: interpolation error against direct OpenAP
evaluations at off-grid points.

    cd project/src && ../.venv/bin/python ../scripts/build_payload_range_table.py [--workers 4]
"""
from __future__ import annotations

import argparse
import importlib.metadata
import json
import pathlib
import statistics
import sys
import warnings
from concurrent.futures import ProcessPoolExecutor

SRC = pathlib.Path(__file__).resolve().parent.parent / "src"
sys.path.insert(0, str(SRC))

OUT = pathlib.Path(__file__).resolve().parent.parent.parent / "data" / "payload-range" / "openap_fuel_grid.json"
R_GRID = [100, 200, 300, 500, 750, 1000, 1500, 2000, 3000, 4000, 5000, 6000, 7000, 8500]
MF_GRID = [0.45, 0.55, 0.65, 0.75, 0.85, 0.95, 1.0]
R_VALID = [250, 650, 1250, 2750, 4500, 6500]
MF_VALID = [0.5, 0.6, 0.7, 0.8, 0.9]


def _eval(task):
    model, R, mf = task
    warnings.simplefilter("ignore")
    import openap_perf
    try:
        return task, float(openap_perf.flight_fuel_nox(model, R, mf)["fuel_kg"])
    except Exception:
        return task, None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    warnings.simplefilter("ignore")
    import fleet
    from openap import prop
    import openap

    models = sorted({v for v in fleet.BTS_TO_OPENAP.values() if v} | set(fleet.FALLBACK_OPENAP.values()))
    tasks = [(m, R, mf) for m in models for R in R_GRID for mf in MF_GRID]
    tasks_v = [(m, R, mf) for m in models for R in R_VALID for mf in MF_VALID]
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        res = dict(ex.map(_eval, tasks, chunksize=16))
        resv = dict(ex.map(_eval, tasks_v, chunksize=16))

    out_models = {}
    for m in models:
        p = prop.aircraft(m, use_synonym=True)
        lim = p.get("limits", {})
        fuel = [[res[(m, R, mf)] for mf in MF_GRID] for R in R_GRID]
        if any(v is None for row in fuel for v in row):
            raise SystemExit(f"OpenAP failed for {m}: {[(R, mf) for R in R_GRID for mf in MF_GRID if res[(m, R, mf)] is None][:5]}")
        out_models[m] = {
            "mtow_kg": float(lim.get("MTOW", p["mtow"])),
            "oew_kg": float(lim.get("OEW", p["oew"])),
            "mfc_kg": float(lim.get("MFC", p["mfc"])),
            "mlw_kg": float(lim.get("MLW", p.get("mlw", lim.get("MTOW", p["mtow"])))),
            "cruise_mach": float(p["cruise"]["mach"]),
            "nameplate_cruise_range_km": p["cruise"].get("range"),
            "pax_max": p.get("pax", {}).get("max"),
            "fuel_kg": fuel,
        }

    # interpolation validation
    import payload_range
    table = {"R_nm": R_GRID, "mass_fraction": MF_GRID, "models": out_models}
    rm = payload_range.RangeModel(table, payload_range.RangeParams())
    errs = {}
    for m in models:
        e = []
        for R in R_VALID:
            for mf in MF_VALID:
                direct = resv[(m, R, mf)]
                if direct is None or direct <= 0:
                    continue
                e.append(abs(rm.trip_fuel_kg(m, R, mf) / direct - 1.0))
        errs[m] = {"max": max(e), "median": statistics.median(e)}
    all_max = max(v["max"] for v in errs.values())
    all_med = statistics.median(v["median"] for v in errs.values())

    doc = {
        "description": "OpenAP per-flight fuel (kg) from openap_perf.flight_fuel_nox on an (R_nm, mass/MTOW) grid; see data/payload-range/README.md",
        "openap_version": importlib.metadata.version("openap"),
        **table,
        "interpolation_validation": {
            "off_grid_R_nm": R_VALID, "off_grid_mass_fraction": MF_VALID,
            "per_model_relative_error": errs,
            "max_relative_error_all_models": all_max,
            "median_of_model_median_errors": all_med,
        },
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    print(f"wrote {OUT}  models={len(models)} max_interp_err={all_max:.4f} median={all_med:.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
