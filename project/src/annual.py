"""
annual.py — per-quarter pipeline runs and an annual aggregate (NW-39).

Why per quarter
---------------
Air-quality response depends on season, and DB1B is published quarterly, so
the pipeline is run once per calendar quarter and the annual figure is built
from the four quarterly runs:

* quarter q uses DB1B Market quarter q (demand, x10 sample scale in db1b.py)
  and T-100 months 3q-2..3q (observed segments + fleet mix), so seasonal
  schedules enter through the fleet mix as well as through demand;
* additive metrics (passengers, passenger_legs, flights, fuel_kg, nox_kg)
  are summed over quarters;
* the hub/P2P ratio is recomputed from the annual sums (never a mean of
  quarterly ratios);
* unmapped_share / missing_segment_count are NOT additive: the annual block
  reports the worst (max) quarter, labelled as such.

Nothing here changes the model: it only calls db1b.read_market and
pipeline.run_pipeline.  All four quarters are required; a missing input is an
error and nothing is written (no silent three-quarter "annual").

Outputs (out_dir; deterministic, no absolute paths, no timestamps)
------------------------------------------------------------------
annual_totals.json   quarters{1..4}{p2p,hub_spoke}, annual{p2p,hub_spoke,
                     hub_over_p2p_ratio, ...}
annual_totals.csv    long form: period, structure, metric, value
demand_totals.csv    quarter, od_pairs, passengers  (+ an 'annual' row)
manifest.json        inputs (name + sha256) per quarter, parameters, outputs
MODEL.txt            what the annual aggregation does and does not do
quarters/Q{q}/       the unchanged per-quarter pipeline outputs + demand CSV
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import pathlib
import shutil
import sys
import tempfile
from typing import Callable, Dict, Iterable, List, Optional

import db1b
import pipeline

QUARTER_MONTHS = {1: (1, 2, 3), 2: (4, 5, 6), 3: (7, 8, 9), 4: (10, 11, 12)}
ADDITIVE_METRICS = ("passengers", "passenger_legs", "flights", "fuel_kg", "nox_kg")
_STRUCTURES = ("p2p", "hub_spoke")

_MODEL_TEXT = """\
ANNUAL AGGREGATION — annual.py NW-39
====================================
Each calendar quarter is run through pipeline.run_pipeline with that quarter's
DB1B Market demand (x10 for the 10% ticket sample, applied once in db1b.py) and
that quarter's three T-100 months.  The annual figure is the SUM of the four
quarterly values for passengers, passenger_legs, flights, fuel_kg and nox_kg;
hub_over_p2p_ratio is annual hub_spoke / annual p2p.

Not modelled / caveats
----------------------
* Everything in pipeline.py's MODEL.txt still applies (placeholder-grade
  prototype; no exposure or health metric; fluid flight counts).
* A quarter is the finest seasonal resolution of DB1B.  Monthly structure inside
  a quarter enters only through the T-100 fleet mix.
* Hubs and the P2P rule are the SAME for all quarters (pending decisions are not
  taken here); only demand and fleet mix vary by quarter.
* unmapped_share and missing_segment_count are not additive; annual reports the
  maximum over quarters, not an average.
