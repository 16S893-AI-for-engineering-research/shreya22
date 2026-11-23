# Population data (NW-43)

Open gridded population for the exposure step: WorldPop 1 km, US, 2019,
CC-BY-4.0 (primary: UN-adjusted file; non-adjusted kept as a sensitivity
alternative). Hashes, licence, DOI and citation: `population-manifest.json`.
Files live in the git-ignored cache `data/bts-cache/population/`; re-create with
`cd project && PYTHONPATH=src python -m population` (add-only; verify with
`bts_fetch.verify_manifest`).

GPWv4 was not used: SEDAC downloads need a NASA Earthdata login. Coverage is
US-only, so population in Canada/Mexico is not counted (flagged assumption).
