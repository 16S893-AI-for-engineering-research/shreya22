"""
hybrid_band_edges.py (NW-62): is the ~1,500 nm threshold of the NW-61 fuel rule an artefact of the stage-length
band edges (ADR 0009 / gauge calibration edges 250, 500, 750, 1000, 1500, 2000, 2500, 3500 nm)?

    uv run --directory project -p 3.11 python scripts/hybrid_band_edges.py run NAME [WORKDIR]    # one variant
    uv run --directory project -p 3.11 python scripts/hybrid_band_edges.py analyse [WORKDIR] [--out DIR]

`run` : national Q1 2019, observed gauge (the headline, ADR 0015), 2019 carrier hubs, p2p_rule adr0009, species all,
        ground on, default floors, with the P2P/leg-fill band edges of variant NAME; writes the pipeline run and
        its NW-59 market table (+ proxy columns R 10/25/50, NOx and nvPM) under WORKDIR (default /tmp/nw62/band).
        The band edges act in the observed gauge only through the ADR 0009 origin-band mixes (payload-range
        test, T-100-less legs) and the NW-56 leg fill; the gauge elasticity bands (responsive gauge only) are
        fitted on the base edges and are NOT shifted here, so no responsive variant is run.
`analyse`: refits the NW-61 candidate rules on each variant's decision set and writes band_edges.json / .md.
Variants: base; e1500_1250, e1500_1750 (only the 1,500 edge moves); scale0.833, scale1.167 (every edge x 5/6, x 7/6,
i.e. the 1,500 edge to 1,250 / 1,750 nm and 250 to 208 / 292 ...); shift-250 of the edges >= 1,000 is
e1000_750+e1500_1250+... is NOT used because it would collide with the 750 edge.
The main() guard matters: CachedPerf prefetch spawns worker processes that re-import this file.
"""
import json
import pathlib
import shutil
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "project" / "src"))

BASE = (250.0, 500.0, 750.0, 1000.0, 1500.0, 2000.0, 2500.0, 3500.0)
VARIANTS = {
    "base": BASE,
    "e1500_1250": (250.0, 500.0, 750.0, 1000.0, 1250.0, 2000.0, 2500.0, 3500.0),
    "e1500_1750": (250.0, 500.0, 750.0, 1000.0, 1750.0, 2000.0, 2500.0, 3500.0),
    "scale0.833": tuple(round(e * 5 / 6, 6) for e in BASE),
    "scale1.167": tuple(round(e * 7 / 6, 6) for e in BASE),
}


def run(name: str, work: pathlib.Path) -> int:
    import flight_emissions
    import ground_emissions
    import exposure_proxy as xp
    import market
    import pipeline
    import p2p_rule
    from national_hubs import load_national_hubs
    from perf_cache import CachedPerf

    work.mkdir(parents=True, exist_ok=True)
    data = ROOT / "data" / "bts-cache"
    demand = str(data / "demand_national_2019Q1.csv")
    t100 = [str(data / f"t100_2019_0{m}.csv") for m in (1, 2, 3)]
    out = work / f"run-{name}"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    species = tuple(flight_emissions.SPECIES)
    perf_path = work / f"perf-{name}.json"
    if (work / "perf-observed.json").exists() and not perf_path.exists():
        shutil.copy(work / "perf-observed.json", perf_path)
    perf = CachedPerf(workers=2, path=str(perf_path), treatment="size_class", species=species)
    kw = dict(p2p_rule="adr0009", species=species, gauge="observed",
              ground=ground_emissions.GroundPerf(species, ground_emissions.GroundParams(), treatment="size_class"),
              p2p_params=p2p_rule.P2PParams(band_edges_nm=VARIANTS[name]))
    t0 = time.time()
    rc = pipeline.run_pipeline(demand, load_national_hubs(), t100, str(out), perf, **kw)
    perf.save()
    print(name, "pipeline rc", rc, f"{time.time() - t0:.0f}s", flush=True)
    if rc != 0:
        return rc
    pop_cache = work / "pop_cache.json"
    apop = xp.AirportPopulation(ROOT / xp.DEFAULT_POPULATION, cache_path=pop_cache)
    airports = market._airports_of_segments(out / "segments.csv")
    pops = {r: apop.get(airports, r) for r in (10.0, 25.0, 50.0)}
    tab = market.build_market_table(out, demand, t100, pops=pops, proxy_species=None,
                                    species_columns=["NOx", "nvPM"], digits=9)
    tab.write(work / f"mt-{name}")
    bad = [c for c in tab.conservation if not c["passed"]]
    print(name, "market table written; failed conservation checks:", bad, f"{time.time() - t0:.0f}s", flush=True)
    return 3 if bad else 0