* These are outputs of a modelled prototype, not research findings.
"""


# ── inputs ──────────────────────────────────────────────────────────────────

def t100_paths_for_quarter(cache_dir, year: int, quarter: int) -> List[pathlib.Path]:
    """T-100 monthly files for *quarter*; FileNotFoundError names any missing one."""
    cache = pathlib.Path(cache_dir)
    paths = [cache / f"t100_{year}_{m:02d}.csv" for m in QUARTER_MONTHS[quarter]]
    for p in paths:
        if not p.exists():
            raise FileNotFoundError(f"missing T-100 input {p.name} (quarter {quarter})")
    return paths


def db1b_path_for_quarter(cache_dir, year: int, quarter: int) -> pathlib.Path:
    p = pathlib.Path(cache_dir) / f"DB1BMarket_{year}_{quarter}.zip"
    if not p.exists():
        raise FileNotFoundError(f"missing DB1B input {p.name} (quarter {quarter})")
    return p


# ── aggregation (pure) ──────────────────────────────────────────────────────

def _check_finite(q: int, struct: str, vals: Dict) -> None:
    for k, v in vals.items():
        if isinstance(v, (int, float)) and not math.isfinite(v):
            raise ValueError(f"quarter {q} {struct}.{k} is not finite: {v!r}")


def aggregate_quarters(quarter_totals: Dict[int, Dict], *, require_all: bool = True) -> Dict:
    """Aggregate per-quarter pipeline totals into an annual block.

    *quarter_totals* maps quarter -> {"p2p": {...}, "hub_spoke": {...}} as in
    pipeline_totals.json.  Returns {"p2p", "hub_spoke", "hub_over_p2p_ratio",
    "quarters_included"}.  Raises ValueError unless all four quarters are
    present (override with require_all=False for tests/partial reports) or if
    any value is non-finite.  Ratio is None where the P2P denominator is 0.
    """
    qs = sorted(quarter_totals)
    if require_all and qs != [1, 2, 3, 4]:
        raise ValueError(f"annual aggregate needs all four quarters, got {qs}")
    out: Dict = {}
    for s in _STRUCTURES:
        agg: Dict = {}
        for q in qs:
            _check_finite(q, s, quarter_totals[q][s])
        for m in ADDITIVE_METRICS:
            agg[m] = math.fsum(quarter_totals[q][s][m] for q in qs)
        agg["unmapped_share_max_quarter"] = max(quarter_totals[q][s]["unmapped_share"] for q in qs)
        agg["missing_segment_count_max_quarter"] = max(
            quarter_totals[q][s]["missing_segment_count"] for q in qs)
        out[s] = agg
    out["hub_over_p2p_ratio"] = {
        m: (out["hub_spoke"][m] / out["p2p"][m] if out["p2p"][m] != 0.0 else None)
        for m in ADDITIVE_METRICS
    }
    out["quarters_included"] = qs
    return out


# ── runner ──────────────────────────────────────────────────────────────────

def _sha(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _dump(obj) -> bytes:
    return json.dumps(obj, indent=2, sort_keys=False).encode("utf-8")


def run_annual(
    *,
    year: int,
    region: Iterable[str],
    hubs: List[str],
    cache_dir,
    out_dir,
    perf_fn: Callable,
    p2p_rule: str = "observed",
    hub_assign: str = "nearest",
    unmapped_treatment: str = "size_class",
) -> int:
    """Run the pipeline for each quarter of *year* and write the annual report.

    Returns 0 on success; non-zero (and writes NOTHING to out_dir) if any input
    is missing or any quarterly run fails.
    """
    cache = pathlib.Path(cache_dir)
    out = pathlib.Path(out_dir)
    region_set = {r.strip().upper() for r in region}
    hub_codes = [h.strip().upper() for h in hubs]

    # 1. all inputs must exist before any work is done
    try:
        inputs = {q: (db1b_path_for_quarter(cache, year, q), t100_paths_for_quarter(cache, year, q))
                  for q in (1, 2, 3, 4)}
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    tmp = pathlib.Path(tempfile.mkdtemp(prefix="annual_"))
    try:
        qtotals: Dict[int, Dict] = {}
        demand_rows = []
        qmanifest: Dict[str, Dict] = {}
        for q in (1, 2, 3, 4):
            zpath, tpaths = inputs[q]
            od = db1b.read_market(zpath, region_set)
            qdir = tmp / "quarters" / f"Q{q}"
            qdir.mkdir(parents=True)
            demand_csv = qdir / f"demand_region_{year}Q{q}.csv"
            db1b.write_demand_csv(od, demand_csv)
            rc = pipeline.run_pipeline(
                demand_path=str(demand_csv), hubs=hub_codes,
                t100_paths=[str(p) for p in tpaths], out_dir=str(qdir),
                perf_fn=perf_fn, p2p_rule=p2p_rule, hub_assign=hub_assign,
                unmapped_treatment=unmapped_treatment)
            if rc != 0:
                print(f"ERROR: pipeline failed for {year} Q{q} (rc={rc})", file=sys.stderr)
                return rc
            qtotals[q] = json.loads((qdir / "pipeline_totals.json").read_text())
            total = math.fsum(r.passengers for r in od)
            demand_rows.append((str(q), len(od), total))
            qmanifest[str(q)] = {
                "db1b": {"path": zpath.name, "sha256": _sha(zpath)},
                "t100": [{"path": p.name, "sha256": _sha(p)} for p in tpaths],
                "demand_csv": {"path": demand_csv.name, "sha256": _sha(demand_csv)},
            }

        agg = aggregate_quarters(qtotals)
        ann_demand = math.fsum(r[2] for r in demand_rows)

        totals = {
            "year": year, "p2p_rule": p2p_rule, "hub_assign": hub_assign,
            "hubs": hub_codes, "region": sorted(region_set),
            "quarters": {str(q): {s: qtotals[q][s] for s in _STRUCTURES} for q in (1, 2, 3, 4)},
            "annual": agg,
        }
        (tmp / "annual_totals.json").write_bytes(_dump(totals))

        lines = ["period,structure,metric,value\n"]
        for q in (1, 2, 3, 4):
            for s in _STRUCTURES:
                for m in ADDITIVE_METRICS:
                    lines.append(f"Q{q},{s},{m},{qtotals[q][s][m]!r}\n")
        for s in _STRUCTURES:
            for m in ADDITIVE_METRICS:
                lines.append(f"annual,{s},{m},{agg[s][m]!r}\n")
        (tmp / "annual_totals.csv").write_text("".join(lines), encoding="utf-8")

        dl = ["quarter,od_pairs,passengers\n"]
        dl += [f"{q},{n},{p!r}\n" for q, n, p in demand_rows]
        dl.append(f"annual,,{ann_demand!r}\n")
        (tmp / "demand_totals.csv").write_text("".join(dl), encoding="utf-8")
        (tmp / "MODEL.txt").write_text(_MODEL_TEXT, encoding="utf-8")

        outputs = {n: {"sha256": _sha(tmp / n)}
                   for n in ("annual_totals.json", "annual_totals.csv", "demand_totals.csv", "MODEL.txt")}
        manifest = {
            "year": year, "region": sorted(region_set), "hubs": hub_codes,
            "p2p_rule": p2p_rule, "hub_assign": hub_assign,
            "quarters": qmanifest, "outputs": outputs,
        }
        (tmp / "manifest.json").write_bytes(_dump(manifest))

        out.mkdir(parents=True, exist_ok=True)
        for item in sorted(tmp.iterdir()):
            dest = out / item.name
            if dest.exists():
                shutil.rmtree(dest) if dest.is_dir() else dest.unlink()
            shutil.move(str(item), str(dest))
        return 0
    except Exception as exc:  # report, leave out_dir untouched
        print(f"ERROR: annual run failed: {exc}", file=sys.stderr)
        return 2
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
