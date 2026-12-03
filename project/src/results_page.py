"""
results_page.py - generated blocks of project-results.html (NW-64).

The page is hand-written HTML (structure, author placeholders) with GENERATED blocks between marker comments

    <!-- BEGIN:name -->  ...  <!-- END:name -->

that this module fills from the committed data directories.  Rerunning scripts/run_results.py after any of those directories
changes (for example the NW-63 band-edge outcome) updates the numbers, captions and tables; nothing between the markers is edited
by hand.  Everything air-quality is the ADR 0013 interim PROXY: the strings 'exposure' and 'health' occur only in the negations
checked by ``check_wording``.  No prose of the author is generated here: captions state what is plotted and where it came from.
"""
from __future__ import annotations

import html
import json
import math
import pathlib
import re
from typing import Dict, List, Mapping, Sequence

import pandas as pd

BLOCK = re.compile(r"(<!-- BEGIN:(?P<name>[a-z0-9\-]+) -->)(?P<body>.*?)(<!-- END:(?P=name) -->)", re.S)
ALLOWED_NEGATIONS = ("not exposure", "not health burden", "never exposure", "exposure proxy", "not exposure and not health burden",
                     "exposure or health", "population-weighted exposure", "health burden")


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def splice(page: str, blocks: Mapping[str, str]) -> str:
    """Replace the body of each generated block by ``blocks[name]``.  Every block of the page must be supplied and every supplied
    block must exist (a typo or a stale page raises); text outside the markers is returned byte for byte."""
    names = [m.group("name") for m in BLOCK.finditer(page)]
    if len(names) != len(set(names)):
        raise ValueError(f"duplicate block names in page: {sorted(n for n in names if names.count(n) > 1)}")
    if set(names) != set(blocks):
        raise ValueError(f"page blocks {sorted(set(names) - set(blocks))} not generated; generated blocks {sorted(set(blocks) - set(names))} "
                         f"not in the page")
    return BLOCK.sub(lambda m: f"{m.group(1)}\n{blocks[m.group('name')].strip()}\n{m.group(4)}", page)


def check_wording(text: str) -> None:
    """ADR 0013: air-quality numbers are called proxy; 'exposure'/'health' appear only inside an explicit negation or as the name of
    the later (adjoint) quantity.  Raises with the offending context."""
    low = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).lower()
    for m in re.finditer(r"exposure|health", low):
        ctx = low[max(0, m.start() - 40): m.end() + 40]
        if not any(a in low[max(0, m.start() - 30): m.end() + 30] for a in ALLOWED_NEGATIONS):
            raise ValueError(f"unqualified 'exposure'/'health' in generated text: ...{ctx}...")


# ── formatting ─────────────────────────────────────────────────────────────────────────────────────────────
def f(x: float, nd: int = 3) -> str:
    return f"{x:,.{nd}f}"


def pct(x: float, nd: int = 2, sign: bool = True) -> str:
    return f"{x:+.{nd}f}%" if sign else f"{x:.{nd}f}%"


def sci(x: float, nd: int = 3) -> str:
    return f"{x:.{nd}e}".replace("e+", "e").replace("e0", "e").replace("e-0", "e-")


def table(head: Sequence[str], rows: Sequence[Sequence[str]], *, caption: str, numeric_from: int = 1, cls: str = "results-table") -> str:
    th = "".join(f'<th scope="col"{"" if i < numeric_from else " class=num"}>{h}</th>' for i, h in enumerate(head))
    body = "\n".join("<tr>" + "".join((f'<th scope="row">{c}</th>' if i == 0 else f'<td{"" if i < numeric_from else " class=num"}>{c}</td>')
                                       for i, c in enumerate(r)) + "</tr>" for r in rows)
    return (f'<div class="table-scroll" tabindex="0" role="region" aria-label="{esc(caption)}">\n<table class="{cls}">\n'
            f"<caption>{caption}</caption>\n<thead><tr>{th}</tr></thead>\n<tbody>\n{body}\n</tbody>\n</table>\n</div>")


