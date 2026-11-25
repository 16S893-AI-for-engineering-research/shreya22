"""
conditions_variants.py (NW-61): run ONE national Q1 2019 robustness variant through run_pipeline and build its
market table, in a scratch directory (nothing from here is committed; run_conditions.py commits compact results).

    uv run --directory project -p 3.11 python scripts/conditions_variants.py NAME GAUGE [WORKDIR]

NAME   base | lfoff (lf_floor 0, min seats 0) | bias_pd08 / bias_pd15 (fuel and NOx +8 / +15 % as a fixed extra mass
       per departure, FuelBias(mode='per_departure') of NW-46) | topN (hubs = the N airports with the most demand
       instead of the 2019 carrier hubs) | scale0.5 / scale1.5 (gauge_scale; responsive only)
GAUGE  observed | responsive
Everything else as the NW-59 tables: hubs national2019, p2p_rule adr0009, all species, ground on, default floors.
WORKDIR (default /tmp/nw61) may hold perf-<gauge>.json (OpenAP per-flight cache; cold ~20 min per run, warm ~1-2 min)
and pop_cache.json (copy of data/bts-cache/population/airport_population_proxy_*.json).  Writes
<WORKDIR>/run-NAME-GAUGE/ and <WORKDIR>/mt-NAME-GAUGE/market_table.csv.gz.
The main() guard matters: CachedPerf prefetch spawns worker processes that re-import this file.
"""
import os
import pathlib
import shutil
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "project" / "src"))


def main() -> int:
    import flight_emissions
    import ground_emissions
    import exposure_proxy as xp
    import market
    import pipeline
    import sensitivity as S
    from national_hubs import load_national_hubs
    from perf_cache import CachedPerf

    name, gauge = sys.argv[1], sys.argv[2]
    work = pathlib.Path(sys.argv[3] if len(sys.argv) > 3 else "/tmp/nw61")
    work.mkdir(parents=True, exist_ok=True)
    data = ROOT / "data" / "bts-cache"
    demand = str(data / "demand_national_2019Q1.csv")
    t100 = [str(data / f"t100_2019_0{m}.csv") for m in (1, 2, 3)]
    out = work / f"run-{name}-{gauge}"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    species = tuple(flight_emissions.SPECIES)
    hubs = load_national_hubs()
    kw = dict(p2p_rule="adr0009", species=species, gauge=gauge,
              ground=ground_emissions.GroundPerf(species, ground_emissions.GroundParams(), treatment="size_class"))
    perf_path = work / f"perf-{gauge}-{name}.json"
    if (work / f"perf-{gauge}.json").exists() and not perf_path.exists():
        shutil.copy(work / f"perf-{gauge}.json", perf_path)
    perf = CachedPerf(workers=2, path=str(perf_path), treatment="size_class", species=species)
    run_perf = perf
    if name == "base":
        pass
    elif name == "lfoff":
        kw.update(lf_floor=0.0, min_seats_per_departure=0.0)
    elif name.startswith("bias_pd"):
        run_perf = S.FuelBias(int(name[7:]) / 100.0, mode="per_departure").wrap(perf)
    elif name.startswith("top"):
        hubs = list(S.top_airports_by_demand(demand, int(name[3:])))
    elif name.startswith("scale"):
        kw["gauge_scale"] = float(name[5:])
    else:
        raise SystemExit(f"unknown variant {name}")
    t0 = time.time()
    rc = pipeline.run_pipeline(demand, hubs, t100, str(out), run_perf, **kw)
    perf.save()
    print(name, gauge, "pipeline rc", rc, f"{time.time() - t0:.0f}s", flush=True)
    if rc != 0:
        return rc
    pop_cache = work / f"pop_cache_{name}_{gauge}.json"
    if (work / "pop_cache.json").exists() and not pop_cache.exists():
        shutil.copy(work / "pop_cache.json", pop_cache)
    apop = xp.AirportPopulation(ROOT / xp.DEFAULT_POPULATION, cache_path=pop_cache)
    airports = market._airports_of_segments(out / "segments.csv")
    pops = {r: apop.get(airports, r) for r in (10.0, 25.0, 50.0)}
    tab = market.build_market_table(out, demand, t100, pops=pops, proxy_species=None,
                                    species_columns=["NOx", "nvPM"], digits=9)
    mt = work / f"mt-{name}-{gauge}"
    tab.write(mt)
    bad = [c for c in tab.conservation if not c["passed"]]
    print(name, gauge, "market table written; failed conservation checks:", bad, f"{time.time() - t0:.0f}s", flush=True)
    return 3 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
