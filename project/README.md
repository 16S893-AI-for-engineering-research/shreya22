Project pipeline — hub-and-spoke vs point-to-point

What this adds
- A tiny OD-demand fixture (project/tests/fixtures/tiny_demand.csv)
- Minimal scaffolding functions in project/src/networks.py
- One pytest: project/tests/test_passenger_conservation.py
- A CI workflow to run the test on every push

Concept
- Demand is defined as passengers per origin–destination (OD) pair.
- Two network mappings:
  - Point-to-point: each OD maps to a single direct route [O, D].
  - Hub-and-spoke: each OD maps to a path through hubs (placeholder rule),
    preserving total passengers at the path-flow level.
- The test enforces passenger conservation: the sum of route-passenger flows
  equals the sum of OD passengers.

Tolerance rationale (from the test docstring)
- Total-sum check uses ±1 passenger (abs_tol=1.0) for robustness with floating-point and weighted counts.
- Per-OD re-aggregation uses a tight tolerance (abs=1e-9, rel=1e-12) to catch subtle redistribution bugs.

What this test does not check (by design)
- Correct per-OD routing semantics beyond split summation.
- Connectivity/capacity, aircraft assignments, or schedule feasibility.
- Passenger-legs (they legitimately exceed passenger counts with connections).

Run locally

- With uv (preferred):
  - uv run --directory project -p 3.11 pytest -q
- With plain pytest:
  - python -m pytest project -q


National run (all US domestic airports, NW-36)

Build the national OD matrix from the cached DB1B zip (about 20 s, 55 MB RSS) and
the reconciliation ledger, then run both structures:

    cd project/src
    ../.venv/bin/python -m db1b --market ../../data/bts-cache/DB1BMarket_2019_1.zip \
        --region ALL --out ../../data/bts-cache/demand_national_2019Q1.csv --summary demand_national_summary.json
    ../.venv/bin/python -m cli pipeline --demand ../../data/bts-cache/demand_national_2019Q1.csv \
        --hubs <HUBS> --t100 ../../data/bts-cache/t100_2019_0{1,2,3}.csv --out DIR \
        --workers 4 --perf-cache ../../data/bts-cache/openap_perf_cache.json
    ../.venv/bin/python ../scripts/check_national_run.py --demand ../../data/bts-cache/demand_national_2019Q1.csv \
        --hubs <HUBS> --out DIR --db1b-summary demand_national_summary.json

The hub set is NOT decided (pending the hub-set decision task); any hub list works.
Nothing is dropped silently: `coverage.json` (also summarised in `manifest.json`)
lists airports without coordinates (their OD pairs/passengers are excluded and
counted), T-100 segments with zero/NaN load factor (removed from the mix, so
they are not "observed" nonstops), demand airports with no fleet data, and the
share of passenger-legs on segments absent from the mix.

Runtime/memory budget (10-core, 16 GB laptop, national Q1 2019, 64,754 routable
OD pairs): demand build 20 s; pipeline cold with real OpenAP 53 s serial or
about 20 s with `--workers 4`; about 4 s with a warm `--perf-cache`; peak RSS of
the main process about 0.3 GB. Stated budget: 120 s wall and 1 GiB RSS
(`tests/test_scaling.py::test_national_pipeline_within_budget_and_invariants`
enforces it for everything except OpenAP).
