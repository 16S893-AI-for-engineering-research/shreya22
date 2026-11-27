"""
band_edge_decompose.py (NW-63): which aircraft types / seat sizes does the ADR 0009 origin-band pool assign either side of a
stage-length band edge, versus observed T-100 legs at the same distances?  Observed gauge (ADR 0015 headline), national Q1 2019.

    uv run --directory project -p 3.11 python scripts/band_edge_decompose.py [--work /tmp/nw63] [--out ../data/band-edge]
        [--modes adr0009,prior30,win250,prior30win250]

Needs scripts/band_edge_pool.py run MODE base (run-MODE-base/segments.csv, mt-MODE-base/market_table.csv.gz) for each mode.
Unit of analysis: point-to-point NONSTOP markets (market table p2p_legs == 1; fuel = the market's attributed P2P fuel, composition weighted by the
market's own leg's flights), split by the leg's mix source
(segments.csv mix_source: t100 = observed T-100 mix, origin_band = ADR 0009 pool).  Window = 100 nm either side of the edge
(the NW-62 definition).  Per window: legs, flights, flight-weighted seats per departure, share of flights by seat class, fuel per
passenger-nm, and the NW-62 step (above / below).  Per mode, the origin pools themselves: number of origins with a pool in the bands
either side, the share of those pools made of fewer than 10 departures, and the departures-weighted types.
"""
import argparse
import collections
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "project" / "src"))

CLASSES = [("<=20", 0, 20), ("21-50", 20, 50), ("51-100", 50, 100), ("101-150", 100, 150), ("151-200", 150, 200),
           ("201-260", 200, 260), (">260", 260, 1e9)]
EDGES = [1000.0, 1500.0, 2000.0, 2500.0]


def cls_of(seats):
    for n, lo, hi in CLASSES:
        if lo < seats <= hi:
            return n
    return CLASSES[0][0]