def figure(fid: str, src_base: str, alt: str, caption: str, *, width: int | None = None, downloads: Sequence[tuple] = ()) -> str:
    dl = " ".join(f'<a href="{esc(h)}">{esc(t)}</a>' for t, h in downloads)
    dl = f'<span class="fig-links">Files: {dl}</span>' if dl else ""
    return (f'<figure class="fig results-fig" id="{fid}">\n<img class="fig__svg" src="{esc(src_base)}.svg" alt="{esc(alt)}"'
            f'{f" width={width}" if width else ""} loading="lazy">\n<figcaption>{caption} {dl}</figcaption>\n</figure>')


# ── blocks ─────────────────────────────────────────────────────────────────────────────────────────────────
def provenance_block(reads: Mapping[str, Mapping]) -> str:
    rows = []
    for d, info in reads.items():
        rows.append([f"<code>{esc(d)}</code>", esc(info["what"]), str(len(info["files"])), f"<code>{info['digest'][:16]}</code>"])
    return table(["directory (committed)", "files read by the script", "n files", "digest (sha256, first 16 hex)"], rows, numeric_from=2,
                 caption="Committed data directories this page is built from. The digest is the sha256 of the sorted list of "
                         "'file name, file sha256'; every file hash is in <a href=\"data/results/inputs.json\"><code>data/results/inputs.json</code></a>.")


def totals_block(t: pd.DataFrame, sp: pd.DataFrame, labels: Mapping[str, str]) -> str:
    rows = []
    for _, r in t.iterrows():
        d = "" if r["structure"] == "p2p" else None
        rows.append([esc(labels[r["structure"]]), f(r["flights_M"], 3), f(r["fuel_Mt"], 3), "ref." if d == "" else pct(r["fuel_vs_p2p_pct"]),
                     f(r["nox_kt"], 1), "ref." if d == "" else pct(r["nox_vs_p2p_pct"]), f(r["proxy_NOx_R25_1e13"], 3),
                     "ref." if d == "" else pct(r["proxy_vs_p2p_pct"])])
    t1 = table(["network", "flights (M)", "flight fuel (Mt)", "fuel vs P2P", "NOx, all phases (kt)", "NOx vs P2P",
                "NOx proxy, R = 25 km (1e13 kg&middot;persons)", "NOx proxy vs P2P"], rows,
               caption="Q1 2019 network totals, observed gauge (headline). 'Proxy' is the interim near-ground NOx &times; population-within-25-km "
                       "quantity (ADR 0013), not exposure and not health burden. P2P = constructed point-to-point network; hybrids are "
                       "full-pipeline reruns with point-to-point as the reference routing (ADR 0017).")
    rows2 = [[esc(r["species"]), f(r["ratio_R10"], 3), f(r["ratio_R25"], 3), f(r["ratio_R50"], 3), f(r["near_ground_mass_ratio"], 3),
              sci(r["hs_R25_kg_person"]), sci(r["p2p_R25_kg_person"])] for _, r in sp.iterrows()]
    t2 = table(["species", "proxy ratio R = 10 km", "proxy ratio R = 25 km", "proxy ratio R = 50 km", "near-ground mass ratio (no population)",
                "HS proxy, R = 25 km (kg&middot;persons)", "P2P proxy, R = 25 km (kg&middot;persons)"], rows2,
               caption="Hub-and-spoke / point-to-point ratio of the proxy by species, observed gauge. Ratio of the near-ground mass alone is "
                       "shown for comparison; the population weighting changes it by the difference between the two columns.")
    return t1 + "\n" + t2


