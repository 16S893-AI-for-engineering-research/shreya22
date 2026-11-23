# Part 1 region, full-year 2019 (per quarter + annual aggregate)

Outputs of `cli annual` (see `project/src/annual.py`): the same configuration as
`../part1-region/hubs-ORD-DEN-nearest/` (region BOS, DEN, DTW, MSP, ORD, SFO; hubs ORD and DEN;
nearest-hub assignment; P2P rule `observed`), run once per 2019 quarter with that quarter's DB1B
Market demand and that quarter's three T-100 months, then summed.

Reproduce (from the repo root, with the BTS cache in `data/bts-cache/`, hashes in `data/bts-manifest.json`):

    PYTHONPATH=project/src uv run --directory project -p 3.11 python -m cli annual \
      --cache "$PWD/data/bts-cache" --region BOS,DEN,DTW,MSP,ORD,SFO --hubs ORD,DEN \
      --out "$PWD/data/part1-region-annual" --year 2019

- `demand_totals.csv`: per-quarter and annual demand (DB1B 10% sample x10).
- `annual_totals.json` / `.csv`: per-quarter and annual totals, hub/P2P ratios of the annual sums.
- `quarters/Q{1..4}/`: unchanged per-quarter pipeline outputs. `quarters/Q1/` is byte-identical to
  the committed Part 1 run (`../part1-region/hubs-ORD-DEN-nearest/`).
- `manifest.json`: sha256 of every input (also in `data/bts-manifest.json`) and output.

These are outputs of a modelled prototype, not findings: the project's comparison metric is
population-weighted exposure (ADR 0003), which is not computed here.
