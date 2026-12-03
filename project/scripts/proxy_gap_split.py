"""Split the hub-and-spoke / point-to-point NOx proxy gap into factors (ADR 0019).

Reads committed files only (data/national-2019q1/gauge-observed and gauge-responsive,
data/national-hubs-2019); re-runs no pipeline. Writes data/results/proxy_gap_split.json.

Everything air-quality here is the ADR 0013 interim PROXY (near-ground kg x persons within
R km of the airport), not exposure and not health burden.

1. Identity (exact): proxy_HS/proxy_P2P = (passenger-legs ratio)
       x (near-ground NOx per passenger-leg ratio) x (population-weighting factor).
   Shares are of the log of the proxy ratio.
2. Aircraft check: near-ground NOx per flight and passengers per flight by leg type
   (hub-hub, hub-spoke, spoke-spoke), and how many segments flown in both structures have
   the same LTO NOx per flight (same aircraft mix).
3. Cruise counterfactual (ILLUSTRATIVE, two free assumptions): give cruise (climb/cruise/
   descent) NOx a weight w per kg relative to near-ground NOx, with every cruise kg assigned
   the same population p (structure independent). ratio(w) = (Ph + w Ch p) / (Pp + w Cp p).
   p = point-to-point mean near-airport population (A) or one tenth of it (B).
   Neither w nor p comes from atmospheric modelling; only the adjoint could give them.

Usage: uv run --directory project -p 3.11 python scripts/proxy_gap_split.py [--check]
"""
from __future__ import annotations

import csv
import gzip
import json
import math
import pathlib
import sys
from collections import Counter, defaultdict

ROOT = pathlib.Path(__file__).resolve().parents[2]
NAT = ROOT / "data" / "national-2019q1"
OUT = ROOT / "data" / "results" / "proxy_gap_split.json"
R_KM = "25"
W_LEVELS = [0.0, 0.01, 0.05, 0.1, 0.25, 0.5, 1.0]


def totals(run: str) -> dict[tuple[str, str], float]:
    with open(NAT / run / "pipeline_totals.csv") as f:
        return {(r["structure"], r["metric"]): float(r["value"]) for r in csv.DictReader(f)}


def proxy(run: str) -> dict:
    d = json.loads((NAT / run / "exposure-proxy" / "exposure_proxy.json").read_text())
    return {s: d["proxy_by_structure"][s]["NOx"][R_KM] for s in ("hub_spoke", "p2p")}


def leg_types(run: str, hubs: set[str]) -> tuple[dict, dict]:
    agg: dict = defaultdict(Counter)
    per_flight: dict = {}
    with gzip.open(NAT / run / "segments.csv.gz", "rt") as f:
        for r in csv.DictReader(f):
            s = r["structure"]
            o_hub, d_hub = r["origin"] in hubs, r["dest"] in hubs
            kind = "hub-hub" if o_hub and d_hub else ("hub-spoke" if o_hub or d_hub else "spoke-spoke")
            fl = float(r["flights"])
            ng = float(r["NOx_lto_kg"]) + float(r["NOx_gnd_kg"])
            for k in (kind, "all"):
                a = agg[(s, k)]
                a["flights"] += fl
                a["passenger_legs"] += float(r["passengers"])
                a["near_ground_nox_kg"] += ng
                a["segments"] += 1
            if fl > 0:
                per_flight[(s, r["origin"], r["dest"])] = float(r["NOx_lto_kg"]) / fl
    out = {}
    for (s, k), a in agg.items():
        tot = agg[(s, "all")]["flights"]
        out.setdefault(s, {})[k] = {
            "segments": int(a["segments"]),
            "flight_share": a["flights"] / tot,
            "passengers_per_flight": a["passenger_legs"] / a["flights"],
            "near_ground_nox_kg_per_flight": a["near_ground_nox_kg"] / a["flights"],
        }
    shared = [(o, d) for (s, o, d) in per_flight if s == "p2p" and ("hub_spoke", o, d) in per_flight]
    same = sum(
        1 for o, d in shared
        if math.isclose(per_flight[("p2p", o, d)], per_flight[("hub_spoke", o, d)], rel_tol=1e-6, abs_tol=1e-12)
    )
    return out, {"shared_segments": len(shared), "same_lto_nox_per_flight": same}


