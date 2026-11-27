"""
band_edge_results.py (NW-63): the band-edge scan and the conditions threshold with and without the pooling fix; compact results
under data/band-edge/.   Inputs (scratch, from band_edge_pool.py): mt-MODE-VARIANT/market_table.csv.gz, rule-MODE-VARIANT.json,
hyb-MODE-VARIANT/ (whole-network hybrid reruns + proxy).

    uv run --directory project -p 3.11 python scripts/band_edge_results.py [--work /tmp/nw63] [--out ../data/band-edge]
        [--modes adr0009,prior30,win250,prior30win250]

Per (mode, variant): P2P/HS network totals and the step in P2P fuel per passenger-nm at the 1,500 edge and at the variant's edge
(by mix source), the fuel scan of a distance cut-off (decision-set fuel change vs all-nonstop, with the base rule's demand and detour
conditions), the NW-61 fuel_led rule refitted on that table (distance threshold, attributed fuel/proxy), and the whole-network hybrid
(fuel and NOx-proxy R25 change vs the same run's point-to-point network).  PROXY = ADR 0013 interim NOx proxy: not exposure.
"""
import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "project" / "src"))
sys.path.insert(0, str(ROOT / "project" / "scripts"))

PPD_MAX, DETOUR_MAX = 86.2222, 1.0463        # the base rule's other conditions (NW-62 scan)
TS = [float(t) for t in range(900, 2651, 50)]