def hybrid_runs_block(runs: Mapping[str, Mapping]) -> str:
    rows = []
    for name, r in runs.items():
        v = r["hybrid_vs_p2p"]
        ds = r["decision_set"]
        rows.append([f"<code>{esc(name)}</code>", esc(r["group"]), esc(r["gauge"]), esc(r["outside"]), pct(100 * ds["connected_passenger_share"], 1, False),
                     pct(100 * v["fuel_kg"]), pct(100 * v["nox_kg"]), pct(100 * v["proxy_NOx_R25"]), pct(100 * r["hub_spoke_vs_p2p"]["fuel_kg"]),
                     pct(100 * r["hub_spoke_vs_p2p"]["proxy_NOx_R25"])])
    return table(["run", "group", "gauge", "outside-set routing", "decision-set passengers connected", "hybrid fuel vs P2P", "hybrid NOx (all phases) vs P2P",
                  "hybrid NOx proxy (R = 25 km) vs P2P", "hub-and-spoke fuel vs P2P", "hub-and-spoke NOx proxy vs P2P"], rows, numeric_from=4,
                 caption="Hybrid networks evaluated with the full pipeline (data/hybrid), changes against the same run's own point-to-point network. "
                         "Headline = observed gauge, outside-set markets on their point-to-point routing; every other group is a labelled sensitivity. "
                         "Proxy = interim NOx proxy (ADR 0013). No exchange rate between the fuel and proxy columns is assumed.")


def _rule_text(spec: Mapping) -> str:
    leaves = [l for l in spec["leaves"] if not l["nonstop"]]
    if not leaves:
        return "no market connects"
    out = []
    for l in leaves:
        parts = []
        for c in l["if"]:
            nm = {"distance_nm": "stage length", "passengers_per_day": "demand (passengers/day)", "hs_detour": "hub detour ratio",
                  "n_small_endpoints": "small endpoints"}[c["feature"]]
            parts.append(f"{nm} {c['op'].replace('<=', '&le;')} {c['threshold']:.4g}" + (" nm" if c["feature"] == "distance_nm" else ""))
        out.append(" and ".join(parts))
    return "connect via hub when " + "; or ".join(out)


def conditions_block(rules: Mapping[str, Mapping], quad: Mapping, ds: Mapping) -> str:
    rows = []
    for key, spec in rules.items():
        sc = spec["scores_on_fit_data"]
        rows.append([f"<code>{esc(key)}</code>", _rule_text(spec), pct(100 * sc["connect_pax_share"], 1, False), pct(100 * sc["fuel"]["rule_vs_all_p2p"]),
                     pct(100 * sc["proxy"]["rule_vs_all_p2p"])])
    t1 = table(["rule file", "rule (fitted on the market table; attributed totals)", "decision-set passengers connected", "attributed fuel vs all nonstop",
                "attributed proxy vs all nonstop"], rows, numeric_from=2,
               caption="Candidate market-level hybrid rules (data/conditions/hybrid_rules, observed gauge). Rules are depth-3 trees on four market "
                       "features; scores are attributed (average cost per passenger, ADR 0016) totals over the decision set, not network reruns. "
                       "Proxy = interim NOx proxy.")
    qrows = []
    for g, q in quad.items():
        qrows.append([esc(g), pct(100 * q["both_p2p"], 1, False), pct(100 * q["fuel_hs_proxy_p2p"], 1, False), pct(100 * q["fuel_p2p_proxy_hs"], 1, False),
                      pct(100 * q["both_hs"], 1, False)])
    t2 = table(["gauge", "P2P lower on both axes", "HS lower fuel, P2P lower proxy", "P2P lower fuel, HS lower proxy", "HS lower on both axes"], qrows,
               caption=f"Passenger shares of the {ds['markets']:,} decision-set markets (nonstop in point-to-point, via a hub in hub-and-spoke; "
                       f"{100 * ds['pax_share']:.1f}% of all passengers) by which structure is lower on fuel and on the NOx proxy. "
                       "Observed gauge is the headline; responsive is a labelled sensitivity.")
    return t1 + "\n" + t2