def split(run: str, hubs: set[str]) -> dict:
    t, p = totals(run), proxy(run)
    H, P = "hub_spoke", "p2p"
    ng = {s: t[(s, "NOx_lto_kg")] + t[(s, "NOx_gnd_kg")] for s in (H, P)}
    assert all(math.isclose(ng[s], p[s]["proxy_near_ground_kg"], rel_tol=1e-9) for s in (H, P)), "near-ground NOx mismatch"
    r = {
        "proxy": p[H]["proxy_kg_person"] / p[P]["proxy_kg_person"],
        "fuel": t[(H, "fuel_kg")] / t[(P, "fuel_kg")],
        "flights": t[(H, "flights")] / t[(P, "flights")],
        "passenger_legs": t[(H, "passenger_legs")] / t[(P, "passenger_legs")],
        "near_ground_nox": ng[H] / ng[P],
        "cruise_nox": t[(H, "NOx_ccd_kg")] / t[(P, "NOx_ccd_kg")],
    }
    r["near_ground_nox_per_passenger_leg"] = r["near_ground_nox"] / r["passenger_legs"]
    r["near_ground_nox_per_flight"] = r["near_ground_nox"] / r["flights"]
    r["population_weighting"] = r["proxy"] / r["near_ground_nox"]
    factors = ["passenger_legs", "near_ground_nox_per_passenger_leg", "population_weighting"]
    prod = math.prod(r[k] for k in factors)
    assert math.isclose(prod, r["proxy"], rel_tol=1e-9), "identity failed"
    shares = {k: math.log(r[k]) / math.log(r["proxy"]) for k in factors}
    legs, same = leg_types(run, hubs)
    pbar = p[P]["proxy_mean_population_persons"]
    cf = {}
    for name, pop in (("A_p2p_mean_population", pbar), ("B_one_tenth", pbar / 10)):
        cf[name] = {
            "population_per_cruise_kg": pop,
            "ratio_by_w": [
                [w, (p[H]["proxy_kg_person"] + w * t[(H, "NOx_ccd_kg")] * pop)
                    / (p[P]["proxy_kg_person"] + w * t[(P, "NOx_ccd_kg")] * pop)]
                for w in W_LEVELS
            ],
        }
    return {"ratios_hs_over_p2p": r, "identity_factors": factors, "log_shares": shares,
            "leg_types": legs, "shared_segment_aircraft": same, "cruise_counterfactual": cf}


