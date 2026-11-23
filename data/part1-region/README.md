# Part 1 region run (BOS, DEN, DTW, MSP, ORD, SFO; 2019 Q1)

Outputs of `cli pipeline` (see `project/src/pipeline.py`), copied unchanged from two runs:

- `hub-ORD/`: hub ORD only.
- `hubs-ORD-DEN-nearest/`: hubs ORD and DEN, each airport assigned to its nearest hub.

NW-37 adds two runs of the hub-ORD case that differ only in how aircraft with no OpenAP model are treated
(`--unmapped-treatment`, see `project/src/fleet.py` `FALLBACK_OPENAP` and each run's `MODEL.txt`):

- `hub-ORD-fleet-size_class/`: default. Departures of codes mapped to None use a size-class fallback model.
- `hub-ORD-fleet-exclude/`: the earlier behaviour (zero fuel for those departures). Its totals are identical to `hub-ORD/`.

Each carries `by_class` (exact / proxy / fallback / unmapped flights, fuel, NOx and shares) in `pipeline_totals.json`
and a per-code `fleet_mapping.csv`. National Q1-2019 class shares: `../fleet-fallback/national_q1_2019_class_shares.json`
(from `project/scripts/national_fleet_share.py`). The fallback is a flagged modelling choice, not an accepted ADR.

Reproduce (from `project/src`, with the BTS cache in `data/bts-cache/`):

    ../.venv/bin/python -m cli pipeline --demand ../../data/bts-cache/demand_region_2019Q1.csv \
      --hubs ORD,DEN --t100 ../../data/bts-cache/t100_2019_0{1,2,3}.csv --out DIR --hub-assign nearest

Input hashes are in each `manifest.json`. These are outputs of a modelled prototype, not findings:
the project's comparison metric is population-weighted exposure (ADR 0003), which is not computed.
