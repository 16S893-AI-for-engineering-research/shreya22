"""
hybrid_results.py (NW-62): turn the scratch full-pipeline hybrid runs into the committed results of data/hybrid/.

    uv run --directory project -p 3.11 python scripts/hybrid_results.py [--runs /tmp/nw62] [--band /tmp/nw62/band] [--out ../data/hybrid]

Inputs (not committed; commands in data/hybrid/README.md): <runs>/run-<name>/ pipeline runs made with
``cli pipeline --structure hybrid`` plus ``cli exposure-proxy`` (subdirectory proxy/), <band>/mt-<variant>/ market tables of the
band-edge variants, and the committed NW-59 market tables and NW-61 rules.  Outputs: points.csv, gap.csv, results.json,
tradeoff.{svg,png}, band_edges.json, band_edge_scan.{svg,png}, results_tables.md, runs/<name>.json (compact manifests),
routes/<name>.csv.gz (hybrid_routes.csv of the headline runs).  Every 'proxy' number is the ADR 0013 interim NOx proxy.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import pathlib
import sys

import numpy as np
import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "project" / "src"))
import conditions as C  # noqa: E402
import hybrid_report as hr  # noqa: E402

# name -> (group, table, rule file, outside, label)
RUNS = {
    "observed_fuel_led": ("headline", "observed", "data/conditions/hybrid_rules/observed_fuel_led.json", "p2p", "fuel-led hybrid"),
    "observed_both_axes": ("headline", "observed", "data/conditions/hybrid_rules/observed_both_axes.json", "p2p", "both-axes hybrid"),
    "responsive_fuel_led": ("responsive", "responsive", "data/conditions/hybrid_rules/responsive_fuel_led.json", "p2p",
                            "fuel-led hybrid (responsive gauge)"),
    "observed_fuel_led_hsout": ("outside_hs", "observed", "data/conditions/hybrid_rules/observed_fuel_led.json", "hs",
                                "fuel-led hybrid, outside = hub-and-spoke"),
    "always_nonstop_hsout": ("outside_hs", "observed", "data/hybrid/rules/always_nonstop.json", "hs",
                             "reference: never connect, outside = hub-and-spoke"),
    "bandedge_e1500_1250": ("band_edges", "e1500_1250", "data/hybrid/rules/bandedge_e1500_1250_fuel_led.json", "p2p",
                            "1,500 edge -> 1,250 nm (rule refitted)"),
    "bandedge_e1500_1750": ("band_edges", "e1500_1750", "data/hybrid/rules/bandedge_e1500_1750_fuel_led.json", "p2p",
                            "1,500 edge -> 1,750 nm (rule refitted)"),
    "bandedge_scale0.833": ("band_edges", "scale0.833", "data/hybrid/rules/bandedge_scale0.833_fuel_led.json", "p2p",
                            "all edges x 5/6 (rule refitted)"),
    "bandedge_scale1.167": ("band_edges", "scale1.167", "data/hybrid/rules/bandedge_scale1.167_fuel_led.json", "p2p",
                            "all edges x 7/6 (rule refitted)"),
}
GAUGE = {"headline": "observed", "responsive": "responsive", "outside_hs": "observed", "band_edges": "observed"}
METRICS = [("fuel_kg", "fuel"), ("nox_kg", "NOx (all phases)"), ("proxy_NOx_R10", "PROXY R10"), ("proxy_NOx_R25", "PROXY R25"),
           ("proxy_NOx_R50", "PROXY R50")]
HEADLINE_RUNS = ("observed_fuel_led", "observed_both_axes")


def sha(path) -> str:
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def proxies(run: pathlib.Path) -> dict:
    out = {}
    for r in csv.DictReader(open(run / "proxy" / "exposure_proxy_by_structure.csv")):
        if r["species"] == "NOx":
            out[(r["structure"], int(float(r["radius_km"])))] = float(r["proxy_kg_person"])
    return out


def run_values(run: pathlib.Path) -> dict:
    """{structure: {metric: value}} from the run's own outputs (pipeline_totals.json, exposure proxy)."""
    t = json.loads((run / "pipeline_totals.json").read_text())
    px = proxies(run)
    out = {}
    for st in ("p2p", "hub_spoke", "hybrid"):
        out[st] = {"fuel_kg": t[st]["fuel_kg"], "nox_kg": t[st]["nox_kg"], "flights": t[st]["flights"],
                   "passengers": t[st]["passengers"], "passenger_legs": t[st]["passenger_legs"],
                   **{f"proxy_NOx_R{r}": px[(st, r)] for r in (10, 25, 50)}}
    return out