def figure(obs: dict, out_dir: pathlib.Path) -> None:
    """Two separate figures: the identity as a chain of factors (fig-proxy-gap-split) and the illustrative cruise
    counterfactual (fig-proxy-gap-cruise)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    rc = {"font.family": "DejaVu Sans", "font.size": 9, "svg.hashsalt": "adr0019-gap", "svg.fonttype": "none",
          "figure.dpi": 100, "savefig.dpi": 100}
    r = obs["ratios_hs_over_p2p"]
    names = {"passenger_legs": "more take-offs and\nlandings per trip\n(passenger-legs)",
             "near_ground_nox_per_passenger_leg": "aircraft on\nthose legs\n(NOx per passenger-leg)",
             "population_weighting": "more people around\nthe busier airports\n(population)"}

    def save(fig, base):
        fig.savefig(out_dir / f"{base}.svg", format="svg", metadata={"Date": None, "Creator": None})
        fig.savefig(out_dir / f"{base}.png", format="png", metadata={"Software": None})
        plt.close(fig)

    with plt.rc_context(rc):
        fig, a = plt.subplots(figsize=(7.2, 3.9))
        labels, heights, bottoms = [], [], []
        level = 1.0
        for k in obs["identity_factors"]:
            bottoms.append(level)
            heights.append(level * r[k] - level)
            labels.append(f"{names[k]}\n\u00d7{r[k]:.3f}")
            level *= r[k]
        xs = list(range(len(labels)))
        a.bar(xs, heights, bottom=bottoms, color=["#4878CF", "#9AA5B8", "#D65F5F"], width=0.6)
        a.bar([len(xs)], [level - 1], bottom=[1], color="#1a1a2e", width=0.6)
        a.axhline(1, color="#55586b", lw=0.8)
        a.axhline(r["fuel"], color="#4878CF", lw=1, ls=":")
        a.text(len(xs) + 0.35, r["fuel"], f"fuel\n\u00d7{r['fuel']:.3f}", va="center", fontsize=8, color="#4878CF")
        for i, (h, b0) in enumerate(zip(heights, bottoms)):
            a.text(i, b0 + h + 0.006, f"{obs['log_shares'][obs['identity_factors'][i]]:.0%} of the gap", ha="center", fontsize=8)
        a.text(len(xs), level + 0.006, f"\u00d7{level:.3f}", ha="center", fontsize=8, fontweight="bold")
        a.set_xticks(xs + [len(xs)], labels + ["NOx proxy\nhub-and-spoke /\npoint-to-point"], fontsize=7.5)
        a.set_xlim(-0.6, len(xs) + 0.9)
        a.set_ylim(0.98, 1.42)
        a.set_ylabel("hub-and-spoke / point-to-point (cumulative)")
        a.set_title("Why the NOx proxy gap (+37 %) is larger than the fuel gap (+13 %)", fontsize=9.5)
        fig.tight_layout()
        save(fig, "fig-proxy-gap-split")

        fig, b = plt.subplots(figsize=(6.4, 3.9))
        for name, style in (("A_p2p_mean_population", "-"), ("B_one_tenth", "--")):
            ws = obs["cruise_counterfactual"][name]["ratio_by_w"]
            b.plot([w for w, _ in ws], [v for _, v in ws], style, color="#D65F5F", marker="o", ms=3,
                   label={"A_p2p_mean_population": "cruise kg reaches as many people as an airport kg",
                          "B_one_tenth": "cruise kg reaches one tenth as many"}[name])
        b.axhline(r["fuel"], color="#4878CF", lw=1, ls=":")
        b.text(1.0, r["fuel"] - 0.012, f"fuel ratio {r['fuel']:.3f}", ha="right", va="top", fontsize=8, color="#4878CF")
        b.set_xlabel("weight w of one kg of cruise NOx relative to one kg near the ground (assumed)")
        b.set_ylabel("NOx proxy hub-and-spoke / point-to-point")
        b.set_ylim(1.08, 1.40)
        b.set_title("Illustrative only: if cruise NOx counted (w and people assumed)", fontsize=9.5)
        b.legend(fontsize=7.5, loc="upper right", frameon=False)
        fig.tight_layout()
        save(fig, "fig-proxy-gap-cruise")


def main() -> int:
    with open(ROOT / "data" / "national-hubs-2019" / "hubs_2019.csv") as f:
        hubs = {r["iata"] for r in csv.DictReader(f)}
    result = {
        "label": "Split of the HS/P2P NOx PROXY gap (ADR 0013 proxy, R = 25 km): not exposure, not health burden. "
                 "Cruise counterfactual is illustrative: w and the cruise population are assumptions, not model outputs.",
        "radius_km": float(R_KM),
        "observed": split("gauge-observed", hubs),
        "responsive_sensitivity": split("gauge-responsive", hubs),
    }
    text = json.dumps(result, indent=1, sort_keys=True) + "\n"
    if "--check" in sys.argv:
        ok = OUT.exists() and OUT.read_text() == text
        print("up to date" if ok else "STALE")
        return 0 if ok else 1
    OUT.write_text(text)
    figure(result["observed"], OUT.parent)
    print(OUT.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