def main(argv=None) -> int:
    import numpy as np
    import pandas as pd
    import fleet
    import p2p_rule as P
    import lf_guard
    import pipeline
    from distance import distance_nm
    from national_hubs import load_national_hubs

    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/tmp/nw63")
    ap.add_argument("--out", default=str(ROOT / "data" / "band-edge"))
    ap.add_argument("--modes", default="adr0009,prior30,win250,prior30win250")
    ap.add_argument("--w", type=float, default=100.0, help="half-window either side of the edge, nm")
    a = ap.parse_args(argv)
    work, out = pathlib.Path(a.work), pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    data = ROOT / "data" / "bts-cache"
    t100 = fleet.load_t100([str(data / f"t100_2019_0{m}.csv") for m in (1, 2, 3)])
    desc = pd.read_csv(data / "L_AIRCRAFT_TYPE.csv", dtype=str).set_index("Code").Description
    g = t100.groupby("AIRCRAFT_TYPE")[["DEPARTURES_PERFORMED", "SEATS"]].sum()
    type_seats = (g.SEATS / g.DEPARTURES_PERFORMED).to_dict()           # network-wide mean seats per departure, by BTS code
    # the mix the pipeline used (floors applied) and the P2P plan, rebuilt from the same inputs as the run
    dem = pipeline.load_demand(str(data / "demand_national_2019Q1.csv"))
    region = {x for r in dem for x in (r.origin, r.destination)} | set(load_national_hubs())
    mix, _ = pipeline.drop_degenerate_segments(fleet.aircraft_mix(t100, region))
    mix, _ = lf_guard.floor_mix(mix, lf_floor=lf_guard.DEFAULT_LF_FLOOR, min_seats=lf_guard.DEFAULT_MIN_SEATS)
    stats_all = P.type_stats_from_t100(t100, region)
    stats = {s: v for s, v in stats_all.items() if s in mix}
    from payload_range import RangeModel
    result = {"definition": __doc__.strip().splitlines()[1:12], "window_nm": a.w, "modes": {}}

    from pipeline import openap_code
    for mode in a.modes.split(","):
        import band_edge_pool as bep
        params = bep.params_for(mode, "base")
        rm = RangeModel.from_file(params=params.range_params)
        plan = P.plan_p2p(dem, mix, stats, distance_fn=distance_nm, range_model=rm, params=params,
                          model_for_code=lambda c: openap_code(c, "size_class"), lf_floor=lf_guard.DEFAULT_LF_FLOOR)
        seg = pd.read_csv(work / f"run-{mode}-base" / "segments.csv", usecols=["structure", "origin", "dest", "passengers", "flights", "mix_source"])
        seg = seg[seg.structure == "p2p"]
        mt = pd.read_csv(work / f"mt-{mode}-base" / "market_table.csv.gz", usecols=["origin", "dest", "distance_nm", "passengers", "p2p_legs", "p2p_fuel_kg"])
        legs = mt[mt.p2p_legs == 1].merge(seg[["origin", "dest", "flights", "mix_source"]].rename(columns={"flights": "leg_flights"}),
                                         on=["origin", "dest"])
        legs["fuel_kg"] = legs.p2p_fuel_kg          # the market's attributed P2P fuel (NW-59), as in the NW-62 step table
        legs["flights"] = legs.leg_flights          # composition weights: the leg's flights
        # the leg's mix as the pipeline priced it: observed T-100 mix or the plan's filtered pool
        import leg_mix
        ob_legs = [(r.origin, r.dest) for r in legs[legs.mix_source == "origin_band"].itertuples()]
        need = [sg for sg in ob_legs if sg not in plan.nonstop]       # one-leg markets that connect in P2P but whose leg is a hub leg: NW-56 fill
        filled, _, _ = leg_mix.fill_leg_mixes(need, mix, stats_all, distance_fn=distance_nm, range_model=rm, params=params,
                                              model_for_code=lambda c: openap_code(c, "size_class"), lf_floor=lf_guard.DEFAULT_LF_FLOOR)
        leg_entry = {sg: plan.nonstop.get(sg) or filled[sg] for sg in ob_legs}

        def shares(o, d, src):
            return leg_entry[(o, d)]["shares"] if src == "origin_band" else mix[(o, d)]["shares"]
        edges = {}
        for E in EDGES:
            rows = {}
            for src in ("t100", "origin_band"):
                for side, (lo, hi) in (("below", (E - a.w, E)), ("above", (E, E + a.w))):
                    q = legs[(legs.mix_source == src) & (legs.distance_nm >= lo) & (legs.distance_nm < hi)]
                    comp = collections.Counter()
                    seats_w = 0.0
                    types = collections.Counter()
                    for r in q.itertuples():
                        for c, sh in shares(r.origin, r.dest, src).items():
                            comp[cls_of(type_seats.get(c, 0.0))] += r.flights * sh
                            seats_w += r.flights * sh * type_seats.get(c, 0.0)
                            types[c] += r.flights * sh
                    tf = sum(comp.values()) or 1.0
                    pnm = float((q.passengers * q.distance_nm).sum())
                    rows[f"{src}_{side}"] = {
                        "legs": int(len(q)), "flights": float(q.flights.sum()),
                        "mean_seats_per_departure_flight_weighted": seats_w / tf if comp else None,
                        "flight_share_by_seat_class": {n: comp.get(n, 0.0) / tf for n, _, _ in CLASSES} if comp else None,
                        "fuel_per_paxnm_kg": float(q.fuel_kg.sum()) / pnm if pnm > 0 and len(q) > 5 else None,
                        "top_types_flight_share": [{"code": c, "name": str(desc.get(c, "?")), "seats_per_dep": round(type_seats.get(c, 0.0), 1),
                                                    "share": v / tf} for c, v in types.most_common(8)] if comp else None}
            for src in ("t100", "origin_band"):
                lo, hi = rows[f"{src}_below"]["fuel_per_paxnm_kg"], rows[f"{src}_above"]["fuel_per_paxnm_kg"]
                rows[f"{src}_step_above_over_below"] = (hi / lo) if lo and hi else None
            # step with the business-jet-dominated legs removed: legs where at least half of the flights are <=20-seat types
            q = legs[legs.mix_source == "origin_band"]
            tiny = np.array([sum(v for c, v in leg_entry[(r.origin, r.dest)]["shares"].items() if type_seats.get(c, 99) <= 20) >= 0.5
                             for r in q.itertuples()])
            q = q.assign(tiny=tiny)
            def step(z):
                lo, hi = z[(z.distance_nm >= E - a.w) & (z.distance_nm < E)], z[(z.distance_nm >= E) & (z.distance_nm < E + a.w)]
                f = lambda y: float(y.fuel_kg.sum() / (y.passengers * y.distance_nm).sum()) if len(y) > 5 else None
                return (f(hi) / f(lo)) if f(lo) and f(hi) else None, int(len(lo)), int(len(hi))
            all_s, no_s = step(q), step(q[~q.tiny])
            win = q[(q.distance_nm >= E - a.w) & (q.distance_nm < E + a.w)]
            rows["origin_band_legs_half_or_more_le20_seat"] = {
                "step_all_origin_band_legs": all_s[0], "step_without_those_legs": no_s[0],
                "legs_below_above_all": [all_s[1], all_s[2]], "legs_below_above_without": [no_s[1], no_s[2]],
                "share_of_window_legs": float(win.tiny.mean()) if len(win) else None,
                "share_of_window_fuel": float(win.fuel_kg[win.tiny].sum() / win.fuel_kg.sum()) if len(win) else None,
                "share_of_window_passengers": float(win.passengers[win.tiny].sum() / win.passengers.sum()) if len(win) else None}
            # concentration by origin: which origins' pools make the legs just above the edge business-jet-dominated
            ab = q[(q.distance_nm >= E) & (q.distance_nm < E + a.w) & q.tiny]
            bel = q[(q.distance_nm >= E - a.w) & (q.distance_nm < E) & q.tiny]
            allwin = q[(q.distance_nm >= E - a.w) & (q.distance_nm < E + a.w)]
            top = ab.groupby("origin").agg(legs=("dest", "size"), passengers=("passengers", "sum"), fuel_kg=("fuel_kg", "sum")).sort_values("fuel_kg", ascending=False)
            rows["bizjet_dominated_legs_by_origin"] = {
                "legs_above": int(len(ab)), "legs_below": int(len(bel)), "origins_above": int(top.shape[0]),
                "top_origins_above": [{"origin": o, "legs": int(r.legs), "passengers": float(r.passengers), "fuel_kg": float(r.fuel_kg),
                                       "share_of_window_origin_band_fuel": float(r.fuel_kg / allwin.fuel_kg.sum())} for o, r in top.head(5).iterrows()],
                "fuel_per_paxnm_kg_above_vs_rest": [float(ab.fuel_kg.sum() / (ab.passengers * ab.distance_nm).sum()) if len(ab) else None,
                                                    float(q[~q.tiny & (q.distance_nm >= E - a.w) & (q.distance_nm < E + a.w)].fuel_kg.sum() /
                                                          (q[~q.tiny & (q.distance_nm >= E - a.w) & (q.distance_nm < E + a.w)].passengers *
                                                           q[~q.tiny & (q.distance_nm >= E - a.w) & (q.distance_nm < E + a.w)].distance_nm).sum())]}
            edges[str(int(E))] = rows
        # the pools themselves (origin, band): size and composition either side of the 1,500 edge
        ob = P._origin_band_mixes(mix, stats, distance_nm, params.band_edges_nm) if mode == "adr0009" else None
        pools = {}
        if ob is not None:
            for b, name in ((4, "1000-1500"), (5, "1500-2000")):
                dep, tiny_pools, thin, n = [], 0, 0, 0
                tot_by_class = collections.Counter()
                for o, bands in ob.items():
                    pool = bands.get(b)
                    if not pool:
                        continue
                    n += 1
                    d_ = sum(s.deps for s in pool.values())
                    dep.append(d_)
                    thin += d_ < 10
                    if sum(s.deps for c, s in pool.items() if type_seats.get(c, 99) <= 20) >= 0.5 * d_:
                        tiny_pools += 1
                    for c, s in pool.items():
                        tot_by_class[cls_of(s.seats / s.deps)] += s.deps
                pools[name] = {"origins_with_pool": n, "pools_under_10_departures": int(thin), "pools_half_or_more_le20_seat": tiny_pools,
                               "departure_percentiles_10_25_50": [float(x) for x in np.percentile(dep, [10, 25, 50])],
                               "departure_share_by_seat_class_pooled_over_origins": {k: v / sum(tot_by_class.values()) for k, v in sorted(tot_by_class.items())}}
        result["modes"][mode] = {"by_edge": edges, "pools_adr0009": pools or None,
                                 "p2p_plan": {"nonstop_markets": len(plan.nonstop), "origin_band_markets": sum(1 for v in plan.nonstop_source.values() if v == "origin_band")}}
    (out / "decomposition.json").write_text(json.dumps(result, indent=1, allow_nan=False) + "\n", encoding="utf-8")
    print("wrote", out / "decomposition.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
