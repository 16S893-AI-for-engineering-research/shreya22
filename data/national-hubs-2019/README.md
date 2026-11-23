# National hub set: 2019 US carrier hubs (NW-54, ADR 0010)

`hubs_2019.csv` is the hub list for the national hub-and-spoke scenario
(`docs/adr/0010-national-hubs-2019-carrier-hubs-nearest-single.md`). Order of
rows = hub-list order, which breaks exact nearest-hub and detour ties; it is
alphabetical by IATA code so the tie-break is deterministic and arbitrary.
`sources.csv` holds, for each `source_id`, the document, identifier, URL and
the quoted passage. Columns of `hubs_2019.csv`: `iata`, `airport`, `carriers`
(`;`-separated carriers whose 2019 filings or cited source name it as a hub),
`source_tier`, `source_ids`.

## Rule used to pick hubs

An airport is a hub if a US carrier's own FY2019 annual report (Form 10-K,
filed Feb 2020, so it describes the network at 31 Dec 2019) names it as a hub.
That is 25 of the 26 airports. Anchorage (ANC) is the one exception: it is on
the English Wikipedia infobox for Alaska Airlines (revision of 30 Dec 2019,
citing an Alaska newsroom page), not in the 10-K, and is flagged
`source_tier=secondary`. Drop it by deleting the row to test the effect.
10-Ks name cities, not airports; the city to airport step is explicit in
`sources.csv` (New York = JFK and LGA, Washington = DCA, Chicago = ORD).

Not hubs, on purpose (ADR 0010: size alone does not make a hub):

- Southwest says it "principally provides point-to-point service". JetBlue
  calls its six airports "focus cities". Spirit, Allegiant, Frontier and Sun
  Country run no hubs. Their big airports (LAS, MCO, FLL, BWI, SAN, TPA, AUS,
  BNA, STL ...) are therefore not hubs.
- Regional carriers (SkyWest, Republic, Endeavor ...) fly feeder service for
  the mainline hubs above and have no hubs of their own for this purpose.
- Foreign airports (London Heathrow) are outside the domestic scope.

## Caveats

- Guam (GUM) and Honolulu / Kahului are included because the carriers call
  them hubs. They are far from the contiguous US, so under nearest-hub
  assignment they mostly pull Pacific airports and nothing else.
- The list is the union over carriers. Real hub-and-spoke networks are per
  carrier; the scenario here is a single idealised network (ADR 0010).
- The filings describe the network at 31 Dec 2019; this list is used for the
  Q1 2019 run too. Hub changes between January and December 2019 were not
  checked against the Q1 10-Qs.
