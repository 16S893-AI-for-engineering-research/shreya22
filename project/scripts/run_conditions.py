"""
run_conditions.py (NW-61): conditions table, figures, interpretable rules, hybrid-rule JSON and robustness.

    uv run --directory project -p 3.11 python scripts/run_conditions.py [--scratch /tmp/nw61] [--out ../data/conditions]

Inputs: the committed NW-59 market tables (data/market/national-2019Q1-{observed,responsive}); for the robustness
table, scratch market tables written by scripts/conditions_variants.py (mt-<variant>-<gauge>/market_table.csv.gz).
Variants whose scratch table is missing are listed as 'not run', never dropped silently.

Everything the PROXY columns say is the interim population-proximity proxy of ADR 0013: not exposure, not health burden.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys

import numpy as np
import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "project" / "src"))
import conditions as C  # noqa: E402

GAUGES = ("observed", "responsive")
VARIANTS = [  # (name, label, gauges)
    ("base", "base (NW-59 tables)", GAUGES),
    ("lfoff", "load-factor and seats guard off (NW-57)", GAUGES),
    ("bias_pd15", "fuel/NOx bias +15 % per departure (NW-46)", GAUGES),
    ("top26", "hubs = top-26 airports by demand (same count as 2019 hubs)", GAUGES),
    ("top10", "hubs = top-10 airports by demand", GAUGES),
    ("scale0.5", "gauge elasticities x0.5 (NW-60)", ("responsive",)),
    ("scale1.5", "gauge elasticities x1.5 (NW-60)", ("responsive",)),
]


def sha(path) -> str:
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def load_table(path) -> pd.DataFrame:
    return pd.read_csv(path)


def dump(path, obj) -> None:
    pathlib.Path(path).write_text(json.dumps(C.strip_arrays(obj), indent=1, sort_keys=False, allow_nan=False) + "\n",
                                  encoding="utf-8")


def pct(x, nd=1) -> str:
    return "n/a" if x is None or (isinstance(x, float) and not np.isfinite(x)) else f"{100 * x:.{nd}f}%"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scratch", default="/tmp/nw61")
    ap.add_argument("--out", default=str(ROOT / "data" / "conditions"))
    ap.add_argument("--base-dir", default=str(ROOT / "data" / "market"))
    args = ap.parse_args(argv)
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "hybrid_rules").mkdir(exist_ok=True)
    scratch = pathlib.Path(args.scratch)

    tables = {g: load_table(pathlib.Path(args.base_dir) / f"national-2019Q1-{g}" / "market_table.csv.gz") for g in GAUGES}
    inputs = {g: {"path": f"data/market/national-2019Q1-{g}/market_table.csv.gz",
                  "sha256": sha(pathlib.Path(args.base_dir) / f"national-2019Q1-{g}" / "market_table.csv.gz")} for g in GAUGES}

    # ── conditions tables, figures ───────────────────────────────────────────────────────────────────────────────
    for g, d in tables.items():
        C.conditions_table(d).round(6).to_csv(out / f"conditions_table_{g}.csv", index=False, float_format="%.6g")
    hd = C.heatmap_data(tables)
    hd.to_csv(out / "heatmap_data.csv", index=False, float_format="%.9g")
    C.save_figure(C.heatmap_figure(tables), out / "heatmap_distance_demand")
    C.save_figure(C.tradeoff_figure(tables), out / "tradeoff_scatter")
    quad = {g: C.quadrant_shares(d) for g, d in tables.items()}

    # ── rules ────────────────────────────────────────────────────────────────────────────────────────────────────
    summary = {"label": "NW-61 conditions map. Proxy = interim NOx population-proximity proxy (ADR 0013), not exposure, "
                        "not health burden. Attribution = average cost per passenger (ADR 0014).",
               "inputs": inputs, "decision_set": "routing_case == p2p_nonstop_hs_connecting",
               "quadrants_pax_share": quad, "rules": {}}
    metrics = {"fuel": C.FUEL, "proxy_R25": C.proxy_metric(25)}
    for g, d in tables.items():
        summary["rules"][g] = {}
        for tag, m in metrics.items():
            res = C.analyse(d, m, label=g)
            summary["rules"][g][tag] = res
    dump(out / "rules_summary.json", summary)

    # ── candidate hybrids for NW-62 ──────────────────────────────────────────────────────────────────────────────
    index = {"label": "Candidate market-level hybrid rules for NW-62 (ADR 0014). Fitted to average-cost attribution; "
                      "the responsive-gauge attribution differs from marginal by a median 3-13 % (max about 50 %) per "
                      "market (NW-59), so each rule is a CANDIDATE to be evaluated with the full pipeline, not a result. "
                      "'proxy' = interim NOx population-proximity proxy (ADR 0013).",
             "format": "each file in hybrid_rules/ has features, leaves[{if:[{feature,op,threshold}], nonstop}]; a market "
                       "with routing_case p2p_nonstop_hs_connecting is built nonstop when its leaf says nonstop=true, "
                       "otherwise it takes its hub-and-spoke routing. Evaluate with conditions.apply_rules_json.",
             "intent": "gauge responsive is the ADR 0015 intent; observed is shown alongside.", "candidates": []}
    cands_all = {}
    for g, d in tables.items():
        cands = C.candidate_hybrids(d, gauge_label=g)
        cands_all[g] = cands
        for name, c in cands.items():
            spec = dict(c["rules_json"])
            spec["gauge"] = g
            spec["scores_on_fit_data"] = {k: c[k] for k in ("fuel", "proxy", "connect_pax_share", "connect_pax_share_cv",
                                                            "connect_market_share")}
            spec["tree_text"] = c["tree_text"]
            fn = f"hybrid_rules/{g}_{name}.json"
            dump(out / fn, spec)
            index["candidates"].append({"file": fn, "gauge": g, "name": name, "description": c["description"],
                                        "connect_pax_share_of_decision_set": c["connect_pax_share"],
                                        "fuel_vs_all_nonstop": c["fuel"]["rule_vs_all_p2p"],
                                        "proxy_vs_all_nonstop": c["proxy"]["rule_vs_all_p2p"],
                                        "fuel_vs_all_nonstop_cv": c["fuel"]["rule_vs_all_p2p_cv"],
                                        "proxy_vs_all_nonstop_cv": c["proxy"]["rule_vs_all_p2p_cv"]})
    dump(out / "hybrid_rules" / "index.json", index)

    # ── robustness ───────────────────────────────────────────────────────────────────────────────────────────────
    rob = {"label": "NW-61 robustness (AC3): boundaries refitted on each national variant and the base-case rules "
                    "transferred. Proxy = interim NOx proxy, R = 25 km unless stated.", "variants": []}
    for name, label, gauges in VARIANTS:
        for g in gauges:
            if name == "base":
                d, src = tables[g], inputs[g]["path"]
            else:
                p = scratch / f"mt-{name}-{g}" / "market_table.csv.gz"
                if not p.exists():
                    rob["variants"].append({"variant": name, "label": label, "gauge": g, "status": "not run (no scratch table)"})
                    continue
                d, src = load_table(p), f"scratch mt-{name}-{g} (regenerate with scripts/conditions_variants.py)"
            row = {"variant": name, "label": label, "gauge": g, "status": "run", "source": src,
                   "network_hs_over_p2p": {"fuel": float(d.hs_fuel_kg.sum() / d.p2p_fuel_kg.sum()),
                                           "proxy_R25": float(d.hs_proxy_NOx_R25.sum() / d.p2p_proxy_NOx_R25.sum())},
                   "decision_set_pax_share": float(d.loc[d.routing_case == C.NS, "passengers"].sum() / d.passengers.sum()),
                   "metrics": {}}
            for tag, m in (("fuel", C.FUEL), ("proxy_R10", C.proxy_metric(10)), ("proxy_R25", C.proxy_metric(25)),
                           ("proxy_R50", C.proxy_metric(50))):
                spec = None
                if tag == "fuel":
                    spec = json.loads((out / "hybrid_rules" / f"{g}_fuel_led.json").read_text())
                elif tag == "proxy_R25":
                    spec = json.loads((out / "hybrid_rules" / f"{g}_both_axes.json").read_text())
                row["metrics"][tag] = C.variant_summary(d, m, spec, label=f"{name}/{g}")
            row["base_hybrids_transfer"] = {k: C.transfer_report(d, json.loads((out / "hybrid_rules" / f"{g}_{k}.json").read_text()))
                                            for k in ("fuel_led", "both_axes")}
            row["refit_candidates"] = {k: {kk: v[kk] for kk in ("tree_text", "connect_pax_share", "connect_pax_share_cv")} |
                                       {"fuel": v["fuel"], "proxy": v["proxy"]}
                                       for k, v in C.candidate_hybrids(d, gauge_label=f"{name}/{g}").items()}
            rob["variants"].append(row)
    dump(out / "robustness.json", rob)
    write_markdown(out, summary, rob, cands_all)
    return 0


def write_markdown(out: pathlib.Path, summary, rob, cands_all) -> None:
    L = ["# NW-61 results tables (generated by `project/scripts/run_conditions.py`)", "",
         "Proxy = interim NOx population-proximity proxy (ADR 0013), not exposure and not health burden. Attribution = "
         "average cost per passenger (ADR 0014).", ""]
    L += ["## Decision set and trade-off quadrants (passenger shares of decision-set markets)", "",
          "| gauge | decision-set markets | share of all passengers | P2P lower on both | HS lower fuel, P2P lower proxy | "
          "P2P lower fuel, HS lower proxy | HS lower on both |", "|---|---|---|---|---|---|---|"]
    for g, q in summary["quadrants_pax_share"].items():
        r = summary["rules"][g]["fuel"]
        L.append(f"| {g} | {r['n_markets_decision_set']:,} | {pct(r['decision_set_pax_share_of_all'])} | {pct(q['both_p2p'])} | "
                 f"{pct(q['fuel_hs_proxy_p2p'])} | {pct(q['fuel_p2p_proxy_hs'])} | {pct(q['both_hs'])} |")
    L += ["", "## Single-metric rules (depth <= 3 tree and logistic on 4 features; passenger-weighted accuracy)", "",
          "Majority baseline = always predict the structure that wins more passengers. `stake` = fitted with weights "
          "|hs - p2p| (the cost of a wrong call); `passengers` = fitted with passenger weights; CV = 5-fold by market pair.", "",
          "| gauge | metric | fit weights | accuracy | CV accuracy | baseline | share of passengers where HS lower | "
          "HS-lower precision / recall | share of possible gain captured (CV) |", "|---|---|---|---|---|---|---|---|---|"]
    for g, byt in summary["rules"].items():
        for tag, r in byt.items():
            for how, t in r["tree"].items():
                L.append(f"| {g} | {tag} | tree/{how} | {pct(t['accuracy_pax_weighted'], 2)} | {pct(t['accuracy_pax_weighted_cv'], 2)} | "
                         f"{pct(t['baseline_pax_weighted'], 2)} | {pct(t['minority_pax_share'], 2)} | "
                         f"{pct(t['minority_precision'], 0)} / {pct(t['minority_recall'], 0)} | "
                         f"{pct(t['oracle_gain_captured'], 0)} ({pct(t['oracle_gain_captured_cv'], 0)}) |")
            lg = r["logistic"]
            L.append(f"| {g} | {tag} | logistic (4 log features) | {pct(lg['accuracy_pax_weighted'], 2)} | "
                     f"{pct(lg['accuracy_pax_weighted_cv'], 2)} | {pct(lg['baseline_pax_weighted'], 2)} | | "
                     f"{pct(lg['minority_precision'], 0)} / {pct(lg['minority_recall'], 0)} | {pct(lg['oracle_gain_captured'], 0)} |")
    L += ["", "## Candidate hybrid rules (both axes scored; no exchange rate between fuel and proxy)", "",
          "Totals are attributed totals over the decision set (average cost per passenger), relative to building every "
          "decision-set market nonstop (the constructed point-to-point network). Not a network rerun (NW-62).", "",
          "| gauge | candidate | connected pax share | fuel vs all-nonstop (CV) | proxy vs all-nonstop (CV) | "
          "fuel oracle | proxy oracle |", "|---|---|---|---|---|---|---|"]
    for g, cands in cands_all.items():
        for name, c in cands.items():
            L.append(f"| {g} | {name} | {pct(c['connect_pax_share'], 2)} | {pct(c['fuel']['rule_vs_all_p2p'], 2)} "
                     f"({pct(c['fuel']['rule_vs_all_p2p_cv'], 2)}) | {pct(c['proxy']['rule_vs_all_p2p'], 2)} "
                     f"({pct(c['proxy']['rule_vs_all_p2p_cv'], 2)}) | {pct(c['fuel']['oracle_vs_all_p2p'], 1)} | "
                     f"{pct(c['proxy']['oracle_vs_all_p2p'], 1)} |")
    for g, cands in cands_all.items():
        for name, c in cands.items():
            L += ["", f"### {g} / {name}: {c['description']}", "", "```", c["tree_text"], "```"]
    L += ["", "## Robustness (AC3)", "",
          "Refit = depth-3 tree on the variant's own labels (stake-weighted). Transfer = the base-case hybrid rule scored on the "
          "variant's own attributed totals.", "",
          "| variant | gauge | network HS/P2P fuel | network HS/P2P proxy | P2P lower fuel (pax share) | P2P lower proxy R10 / R25 / R50 | "
          "fuel refit: root split | fuel refit accuracy vs baseline | base fuel_led rule: fuel vs all-nonstop / proxy vs all-nonstop |",
          "|---|---|---|---|---|---|---|---|---|"]
    for v in rob["variants"]:
        if v["status"] != "run":
            L.append(f"| {v['variant']} | {v['gauge']} | {v['status']} | | | | | | |")
            continue
        f = v["metrics"]["fuel"]
        root = f.get("tree_root")
        rs = f"{root['feature']} <= {root['threshold']:.4g}" if root else "no split (leaf only)"
        tr = v["base_hybrids_transfer"]["fuel_led"]
        L.append(f"| {v['variant']} | {v['gauge']} | {v['network_hs_over_p2p']['fuel']:.3f} | {v['network_hs_over_p2p']['proxy_R25']:.3f} | "
                 f"{pct(f['p2p_lower_pax_share'])} | {pct(v['metrics']['proxy_R10']['p2p_lower_pax_share'])} / "
                 f"{pct(v['metrics']['proxy_R25']['p2p_lower_pax_share'])} / {pct(v['metrics']['proxy_R50']['p2p_lower_pax_share'])} | "
                 f"{rs} | {pct(f.get('tree_accuracy_pax_weighted'))} vs {pct(f.get('baseline_pax_weighted'))} | "
                 f"{pct(tr['fuel']['rule_vs_all_p2p'], 2)} / {pct(tr['proxy']['rule_vs_all_p2p'], 2)} |")
    (out / "results_tables.md").write_text("\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