def leg_gap(run: pathlib.Path) -> dict:
    """Where the whole-network hybrid differs from the leg-level construction 'every market pays the per-passenger fuel of
    each leg in the network its route was taken from' (which equals the attributed prediction, checked by the gap table).
    A leg 'differs' when the hybrid's fuel on it differs from that construction by more than 1e-6 relative."""
    seg = pd.read_csv(run / "segments.csv", usecols=["structure", "origin", "dest", "passengers", "fuel_kg"])
    net = {k: g.set_index(["origin", "dest"]) for k, g in seg.groupby("structure")}
    hr_ = pd.read_csv(run / "hybrid_routes.csv", usecols=["passengers", "route_from", "route"])
    pred, unpriced = {}, set()
    for src, name in (("p2p", "p2p"), ("hs", "hub_spoke")):
        n = net[name]
        per_pax = (n["fuel_kg"] / n["passengers"]).to_dict()
        for pax, route in zip(hr_.loc[hr_.route_from == src, "passengers"], hr_.loc[hr_.route_from == src, "route"]):
            path = route.split(">")
            for a, b in zip(path, path[1:]):
                if (a, b) not in per_pax:                  # unpriced leg (no aircraft mix anywhere): no fuel in any network
                    unpriced.add((a, b))
                    continue
                pred[(a, b)] = pred.get((a, b), 0.0) + pax * per_pax[(a, b)]
    H = net["hybrid"]
    df = pd.DataFrame({"act": H["fuel_kg"], "pred": pd.Series(pred)}).fillna(0.0)
    df["d"] = df["act"] - df["pred"]
    diff = df["d"].abs() > 1e-6 * df["pred"].abs().clip(lower=1.0)
    hyb_pp = (H["fuel_kg"] / H["passengers"])
    cls = {}
    for tag, name in (("equals_p2p_per_passenger_cost", "p2p"), ("equals_hs_per_passenger_cost", "hub_spoke")):
        n = net[name]
        pp = (n["fuel_kg"] / n["passengers"]).reindex(df.index)
        cls[tag] = np.isclose(hyb_pp.reindex(df.index), pp, rtol=1e-9)
    eq_p, eq_h = cls["equals_p2p_per_passenger_cost"], cls["equals_hs_per_passenger_cost"]
    out = {"unpriced_legs_skipped": len(unpriced), "legs": int(len(df)), "legs_differing": int(diff.sum()), "total_diff_kg": float(df["d"].sum()),
           "sum_abs_diff_kg": float(df["d"].abs().sum()), "total_diff_rel": float(df["d"].sum() / df["pred"].sum())}
    for tag, m in (("hybrid_leg_costs_like_p2p", eq_p), ("hybrid_leg_costs_like_hs", eq_h & ~eq_p),
                   ("neither", ~eq_p & ~eq_h)):
        k = diff & m
        out[tag] = {"legs": int(k.sum()), "diff_kg": float(df.loc[k, "d"].sum())}
    return out


def table_path(kind: str, band: pathlib.Path) -> pathlib.Path:
    if kind in ("observed", "responsive"):
        return ROOT / "data" / "market" / f"national-2019Q1-{kind}" / "market_table.csv.gz"
    return band / f"mt-{kind}" / "market_table.csv.gz"


