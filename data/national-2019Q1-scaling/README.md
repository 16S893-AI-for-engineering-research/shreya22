# National scaling evidence (NW-36)

Scaling/performance evidence only. These are NOT results: the hub set for the
national run is undecided (see the hub-set decision task), so the pipeline
outputs from the scaling runs used a **placeholder** hub list
(ATL,ORD,DFW,DEN,CLT,LAX,PHX,IAH,SEA,EWR) and are deliberately not committed.

- `db1b_national_summary.json`: ledger from
  `python -m db1b --region ALL` on `DB1BMarket_2019_1.zip`
  (sha256 `6aa2bccd...cf08b9d5` in `data/bts-manifest.json`).
  6,508,753 rows; 13,349,402 raw passengers; all rows domestic, none with
  Origin == Destination; x10 sample scale -> 133,494,020 estimated passengers
  over 65,642 directional OD pairs.
- Independent totals: awk (`NR>1{p+=$34}`) on the extracted CSV gives
  13,349,402 passengers and 6,508,753 rows; a pandas chunked sum gives the
  same. `tests/test_db1b.py::test_real_data_q1_2019_national_total_reconciles_independently`
  asserts this.
- Demand CSV (not committed; git-ignored cache):
  `data/bts-cache/demand_national_2019Q1.csv`.

Excluded because no airport coordinates in `project/data/airports.csv`
(counted in `coverage.json`, never silently dropped): 888 OD pairs,
2,013,620 passengers (1.51 % of national demand), from three codes:

| Code | OD pairs | Passengers | Likely cause (from T-100 / OurAirports, not yet fixed) |
|---|---|---|---|
| PBI | 552 | 1,979,340 | West Palm Beach (Palm Beach Intl): OurAirports now lists its IATA code as `DJT`, so the 2026 snapshot has no `PBI` |
| ISN | 337 | 34,350 | T-100 shows ISN flying to DIK and MOT, i.e. Sloulin Field, Williston ND; OurAirports marks it closed (replaced by XWA in Oct 2019) |
| SSB | 1 | 10 | not in T-100; OurAirports lists `SSB` only for a seaplane base (VI32) |

PBI is a material gap (1.5 % of demand, a top-50 airport) and is fixable by a
coordinate alias (outside this task: `distance.py` / `airports.csv` also feed
the committed region manifests). See the NW-36 notes.

## Update (NW-50): the three codes above are now resolved

`project/scripts/build_airports.py` now resolves every code in DB1B 2019 Q1-Q4
and T-100 2019 (12 months) through documented tiers (exact IATA, then
K-ident / FAA local code, then OurAirports `keywords`), with each alias gated on
BTS's own T-100 DISTANCE. No coordinates are hand-typed; every alias is recorded
in `project/data/airports_meta.json` (`resolved_aliases`, `rejected_aliases`).

| Code | Resolved to | Method |
|---|---|---|
| PBI | KPBI (OurAirports `iata_code` now DJT; PBI only in `keywords`) | ident K+code |
| ISN | US-11527 Sloulin Field (closed record; keyword ISN) | keyword_closed |
| SSB | VI32 Christiansted Harbor Seaplane Base (exact IATA) | iata (was missed only because the old universe was T-100 Q1) |

Re-running the national pipeline (placeholder hubs, as above) gives
`coverage.json -> coordinates`: 65,642 of 65,642 OD pairs and all 133,494,020
passengers kept, `airports_without_coordinates: []`.
Remaining unresolved T-100 2019 codes (123, all FAA-style identifiers with no
OurAirports record, a rejected alias, or the ambiguous DTT) carry 0.005 % of
T-100 endpoint passengers and none appears in DB1B.