def main(argv=None) -> int:
    import numpy as np
    import pandas as pd
    import conditions as C
    import hybrid_report as hr
    import band_edge_pool as bep
    from band_edge_decompose import EDGES as _E          # noqa: F401  (decomposition lives in its own script)

    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/tmp/nw63")
    ap.add_argument("--out", default=str(ROOT / "data" / "band-edge"))
    ap.add_argument("--modes", default="adr0009,prior30,win250,prior30win250")
    ap.add_argument("--variants", default=",".join(bep.VARIANTS), help="band-edge variants to include")
    ap.add_argument("--tag", default="", help="suffix of the output files (results<tag>.json ...), e.g. _screen")
    a = ap.parse_args(argv)
    work, out = pathlib.Path(a.work), pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "rules").mkdir(exist_ok=True)
    res = {"label": "NW-63: origin-band pooling fix vs ADR 0009 pooling (default), observed gauge, national Q1 2019. Proxy = ADR 0013 "
                    "interim NOx proxy (not exposure, not health burden). Pooling variants are PROPOSALS, not defaults.",
           "ts_nm": TS, "rows": []}
    scan_rows = []
    for mode in a.modes.split(","):
        for variant in a.variants.split(","):
            edges = bep.VARIANTS[variant]
            tag = f"{mode}-{variant}"
            d = pd.read_csv(work / f"mt-{tag}" / "market_table.csv.gz")
            ds = C.decision_set(d)
            curve = hr.threshold_scan(d, TS, "fuel_kg", ppd_max=PPD_MAX, detour_max=DETOUR_MAX)
            dcurve = hr.threshold_scan(d, TS, "fuel_kg", ppd_max=None, detour_max=None)      # distance cut-off alone
            best = int(np.argmin(curve))
            near = [t for t, y in zip(TS, curve) if y <= min(curve) + 0.005]
            spec = json.loads((work / f"rule-{tag}.json").read_text())
            thr = sorted({round(x["threshold"], 1) for lf in spec["leaves"] for x in lf["if"] if x["feature"] == "distance_nm"})
            cands = C.candidate_hybrids(d, gauge_label="observed")
            rep = C.transfer_report(d, spec)
            allm = d[d.p2p_legs == 1]
            def step(x):
                lo, hi = allm[(allm.distance_nm >= x - 100) & (allm.distance_nm < x)], allm[(allm.distance_nm >= x) & (allm.distance_nm < x + 100)]
                f = lambda z: float(z.p2p_fuel_kg.sum() / (z.passengers * z.distance_nm).sum())
                return f(hi) / f(lo)
            row = {"mode": mode, "variant": variant, "edge_nm": 1500.0 if variant == "base" else {"e1500_1250": 1250.0, "e1500_1750": 1750.0,
                   "scale0.833": 1250.0, "scale1.167": 1750.0}[variant], "band_edges_nm": list(edges),
                   "network": {"p2p_fuel_kg": float(d.p2p_fuel_kg.sum()), "hs_fuel_kg": float(d.hs_fuel_kg.sum()),
                               "hs_over_p2p_fuel": float(d.hs_fuel_kg.sum() / d.p2p_fuel_kg.sum()),
                               "hs_over_p2p_proxy_R25": float(d.hs_proxy_NOx_R25.sum() / d.p2p_proxy_NOx_R25.sum())},
                   "decision_set_markets": int(len(ds)), "decision_set_pax_share": float(ds.passengers.sum() / d.passengers.sum()),
                   "p2p_fuel_per_paxnm_step": {"at_1500": step(1500.0), "at_variant_edge": step(1500.0 if variant == "base" else
                                               {"e1500_1250": 1250.0, "e1500_1750": 1750.0, "scale0.833": 1250.0, "scale1.167": 1750.0}[variant])},
                   "scan_best_T_nm": TS[best], "scan_best_change": curve[best], "scan_T_within_0p5pp_of_best": [min(near), max(near)],
                   "scan_change_at_1500": curve[TS.index(1500.0)],
                   "scan_distance_only": {"best_T_nm": TS[int(np.argmin(dcurve))], "best_change": float(min(dcurve)), "change_at_1500": dcurve[TS.index(1500.0)]},
                   "refitted_fuel_led": {"distance_thresholds_nm": thr, "connect_pax_share_of_decision_set": cands["fuel_led"]["connect_pax_share"],
                                         "attributed_fuel_vs_all_nonstop": cands["fuel_led"]["fuel"]["rule_vs_all_p2p"],
                                         "attributed_fuel_vs_all_nonstop_cv": cands["fuel_led"]["fuel"]["rule_vs_all_p2p_cv"],
                                         "attributed_proxy_R25_vs_all_nonstop": cands["fuel_led"]["proxy"]["rule_vs_all_p2p"]}}
            # the NW-61 conditions tree on the fuel metric (conditions.analyse, observed gauge), per weighting: its distance split(s)
            an = C.analyse(d, C.FUEL, label="observed")
            row["conditions_fuel_tree"] = {
                how: {"distance_thresholds_nm": sorted({round(x["threshold"], 1) for lf in t["rules_json"]["leaves"] for x in lf["if"]
                                                        if x["feature"] == "distance_nm"}),
                      "features_used": sorted({x["feature"] for lf in t["rules_json"]["leaves"] for x in lf["if"]}),
                      "accuracy_pax_weighted": t["accuracy_pax_weighted"], "accuracy_pax_weighted_cv": t["accuracy_pax_weighted_cv"],
                      "baseline_pax_weighted": t["baseline_pax_weighted"], "n_leaves": t["n_leaves"]}
                for how, t in an["tree"].items()}
            row["nonstop_lower_pax_share"] = an["nonstop_lower_pax_share"]
            hyb = work / f"hyb-{tag}"
            if (hyb / "pipeline_totals.json").exists():
                t = json.loads((hyb / "pipeline_totals.json").read_text())
                import csv
                px = {(r["structure"], int(float(r["radius_km"]))): float(r["proxy_kg_person"])
                      for r in csv.DictReader(open(hyb / "proxy" / "exposure_proxy_by_structure.csv")) if r["species"] == "NOx"}
                row["hybrid_whole_network"] = {
                    "fuel_vs_p2p": t["hybrid"]["fuel_kg"] / t["p2p"]["fuel_kg"] - 1.0,
                    "proxy_R25_vs_p2p": px[("hybrid", 25)] / px[("p2p", 25)] - 1.0,
                    "hs_fuel_vs_p2p": t["hub_spoke"]["fuel_kg"] / t["p2p"]["fuel_kg"] - 1.0,
                    "p2p_fuel_kg": t["p2p"]["fuel_kg"], "hybrid_fuel_kg": t["hybrid"]["fuel_kg"],
                    "p2p_proxy_R25": px[("p2p", 25)], "hybrid_proxy_R25": px[("hybrid", 25)],
                    "connected_passenger_share_of_decision_set": json.loads((hyb / "manifest.json").read_text())["parameters"]["hybrid"]["decision_set"]["connected_passenger_share"]}
            res["rows"].append(row)
            (out / "rules" / f"{mode}_{variant}_fuel_led.json").write_text(json.dumps(spec, indent=1, allow_nan=False) + "\n", encoding="utf-8")
            scan_rows += [{"mode": mode, "variant": variant, "T_nm": t, "fuel_change_vs_all_nonstop": y} for t, y in zip(TS, curve)]
    (out / f"results{a.tag}.json").write_text(json.dumps(res, indent=1, allow_nan=False) + "\n", encoding="utf-8")
    pd.DataFrame(scan_rows).to_csv(out / f"scan{a.tag}.csv", index=False, float_format="%.9g")
    # compact table
    L = ["| mode | variant | edge | P2P step above/below edge | best T | saving at best T | refitted threshold (nm) | refitted rule fuel / proxy R25 (attributed) | hybrid whole network fuel / proxy R25 |", "|---|---|---|---|---|---|---|---|---|---|"]
    for r in res["rows"]:
        h = r.get("hybrid_whole_network")
        L.append(f"| {r['mode']} | {r['variant']} | {r['edge_nm']:g} | {r['p2p_fuel_per_paxnm_step']['at_variant_edge']:.3f} | {r['scan_best_T_nm']:g} | "
                 f"{100 * r['scan_best_change']:+.2f} % | {r['scan_distance_only']['best_T_nm']:g} / {100 * r['scan_distance_only']['best_change']:+.2f} % | {', '.join(f'{x:g}' for x in r['refitted_fuel_led']['distance_thresholds_nm'])} | "
                 f"{100 * r['refitted_fuel_led']['attributed_fuel_vs_all_nonstop']:+.2f} % / {100 * r['refitted_fuel_led']['attributed_proxy_R25_vs_all_nonstop']:+.2f} % | "
                 + (f"{100 * h['fuel_vs_p2p']:+.2f} % / {100 * h['proxy_R25_vs_p2p']:+.2f} %" if h else "n/a") + " |")
    L += ["", "NW-61 conditions tree on fuel (`conditions.analyse`), distance split(s) in nm by weighting (passengers / stake / markets); base edges and shifted edges:", "",
          "| mode | variant | passengers | stake | markets | nonstop-lower pax share |", "|---|---|---|---|---|---|"]
    for r in res["rows"]:
        c = r["conditions_fuel_tree"]
        f = lambda h: ", ".join(f"{x:g}" for x in c[h]["distance_thresholds_nm"]) or "none" if h in c else "n/a"
        L.append(f"| {r['mode']} | {r['variant']} | {f('passengers')} | {f('stake')} | {f('markets')} | {100 * r['nonstop_lower_pax_share']:.2f} % |")
    (out / f"results_table{a.tag}.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main())
