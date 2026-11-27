# Interim proxy results page: figures and tables (NW-64)

Outputs of `project/scripts/run_results.py`, which builds `project-results.html`. **Everything air-quality here is the ADR 0013 interim
proxy** (near-ground emissions x WorldPop population within R km of the airport; R = 25 km unless stated). It is not exposure and not
health burden. Fuel and proxy are on separate axes; no exchange rate. Headline = observed gauge (ADR 0015 update); the responsive gauge is
a labelled sensitivity. Model outputs, not findings.

The script reads only committed files (list and sha256 of each in `inputs.json`): `data/national-2019q1` (observed run),
`data/market`, `data/conditions`, `data/hybrid`, `data/sensitivity/national-q1-v2`, `data/world-outline.path.txt`. It re-runs no pipeline.

| file | content |
|---|---|
| `fig-totals.{svg,png}` | network totals by structure (fuel, NOx mass, NOx proxy; proxy ratio by species) |
| `fig-heatmap-{observed,responsive}.{svg,png}` | HS/P2P ratio of fuel and NOx proxy by stage length x demand/day (NW-61 figure function) |
| `fig-tradeoff.{svg,png}` | fuel against NOx proxy, all hybrid runs (NW-62 figure function) |
| `fig-airport-map.{svg,png}` | per-airport NOx proxy change, HS minus P2P, contiguous US |
| `fig-sensitivity.{svg,png}` | sign survival across the NW-46 sensitivity axes |
| `totals.csv`, `species_ratio.csv`, `airport_changes.csv`, `heatmap_data.csv`, `tradeoff_points.csv`, `sensitivity_grid_*.csv` | the numbers plotted and tabulated |
| `inputs.json` | sha256 of every committed file read |

## Regenerate (e.g. after NW-63 changes `data/conditions` or `data/hybrid`)

    source .tools/env.sh
    uv run --directory project -p 3.11 python scripts/run_results.py            # rewrites figures, CSVs, inputs.json, generated page blocks
    uv run --directory project -p 3.11 python scripts/run_results.py --check    # writes nothing; exit 1 if committed outputs are stale

Text outside the `<!-- BEGIN:name --> ... <!-- END:name -->` markers of the page is never touched. The NW-63 spot of the limitations
section (`#band-edge-outcome`) holds an author placeholder to be replaced when NW-63 merges.

## Tests

`project/tests/test_results_data.py` (tables recomputed from raw committed files, cross-file consistency), `test_results_figs.py` (plotted bar
heights, map offsets, marker areas, labels, grid cells equal the data; byte determinism; projection against `data/routes.json`),
`test_results_page.py` (splice, wording, committed outputs up to date, page numbers equal the data, limitations list, no author voice).
The heatmap and trade-off figure functions have their truth tests in `test_conditions.py` and `test_hybrid_report.py`.
Byte identity is promised only within the locked environment (same matplotlib, Pillow, freetype).

Map: Natural Earth I projection with the constants of `js/trip-tool-geo.js`; outline `data/world-outline.path.txt`. Population: WorldPop
unconstrained 1 km 2019 USA UN-adjusted, CC-BY-4.0 (ADR 0013). Contains only US population, so Alaska, Hawaii and territories outside the
map window (24-50 N, 125-66 W) are listed in tables but not drawn.
