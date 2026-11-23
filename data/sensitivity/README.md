# Sensitivity tables (NW-46)

Outputs of `project/scripts/run_sensitivity.py` (harness: `project/src/sensitivity.py`). Each directory has
`sensitivity_table.{md,csv,json}` and `MODEL.txt`. The JSON also holds the full per-run configuration
(input sha256, hubs, rules, perf transforms) and per-run completeness diagnostics.

- `part1-region/`: BOS, DEN, DTW, MSP, ORD, SFO; hubs ORD, DEN; baseline 2019 Q1; quarter axis Q1-Q4 + annual;
  hub-set axis = all 21 one- and two-hub subsets of the region.
- `national-q1/`: all US domestic airports, 2019 Q1, **placeholder hubs** (NW-34 undecided; same list as the NW-36
  scaling run) and hub-set levels = top 3/5/10/15/20 airports by Q1 demand. Not a result: hubs are not decided.

Reproduce (repo root, BTS cache in `data/bts-cache/`; ~2 min each with warm cache, ~5 min cold):

    PYTHONPATH=project/src uv run --directory project -p 3.11 python scripts/run_sensitivity.py \
      --scope part1 --cache "$PWD/data/bts-cache" --out "$PWD/data/sensitivity/part1-region" --workers 8
    PYTHONPATH=project/src uv run --directory project -p 3.11 python scripts/run_sensitivity.py \
      --scope national --cache "$PWD/data/bts-cache" --out "$PWD/data/sensitivity/national-q1" --workers 8

The part1 run was repeated and its outputs are byte-identical.

## Read this before using a number

- **Pending, not computed:** exposure and mortality (NW-43 / NW-44) and the ADR 0007 P2P range-feasibility rule
  (NW-32 / NW-33). They are declared in the table (`Pending` section) and plug in as a `Metric` / `RunConfig`
  (see the module docstring). Acceptance criteria 1 and 2 of NW-46 are therefore only met for fuel and NOx so far.
- The comparison is **one-at-a-time**; levels are declared ranges, not distributions.
- **Completeness:** fuel on segments absent from the T-100 mix is not computed. Every row carries the share of
  passengers on such segments per structure. In `national-q1/` the baseline has 4.5% (P2P) and 9.8% (hub-and-spoke)
  of passengers on absent segments, so the national hub-vs-P2P difference is not like-for-like; and the
  `p2p_rule = all` level puts 14.3% of P2P passengers on segments no airline flew.
- The T-2 gap is not purely an OpenAP bias (T-2 includes taxi/APU and non-revenue flying); +8/+11.5/+15% is a
  declared range taken from the task text.
- The `+1` baseline sign (hub-and-spoke burns more fuel and NOx than P2P) is a property of this prototype with
  fluid flight counts; it is not a finding.
