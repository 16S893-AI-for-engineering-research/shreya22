"""
run_results.py (NW-64): the interim proxy results page - figures, tables and the generated blocks of project-results.html.

    uv run --directory project -p 3.11 python scripts/run_results.py [--out ../data/results] [--page ../project-results.html] [--check]

Reads ONLY committed data directories (no BTS cache, no pipeline rerun): data/national-2019q1, data/market, data/conditions,
data/hybrid, data/sensitivity/national-q1-v2, data/world-outline.path.txt.  Rerun it whenever one of them changes (e.g. after the
band-edge investigation NW-63 changes data/conditions or data/hybrid): figures, CSVs, inputs.json (sha256 of every file read) and the
generated blocks of the page are rewritten; text outside the generated blocks is never touched.  ``--check`` writes nothing and exits 1
when the committed outputs differ from what this run would write.

PROXY = ADR 0013 interim proxy (near-ground kg x persons within R km of the airports).  Not exposure, not health burden.
Headline = observed gauge (ADR 0015 update); the responsive gauge appears only as labelled sensitivity.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import struct
import sys

import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "project" / "src"))
import conditions as C  # noqa: E402
import hybrid_report as HR  # noqa: E402
import results_data as RD  # noqa: E402
import results_figs as RF  # noqa: E402
import results_page as RP  # noqa: E402

NAT = "national-2019q1/gauge-observed"
SENS = "sensitivity/national-q1-v2"
HYBRID_RULES = ("observed_fuel_led", "observed_both_axes", "observed_proxy_led")
FILES_READ = {  # directory -> (what, [files relative to data/])
    "data/national-2019q1": ("national Q1 2019 run, observed gauge: legs, proxy by structure and airport; fuel-gap decomposition",
                             [f"{NAT}/segments.csv.gz", f"{NAT}/manifest.json", f"{NAT}/exposure-proxy/exposure_proxy_by_structure.csv",
                              f"{NAT}/exposure-proxy/exposure_proxy_by_airport.csv", "national-2019q1/fuel-gap/gap_analysis.json"]),
    "data/market": ("market tables (both gauges), average-vs-marginal check",
                    ["market/national-2019Q1-observed/market_table.csv.gz", "market/national-2019Q1-responsive/market_table.csv.gz",
                     "market/marginal-check/observed/marginal_summary.json", "market/marginal-check/responsive/marginal_summary.json"]),
    "data/conditions": ("rules and quadrant shares",
                        ["conditions/rules_summary.json"] + [f"conditions/hybrid_rules/{r}.json" for r in HYBRID_RULES]),
    "data/hybrid": ("full-pipeline hybrid runs and the band-edge study", ["hybrid/results.json", "hybrid/band_edges_fits.json", "hybrid/points.csv"]),
    "data/sensitivity": ("sensitivity tables v2 (observed headline, responsive sensitivity)",
                         [f"{SENS}/observed/sensitivity_table.json", f"{SENS}/observed/sensitivity_table.md",
                          f"{SENS}/responsive/sensitivity_table.json", f"{SENS}/responsive/sensitivity_table.md"]),
    "data (map outline)": ("site world outline for the airport map", ["world-outline.path.txt"]),
}
LABELS = {"p2p": "point-to-point", "hybrid_fuel_led": "hybrid, fuel-led rule", "hybrid_both_axes": "hybrid, both-axes rule", "hub_spoke": "hub-and-spoke"}
METRIC_LABEL = {"fuel_kg": "fuel", "nox_kg": "NOx mass", "exposure_proxy_NOx": "NOx proxy", "exposure_proxy_nvPM": "nvPM proxy"}
HEATMAP_MIN_N = 10
# Plain-language names for the sensitivity axes (the harness ids stay in the CSVs). What each axis varies:
AXIS_LABEL = {
    "openap_fuel_bias": "fuel model raised 8-15%",
    "load_factor": "load factor \u00b110%, or tilted toward hubs",
    "lf_guard": "floor on load factor and seats",
    "unmapped_treatment": "drop aircraft with no model",
    "gauge": "aircraft sized to demand",
    "ground": "taxi and gate emissions off or changed",
    "proxy_radius_R": "proxy radius 10 or 50 km",
    "proxy_origin_share": "ground emissions all at one end",
    "p2p_adr0009_params": "point-to-point demand floor, alternate",
    "p2p_rule": "other point-to-point rules",
    "leg_fill_fallback": "no network-wide aircraft fallback",
    "hub_set": "top 5 to 20 airports as hubs",
    "hub_assign": "every airport to one hub (stress case)",
    "demand_scale": "demand \u00b110%",
}


def png_size(path) -> tuple:
    with open(path, "rb") as fh:
        head = fh.read(24)
    return struct.unpack(">II", head[16:24])


def jload(p):
    return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))


def build(root: pathlib.Path, out: pathlib.Path, page_text: str | None):
    """Return (files {relative name: bytes}, new page text or None).  Writes nothing."""
    import tempfile
    data = root / "data"
    reads = {}
    all_hashes = {}
    for d, (what, files) in FILES_READ.items():
        names = [f for f in files]
        reads[d] = {"what": what, "files": names, "digest": RD.dir_digest(data, names)}
        for n in names:
            all_hashes[f"data/{n}"] = RD.sha256_file(data / n)
    files: dict[str, bytes] = {}
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="nw64-"))

    def put_fig(base: str, fig):
        svg, png = RF.save_figure(fig, tmp / base)
        files[f"{base}.svg"], files[f"{base}.png"] = svg.read_bytes(), png.read_bytes()
        return png_size(png)

    def put_csv(name: str, df: pd.DataFrame):
        files[name] = df.to_csv(index=False, float_format="%.9g").encode()

    # ── tables ───────────────────────────────────────────────────────────────────────────────────────────────
    totals = RD.totals_frame(data)
    species = RD.species_proxy_table(data / NAT / "exposure-proxy")
    airports = RD.airport_changes(data / NAT / "exposure-proxy" / "exposure_proxy_by_airport.csv", species="NOx", radius_km=25)
    grids = {"observed": RD.sensitivity_grid(data / SENS / "observed" / "sensitivity_table.json"),
             "responsive": RD.sensitivity_grid(data / SENS / "responsive" / "sensitivity_table.json")}
    put_csv("totals.csv", totals)
    put_csv("species_ratio.csv", species)
    put_csv("airport_changes.csv", airports)
    for g, df in grids.items():
        put_csv(f"sensitivity_grid_{g}.csv", df)
    tables = {g: pd.read_csv(data / "market" / f"national-2019Q1-{g}" / "market_table.csv.gz") for g in ("observed", "responsive")}
    hm = C.heatmap_data(tables, min_n=HEATMAP_MIN_N)
    put_csv("heatmap_data.csv", hm)
    runs = jload(data / "hybrid" / "results.json")["runs"]
    point_runs = []
    for name, r in runs.items():
        seen = {(p["run"], p["structure"]) for p in point_runs}
        for st in ("p2p", "hub_spoke"):
            if (name, st) not in seen:
                point_runs.append({"run": name, "group": r["group"], "structure": st, "label": st, "gauge": r["gauge"],
                                   "fuel_kg": r["values"][st]["fuel_kg"], "proxy_NOx_R25": r["values"][st]["proxy_NOx_R25"]})
        point_runs.append({"run": name, "group": r["group"], "structure": "hybrid", "label": r["label"], "gauge": r["gauge"],
                           "fuel_kg": r["values"]["hybrid"]["fuel_kg"], "proxy_NOx_R25": r["values"]["hybrid"]["proxy_NOx_R25"]})
    points = HR.tradeoff_points(point_runs)
    put_csv("tradeoff_points.csv", points)

    # ── figures ──────────────────────────────────────────────────────────────────────────────────────────────
    outline = RF.parse_outline((data / "world-outline.path.txt").read_text())
    size = {}
    size["fig-totals"] = put_fig("fig-totals", RF.totals_figure(totals, species))
    size["fig-heatmap-observed"] = put_fig("fig-heatmap-observed", C.heatmap_figure({"observed": tables["observed"]}, min_n=HEATMAP_MIN_N))
    size["fig-heatmap-responsive"] = put_fig("fig-heatmap-responsive", C.heatmap_figure({"responsive": tables["responsive"]}, min_n=HEATMAP_MIN_N))
    size["fig-tradeoff"] = put_fig("fig-tradeoff", HR.tradeoff_figure(points, annotate=["fuel-led hybrid", "both-axes hybrid"]))
    size["fig-airport-map"] = put_fig("fig-airport-map", RF.airport_map_figure(airports, outline, top_n=14))
    named = {g: df.assign(axis=df["axis"].map(lambda a: AXIS_LABEL.get(a, a))) for g, df in grids.items()}
    size["fig-sensitivity"] = put_fig("fig-sensitivity", RF.sensitivity_figure({"observed fleet (headline)": named["observed"],
                                                                                 "aircraft sized to demand (check)": named["responsive"]}))

    # ── page blocks ──────────────────────────────────────────────────────────────────────────────────────────
    rules = {r: jload(data / "conditions" / "hybrid_rules" / f"{r}.json") for r in HYBRID_RULES}
    rs = jload(data / "conditions" / "rules_summary.json")
    tab_o = tables["observed"]
    dec = tab_o[tab_o["routing_case"] == C.NS]
    ds = {"markets": int(len(dec)), "pax_share": float(dec["passengers"].sum() / tab_o["passengers"].sum())}
    quad = {g: rs["quadrants_pax_share"][g] for g in ("observed", "responsive")}
    fits = jload(data / "hybrid" / "band_edges_fits.json")["rows"]
    gap = jload(data / "national-2019q1" / "fuel-gap" / "gap_analysis.json")
    man = jload(data / NAT / "manifest.json")
    marg = {g: jload(data / "market" / "marginal-check" / g / "marginal_summary.json") for g in ("observed", "responsive")}
    sens_json = {g: jload(data / SENS / g / "sensitivity_table.json") for g in ("observed", "responsive")}
    FIG = "data/results/"
    hy = points[points["structure"] == "hybrid"]
    hy_f_lo, hy_f_hi = float(hy["fuel_vs_p2p_pct"].min()), float(hy["fuel_vs_p2p_pct"].max())
    hy_p_lo, hy_p_hi = float(hy["proxy_vs_p2p_pct"].min()), float(hy["proxy_vs_p2p_pct"].max())

    def fig(fid, name, alt, cap):
        w, h = size[name]
        return (f'<figure class="fig results-fig" id="{fid}">\n<img class="fig__svg" src="{FIG}{name}.png" width="{w}" height="{h}" alt="{RP.esc(alt)}" loading="lazy">\n'
                f'<figcaption>{cap} <span class="fig-links">Files: <a href="{FIG}{name}.svg">SVG</a>, <a href="{FIG}{name}.png">PNG</a></span></figcaption>\n</figure>')

    t_p, t_f, t_b, t_h = (totals.set_index("structure").loc[s] for s in ("p2p", "hybrid_fuel_led", "hybrid_both_axes", "hub_spoke"))
    conn = man["p2p_construction"]
    thr = [l["if"][0]["threshold"] for l in rules["observed_fuel_led"]["leaves"] if not l["nonstop"]]
    thr_all = sorted({c["threshold"] for s_ in (rules["observed_fuel_led"], rules["observed_both_axes"]) for l in s_["leaves"] if not l["nonstop"]
                      for c in l["if"] if c["feature"] == "distance_nm"})
    fb = [r for r in fits if r["rule"] == "fuel_led"]
    mo, mr = marg["observed"]["by_structure"], marg["responsive"]["by_structure"]
    obs_max = max(m["max_abs_rel_diff"] for st in mo.values() for m in st.values())
    obs_hs_max = max(m["max_abs_rel_diff"] for m in mo["hub_spoke"].values())
    res_med = [m["median_abs_rel_diff"] for st in mr.values() for m in st.values()]
    res_max = [m["max_abs_rel_diff"] for st in mr.values() for m in st.values()]
    sens_fail = {g: [(s["axis"], s["metric"], s["survive"], s["levels"]) for s in sens_json[g]["summary"] if not s["all_survive"]] for g in sens_json}

    def fail_txt(g):
        fl = sens_fail[g]
        return "; ".join(f"{AXIS_LABEL.get(a, a)} / {METRIC_LABEL.get(m, m)}: {k} of {n} levels" for a, m, k, n in fl) or "none"

    blocks = {
        "provenance": RP.provenance_block(reads),
        "totals-fig": fig("fig-totals", "fig-totals",
                          "Four bar panels. Flight fuel, NOx mass and NOx proxy (R = 25 km) of point-to-point, two hybrids and hub-and-spoke, then the hub-and-spoke over point-to-point proxy ratio for six species. "
                          f"Hub-and-spoke is {t_h['fuel_vs_p2p_pct']:+.1f}% fuel and {t_h['proxy_vs_p2p_pct']:+.1f}% NOx proxy against point-to-point; both hybrids are within about 1% of point-to-point on both.",
                          "Network totals by structure, Q1 2019, observed gauge. Bars start at zero on linear axes; printed values are the table below. "
                          "The air-quality panels are the interim proxy (near-ground emissions &times; population within R km, ADR 0013), not exposure and not health burden."),
        "totals-tables": RP.totals_block(totals, species, LABELS),
        "heatmap-observed-fig": fig("fig-heatmap-observed", "fig-heatmap-observed",
                                    "Two heatmaps of the hub-and-spoke over point-to-point ratio by stage length and demand per day for markets that are nonstop in point-to-point and connect in hub-and-spoke, observed gauge: fuel on the left, NOx proxy on the right. Cells with fewer than ten markets are blank.",
                                    f"Distance &times; demand conditions maps, observed gauge (headline). Decision-set markets only ({ds['markets']:,} markets, {100 * ds['pax_share']:.1f}% of passengers). "
                                    "Each cell is the ratio of the sums of hub-and-spoke to point-to-point attributed totals (average cost per passenger, ADR 0016); cells with fewer than 10 markets are blank. "
                                    "Right panel is the NOx proxy (R = 25 km), not exposure."),
        "heatmap-responsive-fig": fig("fig-heatmap-responsive", "fig-heatmap-responsive",
                                      "The same two heatmaps for the responsive gauge, shown as a sensitivity case: fuel on the left, NOx proxy on the right.",
                                      "Same maps with the demand-responsive aircraft size (ADR 0015 sensitivity case, not the headline). Attribution error is larger under this gauge (see limitations)."),
        "tradeoff-fig": fig("fig-tradeoff", "fig-tradeoff",
                            "Left: total fuel against the NOx proxy for point-to-point, hub-and-spoke and hybrid networks in nine whole-network runs. "
                            f"Right: the hybrids as percent change from point-to-point, from {hy_f_lo:+.2f}% to {hy_f_hi:+.2f}% in fuel and from {hy_p_lo:+.2f}% to {hy_p_hi:+.2f}% in the NOx proxy.",
                            "Fuel against the NOx proxy (R = 25 km), each run against its own point-to-point network. Left panel in absolute units; right panel zooms on the hybrids "
                            "(hub-and-spoke is off its scale; its range is in the title). No exchange rate between the axes is assumed. Proxy = interim near-ground NOx &times; population, not exposure."),
        "hybrid-table": RP.hybrid_runs_block(runs),
        "conditions-tables": RP.conditions_block(rules, quad, ds),
        "airport-map-fig": fig("fig-airport-map", "fig-airport-map",
                               "Map of the contiguous United States with triangles at airports. Upward vermilion triangles mark airports where the hub-and-spoke NOx proxy is higher than point-to-point, "
                               "downward blue triangles where it is lower. Area is proportional to the size of the change. The largest changes are labelled.",
                               f"Per-airport change in the NOx proxy (R = 25 km), hub-and-spoke minus point-to-point, observed gauge. The airports are the {len(airports)} in the run; "
                               "a person within R km of several airports counts once per airport. The proxy is not exposure and not health burden."),
        "airport-table": RP.airport_block(airports, 15),
        "sensitivity-fig": fig("fig-sensitivity", "fig-sensitivity",
                               f"Two grids, one for the observed fleet and one for aircraft sized to demand. Rows are the assumptions changed, columns are fuel, NOx mass, NOx proxy and nvPM proxy. Each cell prints how many of the tested values keep hub-and-spoke above point-to-point, out of how many were tested. Hatched orange cells, where not every value does: observed fleet, {fail_txt('observed')}; aircraft sized to demand, {fail_txt('responsive')}.",
                               "Does hub-and-spoke stay above point-to-point when one assumption is changed at a time? Each cell: tested values that keep the sign / values tested. "
                               "Hatched orange: not every value keeps it. Proxy columns are the interim proxy, not exposure."),
        "sensitivity-table": RP.sensitivity_block({"observed fleet (headline)": named["observed"], "aircraft sized to demand (check)": named["responsive"]}, METRIC_LABEL),
        "threshold-now": (f'<p class="data-note">In the committed rule files at the time this page was built, the observed-gauge fuel-led rule connects markets longer than '
                          f'<strong>{", ".join(f"{x:,.0f}" for x in thr)} nm</strong> (distance thresholds in the observed-gauge rules: '
                          f'{", ".join(f"{x:,.0f}" for x in thr_all)} nm). The ADR 0009 stage-length band edges include 1,500 nm.</p>'),
        "band-edge-table": RP.band_edge_block(fits, runs),
        "limit-numbers": (
            f"<li><strong>Thin long-haul limit by construction (ADR 0007, ADR 0009).</strong> In the point-to-point network {conn['od_pairs']['connecting']:,} of {conn['od_pairs']['total']:,} "
            f"origin&ndash;destination pairs ({conn['passengers']['connecting'] / 1e6:.2f} M of {(conn['passengers']['nonstop'] + conn['passengers']['connecting']) / 1e6:.1f} M passengers) stay connecting: "
            f"{conn['connecting_by_reason']['below_floor']['od_pairs']:,} below the demand floor, {conn['connecting_by_reason']['no_origin_mix']['od_pairs']:,} with no aircraft mix at the origin "
            f"in the stage-length band, {conn['connecting_by_reason']['no_feasible_type']['od_pairs']:,} with no range-feasible type. "
            "For those pairs the two structures are the same by construction.</li>\n"
            f"<li><strong>Average attribution (ADR 0016).</strong> Market-level numbers divide each leg among its passengers (average cost per passenger). Against whole-pipeline marginal reruns on "
            f"{marg['observed']['meta']['n_markets']} markets, the observed gauge agrees to a maximum relative difference of {obs_hs_max:.1e} for hub-and-spoke and {obs_max:.1e} for point-to-point; "
            f"the responsive gauge differs by a median of {100 * min(res_med):.1f}% to {100 * max(res_med):.1f}% per market (maximum {100 * min(res_max):.0f}% to {100 * max(res_max):.0f}%), depending on metric and structure.</li>\n"
            f"<li><strong>Fuel model against T-100.</strong> Modelled flight fuel for point-to-point nonstop service of the national demand is {gap['total_ratio']:.2f} of a T-100 reference "
            f"({gap['fuel_model_kg'] / 1e9:.2f} Mt against {gap['fuel_reference_kg'] / 1e9:.2f} Mt); the factors are demand coverage {gap['factors']['f1_pax_coverage']:.2f}, flights per passenger "
            f"{gap['factors']['f2_flights_per_pax']:.2f}, nautical miles per flight {gap['factors']['f3_nm_per_flight']:.2f}, fuel per nautical mile {gap['factors']['f4_kg_per_nm']:.2f}. "
            f"This is a check on the fuel model in a different configuration from the runs above (all pairs nonstop, no ground phase), not a hub-versus-point-to-point statement; the control run reproduces T-100 flights to "
            f"{100 * (1 - gap['control']['flight_ratio']):.2f}%.</li>\n"
            f"<li><strong>Sensitivity cases that change a sign.</strong> Observed gauge: {RP.esc(fail_txt('observed'))}. Responsive gauge: {RP.esc(fail_txt('responsive'))}. "
            "The hub-assignment case sends every non-hub airport to the first listed hub and is a stress case, not an alternative scenario.</li>"),
    }
    for k, v in blocks.items():
        RP.check_wording(v)
    files["inputs.json"] = (json.dumps({"label": "Committed files read by scripts/run_results.py (NW-64); sha256 of each", "directories": {
        d: {"what": r["what"], "digest_sha256": r["digest"], "files": {n: all_hashes[f"data/{n}"] for n in r["files"]}} for d, r in reads.items()},
        "outputs": sorted(files)}, indent=1, sort_keys=False) + "\n").encode()
    new_page = RP.splice(page_text, blocks) if page_text is not None else None
    return files, new_page


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "data" / "results"))
    ap.add_argument("--page", default=str(ROOT / "project-results.html"))
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    out, page = pathlib.Path(a.out), pathlib.Path(a.page)
    files, new_page = build(pathlib.Path(a.root), out, page.read_text(encoding="utf-8"))
    stale = []
    for n, b in files.items():
        p = out / n
        if not p.exists() or p.read_bytes() != b:
            stale.append(n)
    if new_page != page.read_text(encoding="utf-8"):
        stale.append(str(page))
    if a.check:
        print("up to date" if not stale else "STALE: " + ", ".join(stale))
        return 1 if stale else 0
    out.mkdir(parents=True, exist_ok=True)
    for n, b in files.items():
        (out / n).write_bytes(b)
    page.write_text(new_page, encoding="utf-8")
    print(f"wrote {len(files)} files to {out}; updated blocks of {page}; changed: {', '.join(stale) or 'nothing'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
