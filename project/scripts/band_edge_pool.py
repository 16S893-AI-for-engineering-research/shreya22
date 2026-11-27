"""
band_edge_pool.py (NW-63): national Q1 2019 pure-network runs + NW-59 market tables for (pool mode x band-edge variant),
observed gauge (the headline, ADR 0015), 2019 carrier hubs, p2p_rule adr0009, species all, ground on, default floors.

    uv run --directory project -p 3.11 python scripts/band_edge_pool.py run MODE VARIANT [WORKDIR]
    uv run --directory project -p 3.11 python scripts/band_edge_pool.py fit MODE VARIANT [WORKDIR]    # refit the NW-61 fuel_led rule
    uv run --directory project -p 3.11 python scripts/band_edge_pool.py hybrid MODE VARIANT [WORKDIR]  # whole-network hybrid rerun

MODE     adr0009 (the default pooling, ADR 0009) | prior<N0> (pool_prior_departures = N0, e.g. prior100)
         | win<h> (pool_halfwidth_nm = h, e.g. win250)
         | prior<N0>win<h> (both, e.g. prior30win250).   NOT defaults: proposals (NW-63).
VARIANT  base | e1500_1250 | e1500_1750 | scale0.833 | scale1.167   (the NW-62 band-edge shifts)
WORKDIR  default /tmp/nw63; may hold perf-observed.json (OpenAP per-flight cache) and pop_cache.json.
The main() guard matters: CachedPerf prefetch spawns worker processes that re-import this file.
"""
import json
import pathlib
import re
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


def params_for(mode: str, variant: str):
    import p2p_rule
    kw = {}
    if mode == "adr0009":
        pass
    elif re.fullmatch(r"prior\d+(\.\d+)?", mode):
        kw["pool_prior_departures"] = float(mode[5:])
    elif re.fullmatch(r"win\d+(\.\d+)?", mode):
        kw["pool_halfwidth_nm"] = float(mode[3:])
    elif re.fullmatch(r"prior\d+(\.\d+)?win\d+(\.\d+)?", mode):          # both knobs, e.g. prior30win250
        a, b = mode[5:].split("win")
        kw["pool_prior_departures"], kw["pool_halfwidth_nm"] = float(a), float(b)
    else:
        raise SystemExit(f"unknown mode {mode!r}")
    return p2p_rule.P2PParams(band_edges_nm=VARIANTS[variant], **kw)


def _setup(work):
    work.mkdir(parents=True, exist_ok=True)
    data = ROOT / "data" / "bts-cache"
    return str(data / "demand_national_2019Q1.csv"), [str(data / f"t100_2019_0{m}.csv") for m in (1, 2, 3)]


def _perf(work, tag):
    import flight_emissions
    from perf_cache import CachedPerf
    species = tuple(flight_emissions.SPECIES)
    path = work / f"perf-{tag}.json"
    for src in (work / "perf-observed.json", pathlib.Path("/tmp/nw62/perf-observed.json")):
        if src.exists() and not path.exists():
            shutil.copy(src, path)
    return CachedPerf(workers=2, path=str(path), treatment="size_class", species=species), species


def run(mode, variant, work) -> int:
    import ground_emissions
    import exposure_proxy as xp
    import market
    import pipeline
    from national_hubs import load_national_hubs

    demand, t100 = _setup(work)
    tag = f"{mode}-{variant}"
    out = work / f"run-{tag}"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    perf, species = _perf(work, tag)
    kw = dict(p2p_rule="adr0009", species=species, gauge="observed",
              ground=ground_emissions.GroundPerf(species, ground_emissions.GroundParams(), treatment="size_class"),
              p2p_params=params_for(mode, variant))
    t0 = time.time()
    rc = pipeline.run_pipeline(demand, load_national_hubs(), t100, str(out), perf, **kw)
    perf.save()
    print(tag, "pipeline rc", rc, f"{time.time() - t0:.0f}s", flush=True)
    if rc != 0:
        return rc
    pop_cache = work / "pop_cache.json"
    if not pop_cache.exists() and pathlib.Path("/tmp/nw62/pop_cache.json").exists():
        shutil.copy("/tmp/nw62/pop_cache.json", pop_cache)
    apop = xp.AirportPopulation(ROOT / xp.DEFAULT_POPULATION, cache_path=pop_cache)
    airports = market._airports_of_segments(out / "segments.csv")
    pops = {r: apop.get(airports, r) for r in (10.0, 25.0, 50.0)}
    tab = market.build_market_table(out, demand, t100, pops=pops, proxy_species=None,
                                    species_columns=["NOx", "nvPM"], digits=9)
    tab.write(work / f"mt-{tag}")
    bad = [c for c in tab.conservation if not c["passed"]]
    print(tag, "market table written; failed conservation checks:", bad, f"{time.time() - t0:.0f}s", flush=True)
    return 3 if bad else 0