def _pc(x, nd=2):
    return f"{100 * x:+.{nd}f} %"


def write_tables(out: pathlib.Path, results: dict, be: dict, pts: pd.DataFrame) -> None:
    L = ["# NW-62 results tables (generated by scripts/hybrid_results.py; every number is in results.json / band_edges.json)", "",
         "PROXY = interim NOx population-proximity proxy (ADR 0013): near-ground NOx kg x persons within R km. Not exposure, not health burden.",
         "Changes are against the same run's own point-to-point network. Headline = observed gauge (ADR 0015 update); other groups are sensitivity.", ""]
    L += ["## Hybrid networks, whole-network reruns", "",
          "| run | group | connected (decision-set pax) | fuel | NOx all phases | PROXY R10 | PROXY R25 | PROXY R50 |", "|---|---|---|---|---|---|---|---|"]
    for n, r in results.items():
        h = r["hybrid_vs_p2p"]
        L.append(f"| {n} | {r['group']} | {_pc(r['decision_set']['connected_passenger_share'], 1).replace('+', '')} | " + " | ".join(
            _pc(h[m]) for m in ("fuel_kg", "nox_kg", "proxy_NOx_R10", "proxy_NOx_R25", "proxy_NOx_R50")) + " |")
    L += ["", "Hub-and-spoke, same runs, for scale (against point-to-point):", "", "| run | fuel | NOx all phases | PROXY R25 |", "|---|---|---|---|"]
    for n in ("observed_fuel_led", "responsive_fuel_led", "bandedge_e1500_1250", "bandedge_e1500_1750", "bandedge_scale0.833", "bandedge_scale1.167"):
        h = results[n]["hub_spoke_vs_p2p"]
        L.append(f"| {n} | {_pc(h['fuel_kg'], 1)} | {_pc(h['nox_kg'], 1)} | {_pc(h['proxy_NOx_R25'], 1)} |")
    L += ["", "## Whole-network hybrid vs the attributed prediction (conditions.apply_rules_json on the NW-59 market table of the same configuration)", "",
          "gap = (actual - predicted) / predicted of the hybrid total; effect = change against point-to-point.", "",
          "| run | metric | predicted effect | actual effect | gap (relative to predicted total) | gap / effect |", "|---|---|---|---|---|---|"]
    for n, r in results.items():
        for m, lab in METRICS:
            g = r["gap"][m]
            L.append(f"| {n} | {lab} | {_pc(g['predicted_vs_p2p'], 3)} | {_pc(g['actual_vs_p2p'], 3)} | {g['gap_rel']:+.2e} | {g['gap_share_of_effect']:+.4f} |")
    L += ["", "## Where the gap sits (fuel; legs whose hybrid fuel differs from 'each market pays the per-passenger fuel of each leg in the network its route was taken from' by more than 1e-6)", "",
          "| run | legs | legs differing | total difference (kg) | hybrid leg costs like p2p (legs, kg) | like hub-and-spoke (legs, kg) | like neither (legs, kg) |", "|---|---|---|---|---|---|---|"]
    for n, r in results.items():
        g = r["leg_gap"]
        L.append(f"| {n} | {g['legs']} | {g['legs_differing']} | {g['total_diff_kg']:.4g} | {g['hybrid_leg_costs_like_p2p']['legs']}, {g['hybrid_leg_costs_like_p2p']['diff_kg']:.4g} | "
                 f"{g['hybrid_leg_costs_like_hs']['legs']}, {g['hybrid_leg_costs_like_hs']['diff_kg']:.4g} | {g['neither']['legs']}, {g['neither']['diff_kg']:.4g} |")
    L += ["", "## Band-edge check (observed gauge): fuel scan and refitted rules", "",
          "| variant | 1,500 edge moved to | P2P fuel (Mt) | best distance cut-off T (scan) | saving at best T | saving at T = 1,500 | refitted fuel_led distance threshold | its attributed fuel / PROXY R25 vs all-nonstop | both_axes connects |",
          "|---|---|---|---|---|---|---|---|---|"]
    fits = {(f["variant"], f["rule"]): f for f in be["fits"]}
    p2p_fuel = {"base": results["observed_fuel_led"]["values"]["p2p"]["fuel_kg"]}
    for v, nm in (("e1500_1250", "bandedge_e1500_1250"), ("e1500_1750", "bandedge_e1500_1750"), ("scale0.833", "bandedge_scale0.833"), ("scale1.167", "bandedge_scale1.167")):
        p2p_fuel[v] = results[nm]["values"]["p2p"]["fuel_kg"]
    for v, r in be["variants"].items():
        f, b = fits[(v, "fuel_led")], fits[(v, "both_axes")]
        L.append(f"| {v} | {r['edge_nm']:g} nm | {p2p_fuel[v] / 1e9:.3f} | {r['scan_best_T_nm']:g} nm | {_pc(r['scan_best_change'])} | {_pc(r['scan_change_at_1500'])} | "
                 f"{', '.join(f'{x:g}' for x in f['distance_thresholds_nm'])} nm | {_pc(f['attributed_fuel_vs_all_nonstop'])} / {_pc(f['attributed_proxy_R25_vs_all_nonstop'])} | "
                 f"{_pc(b['connect_pax_share_of_decision_set'], 2).replace('+', '')} of decision-set pax |")
    L += ["", "Same markets (nonstop in the point-to-point network in both the base and the shifted run), change in attributed point-to-point fuel after the shift:", "",
          "| variant | 1,000-1,250 nm | 1,250-1,500 nm | 1,500-1,750 nm | 1,750-2,000 nm | 2,000-2,500 nm |", "|---|---|---|---|---|---|"]
    for v, r in be["variants"].items():
        if v == "base":
            continue
        L.append(f"| {v} | " + " | ".join(f"{_pc(b['p2p_fuel_change_same_markets'])}" for b in r["same_markets_vs_base_by_distance_bin"]) + " |")
    (out / "results_tables.md").write_text("\n".join(L) + "\n", encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", default="/tmp/nw62")
    ap.add_argument("--band", default="/tmp/nw62/band")
    ap.add_argument("--out", default=str(ROOT / "data" / "hybrid"))
    args = ap.parse_args(argv)
    runs_dir, band, out = pathlib.Path(args.runs), pathlib.Path(args.band), pathlib.Path(args.out)
    (out / "runs").mkdir(parents=True, exist_ok=True)
    (out / "routes").mkdir(exist_ok=True)

    # ── per run: totals, gap against the attributed prediction ───────────────────────────────────────────────
    results, gap_rows, point_runs = {}, [], []
    tables = {}
    for name, (grp, tab, rule, outside, label) in RUNS.items():
        run = runs_dir / f"run-{name}"
        vals = run_values(run)
        manifest = json.loads((run / "manifest.json").read_text())
        hyb = manifest["parameters"]["hybrid"]
        rule_path = ROOT / rule
        if hyb["rule_sha256"] != sha(rule_path):
            raise SystemExit(f"{name}: the run's rule hash differs from {rule}")
        if hyb["outside"] != outside:
            raise SystemExit(f"{name}: run outside {hyb['outside']!r} != expected {outside!r}")
        if tab not in tables:
            tables[tab] = pd.read_csv(table_path(tab, band))
        d = tables[tab]
        spec = json.loads(rule_path.read_text())
        # the table must be this run's: both pure networks' totals agree with the run
        for m, key in (("fuel_kg", "fuel_kg"), ("proxy_NOx_R25", "proxy_NOx_R25"), ("nox_kg", "nox_kg")):
            for st, pre in (("p2p", "p2p"), ("hub_spoke", "hs")):
                a, b = float(d[f"{pre}_{m}"].sum()), vals[st][key]
                if abs(a - b) > 1e-8 * abs(b):
                    raise SystemExit(f"{name}: market table {tab} {pre}_{m} total {a!r} != run {b!r}")
        gp = hr.gap_report(d, spec, {m: (vals["hybrid"][m], vals["p2p"][m]) for m, _ in METRICS}, outside=outside)
        for m, lab in METRICS:
            g = gp[m]
            gap_rows.append({"run": name, "group": grp, "gauge": GAUGE[grp], "metric": m, "metric_label": lab,
                             "p2p": vals["p2p"][m], "hub_spoke": vals["hub_spoke"][m], "hybrid": vals["hybrid"][m],
                             "predicted": g["predicted"], "gap_abs": g["gap_abs"], "gap_rel": g["gap_rel"],
                             "predicted_vs_p2p": g["predicted_vs_p2p"], "actual_vs_p2p": g["actual_vs_p2p"],
                             "gap_share_of_effect": g["gap_share_of_effect"]})
        lg = leg_gap(run)
        results[name] = {"leg_gap": lg, "group": grp, "gauge": GAUGE[grp], "label": label, "rule_file": rule, "rule_sha256": hyb["rule_sha256"],
                         "outside": outside, "decision_set": hyb["decision_set"], "values": vals,
                         "hybrid_vs_p2p": {m: vals["hybrid"][m] / vals["p2p"][m] - 1.0 for m, _ in METRICS},
                         "hub_spoke_vs_p2p": {m: vals["hub_spoke"][m] / vals["p2p"][m] - 1.0 for m, _ in METRICS},
                         "gap": gp}
        # compact manifest: the run's hybrid block and inputs, not the species/engine tables
        (out / "runs" / f"{name}.json").write_text(json.dumps({
            "inputs": manifest["inputs"], "hubs_n": len(manifest["hubs"]), "p2p_rule": manifest["p2p_rule"],
            "parameters": {k: v for k, v in manifest["parameters"].items() if k not in ("hybrid", "species")},
            "hybrid": {k: v for k, v in hyb.items() if k != "rule"}, "outputs_sha256": {k: v["sha256"] for k, v in manifest["outputs"].items()},
            "coverage_legs": manifest["coverage"]["legs"],
            "totals": {st: {k: v for k, v in vals[st].items()} for st in vals}}, indent=1) + "\n", encoding="utf-8")
        if name in HEADLINE_RUNS:
            with open(run / "hybrid_routes.csv", "rb") as f, gzip.GzipFile(filename="", mode="wb", fileobj=open(out / "routes" / f"{name}.csv.gz", "wb"), mtime=0) as g:
                g.write(f.read())
        seen = {(p["run"], p["structure"]) for p in point_runs}
        for st in ("p2p", "hub_spoke"):
            if (name, st) in seen:
                continue
            point_runs.append({"run": name, "group": grp, "structure": st, "label": st, "gauge": GAUGE[grp],
                               "fuel_kg": vals[st]["fuel_kg"], "proxy_NOx_R25": vals[st]["proxy_NOx_R25"]})
        point_runs.append({"run": name, "group": grp, "structure": "hybrid", "label": label, "gauge": GAUGE[grp],
                           "fuel_kg": vals["hybrid"]["fuel_kg"], "proxy_NOx_R25": vals["hybrid"]["proxy_NOx_R25"]})

    pts = hr.tradeoff_points(point_runs)
    pts.to_csv(out / "points.csv", index=False, float_format="%.9g")
    pd.DataFrame(gap_rows).to_csv(out / "gap.csv", index=False, float_format="%.9g")
    fig = hr.tradeoff_figure(pts, annotate=["fuel-led hybrid", "both-axes hybrid"])
    hr.save_figure(fig, out / "tradeoff")
    (out / "results.json").write_text(json.dumps({
        "label": "NW-62 full-pipeline hybrid networks, national Q1 2019. 'proxy' = interim NOx population-proximity proxy "
                 "(ADR 0013, R in km), not exposure, not health burden. Headline = observed gauge (ADR 0015 update); "
                 "responsive and the other groups are labelled sensitivity.", "runs": results}, indent=1, allow_nan=False) + "\n",
        encoding="utf-8")

    # ── band-edge study ──────────────────────────────────────────────────────────────────────────────────────
    edges = {"base": 1500.0, "e1500_1250": 1250.0, "e1500_1750": 1750.0, "scale0.833": 1250.0, "scale1.167": 1750.0}
    ts = [float(t) for t in range(900, 2651, 50)]
    be = {"label": "NW-62: is the ~1,500 nm threshold an artefact of the band edges (ADR 0009 construction / NW-56 leg fill)? "
                   "Observed gauge, national Q1 2019, one full pipeline run + market table per edge variant; the rule is refitted on "
                   "each variant (scripts/hybrid_band_edges.py fit) and the committed base rule is transferred. PROXY = ADR 0013 NOx proxy.",
          "variants": {}, "fits": json.loads((out / "band_edges_fits.json").read_text())["rows"]}
    base_tab = pd.read_csv(band / "mt-base" / "market_table.csv.gz").set_index(["origin", "dest"])
    curves = {}
    for v, e in edges.items():
        d = pd.read_csv(band / f"mt-{v}" / "market_table.csv.gz")
        ds = C.decision_set(d)
        curves[v] = (ts, hr.threshold_scan(d, ts, "fuel_kg", ppd_max=86.2222, detour_max=1.0463))
        best = int(np.argmin(curves[v][1]))
        near = [t for t, y in zip(ts, curves[v][1]) if y <= min(curves[v][1]) + 0.005]       # within 0.5 percentage points of the best
        row = {"edge_nm": e, 
               "decision_set_markets": int(len(ds)), "decision_set_pax_share": float(ds.passengers.sum() / d.passengers.sum()),
               "network_hs_over_p2p": {"fuel": float(d.hs_fuel_kg.sum() / d.p2p_fuel_kg.sum()),
                                       "proxy_R25": float(d.hs_proxy_NOx_R25.sum() / d.p2p_proxy_NOx_R25.sum())},
               "scan_fixed_other_conditions": {"ppd_max": 86.2222, "detour_max": 1.0463},
               "scan_best_T_nm": ts[best], "scan_best_change": curves[v][1][best], "scan_T_within_0p5pp_of_best": [min(near), max(near)],
               "scan_change_at_1500": curves[v][1][ts.index(1500.0)]}
        if v != "base":
            x = d.set_index(["origin", "dest"])
            both = base_tab.index.intersection(x.index)
            bb, xx = base_tab.loc[both], x.loc[both]
            m = (bb.p2p_legs == 1) & (xx.p2p_legs == 1)
            bins = []
            for lo, hi in ((1000, 1250), (1250, 1500), (1500, 1750), (1750, 2000), (2000, 2500)):
                s = m & (bb.distance_nm >= lo) & (bb.distance_nm < hi)
                chg = (np.abs(xx.p2p_fuel_kg[s] / bb.p2p_fuel_kg[s] - 1) > 1e-9)
                bins.append({"bin_nm": [lo, hi], "markets_nonstop_in_both": int(s.sum()),
                             "p2p_fuel_change_same_markets": float(xx.p2p_fuel_kg[s].sum() / bb.p2p_fuel_kg[s].sum() - 1),
                             "hs_fuel_change_same_markets": float(xx.hs_fuel_kg[s].sum() / bb.hs_fuel_kg[s].sum() - 1),
                             "share_markets_p2p_fuel_changed": float(chg.mean())})
            row["same_markets_vs_base_by_distance_bin"] = bins
        be["variants"][v] = row
    # where does the step in point-to-point fuel per passenger-nm at the band edge come from?  by the source of the leg's aircraft mix
    step = {"definition": "fuel per passenger-nm of point-to-point NONSTOP markets (attributed, observed gauge) in [x, x+100) divided by "
                          "[x-100, x), x = each variant's own band edge and the two other candidate edges; mix source = segments.csv "
                          "mix_source of the market's own leg (t100 = an observed T-100 segment, origin_band = priced from the origin's "
                          "pool of the same stage-length band, ADR 0009)", "variants": {}}
    for v in ("base", "e1500_1250", "e1500_1750"):
        seg = pd.read_csv(runs_dir / f"run-bandedge_{v}" / "segments.csv" if v != "base" else runs_dir / "run-observed_fuel_led" / "segments.csv",
                          usecols=["structure", "origin", "dest", "passengers", "fuel_kg", "mix_source"])
        seg = seg[seg.structure == "p2p"]
        mt = pd.read_csv(band / f"mt-{v}" / "market_table.csv.gz", usecols=["origin", "dest", "distance_nm", "passengers", "p2p_legs", "p2p_fuel_kg"])
        allm = mt[mt.p2p_legs == 1]
        legs = allm.merge(seg[["origin", "dest", "mix_source"]], on=["origin", "dest"])
        rows = {}
        for x in (1250, 1500, 1750):
            def rat(q, fuel, pax):
                lo, hi = q[(q.distance_nm >= x - 100) & (q.distance_nm < x)], q[(q.distance_nm >= x) & (q.distance_nm < x + 100)]
                f = lambda z: float(z[fuel].sum() / (z[pax] * z.distance_nm).sum()) if len(z) > 5 else None
                a, b = f(lo), f(hi)
                return {"ratio": (b / a) if a and b else None, "n_below": int(len(lo)), "n_above": int(len(hi))}
            rows[str(x)] = {"all_p2p_nonstop_markets": rat(allm, "p2p_fuel_kg", "passengers"),
                            "mix_source_t100": rat(legs[legs.mix_source == "t100"], "p2p_fuel_kg", "passengers"),
                            "mix_source_origin_band": rat(legs[legs.mix_source == "origin_band"], "p2p_fuel_kg", "passengers")}
        step["variants"][v] = {"edge_nm": edges[v], "at_x_nm": rows}
    be["step_at_band_edge"] = step
    be["hybrid_full_pipeline"] = {n: {"variant": RUNS[n][1], "hybrid_vs_p2p": results[n]["hybrid_vs_p2p"], "gap_fuel_rel": results[n]["gap"]["fuel_kg"]["gap_rel"],
                                      "connected_passenger_share": results[n]["decision_set"]["connected_passenger_share"]}
                                  for n in RUNS if RUNS[n][0] == "band_edges"}
    be["hybrid_full_pipeline"]["observed_fuel_led"] = {"variant": "base", "hybrid_vs_p2p": results["observed_fuel_led"]["hybrid_vs_p2p"],
                                                       "gap_fuel_rel": results["observed_fuel_led"]["gap"]["fuel_kg"]["gap_rel"],
                                                       "connected_passenger_share": results["observed_fuel_led"]["decision_set"]["connected_passenger_share"]}
    (out / "band_edges.json").write_text(json.dumps(C.strip_arrays(be), indent=1, allow_nan=False) + "\n", encoding="utf-8")
    hr.save_figure(hr.threshold_figure(curves, {v: edges[v] for v in curves}), out / "band_edge_scan")
    pd.DataFrame([{"variant": v, "T_nm": t, "fuel_change_vs_all_nonstop": y} for v, (tt, yy) in curves.items() for t, y in zip(tt, yy)]
                 ).to_csv(out / "band_edge_scan.csv", index=False, float_format="%.9g")
    write_tables(out, results, be, pts)
    print("wrote", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