def band_edge_block(fits: Sequence[Mapping], runs: Mapping[str, Mapping]) -> str:
    names = {"base": "base (edges 250, 500, 750, 1,000, 1,500, 2,000, 2,500, 3,500 nm)", "e1500_1250": "1,500 edge moved to 1,250 nm",
             "e1500_1750": "1,500 edge moved to 1,750 nm", "scale0.833": "all edges &times; 5/6", "scale1.167": "all edges &times; 7/6"}
    rows = []
    for r in fits:
        if r["rule"] != "fuel_led":
            continue
        run = "observed_fuel_led" if r["variant"] == "base" else f"bandedge_{r['variant']}"
        full = runs.get(run)
        th = ", ".join(f"{x:,.0f}" for x in r["distance_thresholds_nm"]) or "none"
        rows.append([names.get(r["variant"], esc(r["variant"])), th, pct(100 * r["connect_pax_share_of_decision_set"], 1, False),
                     pct(100 * r["attributed_fuel_vs_all_nonstop"]), pct(100 * r["attributed_proxy_R25_vs_all_nonstop"]),
                     "n/a" if full is None else pct(100 * full["hybrid_vs_p2p"]["fuel_kg"]),
                     "n/a" if full is None else pct(100 * full["hybrid_vs_p2p"]["proxy_NOx_R25"])])
    return table(["ADR 0009 stage-length band edges", "fitted distance threshold (nm)", "decision-set passengers connected", "attributed fuel vs all nonstop",
                  "attributed proxy vs all nonstop", "full-pipeline hybrid: fuel vs P2P", "full-pipeline hybrid: NOx proxy vs P2P"], rows, numeric_from=1,
                 caption="Fuel-led rule refitted after moving the band edges of the point-to-point aircraft pricing (data/hybrid, band-edge study; observed gauge). "
                         "The distance threshold of the fitted rule is the quantity that moves with the edge. Proxy = interim NOx proxy.")


def airport_block(a: pd.DataFrame, n: int = 15) -> str:
    tot = float(a["delta"].sum())
    rows = [[esc(r["airport"]), sci(r["hub_spoke"], 3), sci(r["p2p"], 3), sci(r["delta"], 3), pct(100 * r["delta"] / tot, 1, False)] for _, r in a.head(n).iterrows()]
    n_up, n_dn = int((a["delta"] > 0).sum()), int((a["delta"] < 0).sum())
    return table(["airport", "HS proxy (kg&middot;persons)", "P2P proxy (kg&middot;persons)", "change, HS &minus; P2P", "share of the network change"], rows,
                 caption=f"The {n} airports with the largest |change| in the NOx proxy (R = 25 km), observed gauge. Across all {len(a)} airports the proxy is higher "
                         f"under hub-and-spoke at {n_up}, lower at {n_dn}; the changes sum to {sci(tot, 3)} kg&middot;persons, the network difference. "
                         "Proxy = interim near-ground NOx &times; population within R, not exposure and not health burden.")


def sensitivity_block(grids: Mapping[str, pd.DataFrame], labels: Mapping[str, str]) -> str:
    keys = list(grids)
    base = grids[keys[0]]
    rows = []
    for _, r in base.iterrows():
        row = [esc(r["axis"]), esc(labels.get(r["metric"], r["metric"]))]
        for k in keys:
            g = grids[k].set_index(["axis", "metric"])
            if (r["axis"], r["metric"]) in g.index:
                x = g.loc[(r["axis"], r["metric"])]
                flag = "" if x["all_survive"] else " <strong>not all</strong>"
                row.append(f"{int(x['survive'])}/{int(x['levels'])}{flag}; {100 * x['min_rel_diff']:+.1f}% to {100 * x['max_rel_diff']:+.1f}%")
            else:
                row.append("&ndash;")
        rows.append(row)
    return table(["assumption changed", "metric"] + [esc(k) for k in keys], rows, numeric_from=2,
                 caption="Tested values that keep hub-and-spoke above point-to-point, out of all values tested, and the range of hub-and-spoke relative to "
                         "point-to-point over those values. One assumption at a time; the values are chosen ranges, not probabilities. 'Proxy' = interim NOx or nvPM proxy.")