def fit(mode, variant, work) -> int:
    import pandas as pd
    import conditions as C
    tag = f"{mode}-{variant}"
    d = pd.read_csv(work / f"mt-{tag}" / "market_table.csv.gz")
    c = C.candidate_hybrids(d, gauge_label="observed")["fuel_led"]
    spec = dict(c["rules_json"])
    spec.update({"gauge": "observed", "band_edges_nm": list(VARIANTS[variant]), "variant": variant, "pool_mode": mode,
                 "tree_text": c["tree_text"],
                 "note": f"NW-63: fuel_led refitted on the market table of pool mode {mode}, band-edge variant {variant}"})
    (work / f"rule-{tag}.json").write_text(json.dumps(C.strip_arrays(spec), indent=1, allow_nan=False) + "\n", encoding="utf-8")
    thr = sorted({round(x["threshold"], 1) for lf in spec["leaves"] for x in lf["if"] if x["feature"] == "distance_nm"})
    print(tag, "distance thresholds", thr)
    return 0


def hybrid(mode, variant, work) -> int:
    """Whole-network hybrid rerun (cli pipeline --structure hybrid) with the rule refitted on the same table."""
    import subprocess
    tag = f"{mode}-{variant}"
    rule = work / f"rule-{tag}.json"
    p = params_for(mode, variant)
    out = work / f"hyb-{tag}"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    perf, _ = _perf(work, f"hyb-{tag}")
    perf.save()
    pop_cache = work / f"pop_cache-{tag}.json"
    if not pop_cache.exists():
        shutil.copy(work / "pop_cache.json", pop_cache)
    D = ROOT / "data" / "bts-cache"
    cmd = [sys.executable, str(ROOT / "project" / "src" / "cli.py"), "pipeline", "--demand", str(D / "demand_national_2019Q1.csv"),
           "--hubs", "national2019", "--t100", *[str(D / f"t100_2019_0{m}.csv") for m in (1, 2, 3)], "--out", str(out),
           "--p2p-rule", "adr0009", "--species", "all", "--ground", "on", "--gauge", "observed",
           "--perf-cache", str(work / f"perf-hyb-{tag}.json"), "--structure", "hybrid", "--hybrid-rule", str(rule),
           "--p2p-band-edges", ",".join(f"{e:g}" for e in p.band_edges_nm),
           "--p2p-pool-prior-departures", f"{p.pool_prior_departures:g}", "--p2p-pool-halfwidth-nm", f"{p.pool_halfwidth_nm:g}"]
    rc = subprocess.call(cmd, cwd=ROOT / "project")
    if rc:
        return rc
    return subprocess.call([sys.executable, str(ROOT / "project" / "src" / "cli.py"), "exposure-proxy", "--run", str(out),
                            "--out", str(out / "proxy"), "--cache", str(pop_cache)], cwd=ROOT / "project")


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] in ("run", "fit", "hybrid"):
        w = pathlib.Path(sys.argv[4] if len(sys.argv) > 4 else "/tmp/nw63")
        w.mkdir(parents=True, exist_ok=True)
        sys.exit({"run": run, "fit": fit, "hybrid": hybrid}[sys.argv[1]](sys.argv[2], sys.argv[3], w))
    raise SystemExit(__doc__)