def _dump(path, obj):
    import conditions as C
    pathlib.Path(path).write_text(json.dumps(C.strip_arrays(obj), indent=1, sort_keys=False, allow_nan=False) + "\n",
                                  encoding="utf-8")


def fit_rules(work: pathlib.Path, out: pathlib.Path) -> int:
    """Refit the NW-61 fuel_led and both_axes candidates on every variant's market table; write the rule files
    (out/rules/bandedge_<variant>_<name>.json, with the variant's edges in the JSON) and the threshold table."""
    import pandas as pd
    import conditions as C
    (out / "rules").mkdir(parents=True, exist_ok=True)
    base_spec = json.loads((ROOT / "data" / "conditions" / "hybrid_rules" / "observed_fuel_led.json").read_text())
    rows = []
    for name, edges in VARIANTS.items():
        d = pd.read_csv(work / f"mt-{name}" / "market_table.csv.gz")
        cands = C.candidate_hybrids(d, gauge_label="observed")
        for cname in ("fuel_led", "both_axes"):
            c = cands[cname]
            spec = dict(c["rules_json"])
            spec.update({"gauge": "observed", "band_edges_nm": list(edges), "variant": name,
                         "tree_text": c["tree_text"],
                         "note": "NW-62 band-edge check: refitted on this variant's market table (ADR 0009 / leg-fill "
                                 "band edges shifted); proxy = interim NOx proxy, not exposure"})
            fn = f"rules/bandedge_{name}_{cname}.json"
            _dump(out / fn, spec)
            thr = sorted({round(x["threshold"], 1) for lf in spec["leaves"] for x in lf["if"] if x["feature"] == "distance_nm"})
            rows.append({"variant": name, "edges_nm": list(edges), "rule": cname, "file": fn, "distance_thresholds_nm": thr,
                         "connect_pax_share_of_decision_set": c["connect_pax_share"],
                         "attributed_fuel_vs_all_nonstop": c["fuel"]["rule_vs_all_p2p"],
                         "attributed_proxy_R25_vs_all_nonstop": c["proxy"]["rule_vs_all_p2p"],
                         "attributed_fuel_vs_all_nonstop_cv": c["fuel"]["rule_vs_all_p2p_cv"]})
        # the committed base rule (edge 1,500) transferred to this variant's own market table
        tr = C.transfer_report(d, base_spec)
        rows.append({"variant": name, "edges_nm": list(edges), "rule": "base_fuel_led_transferred",
                     "distance_thresholds_nm": [round(x["threshold"], 1) for lf in base_spec["leaves"] for x in lf["if"]
                                                if x["feature"] == "distance_nm"][:1],
                     "connect_pax_share_of_decision_set": tr["connect_pax_share"],
                     "attributed_fuel_vs_all_nonstop": tr["fuel"]["rule_vs_all_p2p"],
                     "attributed_proxy_R25_vs_all_nonstop": tr["proxy"]["rule_vs_all_p2p"]})
    _dump(out / "band_edges_fits.json", {"rows": rows})
    return 0


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "run":
        sys.exit(run(sys.argv[2], pathlib.Path(sys.argv[3] if len(sys.argv) > 3 else "/tmp/nw62/band")))
    if len(sys.argv) >= 2 and sys.argv[1] == "fit":
        work = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else "/tmp/nw62/band")
        sys.exit(fit_rules(work, pathlib.Path(sys.argv[3] if len(sys.argv) > 3 else str(ROOT / "data" / "hybrid"))))
    raise SystemExit(__doc__)
