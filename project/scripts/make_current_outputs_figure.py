"""Make a presentation figure from committed Part 1 sensitivity outputs.

Input: data/sensitivity/part1-region/sensitivity_table.csv (no model rerun).
Outputs: figures/current-outputs-part1.{svg,png}.

The figure shows modelled fuel and NOx only. It is not an exposure, air-quality,
or health result.
"""
from __future__ import annotations

import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "data" / "sensitivity" / "part1-region" / "sensitivity_table.csv"
OUT = ROOT / "figures"
BLUE, ORANGE, RED, GREY = "#2563eb", "#d97706", "#b91c1c", "#4b5563"


def load_rows():
    with SOURCE.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return {(r["axis"], r["level"], r["metric"]): r for r in rows}


def row(rows, axis, level, metric):
    try:
        return rows[(axis, level, metric)]
    except KeyError as exc:
        raise SystemExit(f"Missing row: {axis} / {level} / {metric}") from exc


def bar_label(ax, bars, scale, fmt):
    for b in bars:
        ax.annotate(fmt.format(b.get_height() / scale), (b.get_x() + b.get_width() / 2, b.get_height()),
                    xytext=(0, 3), textcoords="offset points", ha="center", va="bottom", fontsize=9)


def main() -> None:
    rows = load_rows()
    base_fuel = row(rows, "baseline", "baseline", "fuel_kg")
    base_nox = row(rows, "baseline", "baseline", "nox_kg")
    for r in (base_fuel, base_nox):
        if float(r["p2p_missing_pax_share"]) or float(r["hs_missing_pax_share"]):
            raise SystemExit("Baseline has unpriced passengers; figure would not be like-for-like")

    plt.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": 10, "axes.spines.top": False,
        "axes.spines.right": False, "svg.hashsalt": "current-outputs-part1",
    })
    fig, axes = plt.subplots(1, 3, figsize=(15, 5.6), gridspec_kw={"width_ratios": [1, 1, 1.75]})

    labels = ["Point-to-point", "Hub-and-spoke"]
    vals = [float(base_fuel["p2p"]), float(base_fuel["hub_spoke"])]
    bars = axes[0].bar(labels, vals, color=[BLUE, ORANGE], width=0.62)
    axes[0].set_title("A. Fuel burn", loc="left", fontweight="bold")
    axes[0].set_ylabel("Thousand tonnes in Q1 2019")
    axes[0].set_ylim(0, max(vals) * 1.18)
    axes[0].yaxis.set_major_formatter(lambda x, _: f"{x / 1e6:.0f}")
    bar_label(axes[0], bars, 1e6, "{:.1f}")
    axes[0].text(0.5, 0.92, f"Hub-and-spoke: +{100 * float(base_fuel['rel_diff']):.1f}%",
                 transform=axes[0].transAxes, ha="center", fontsize=10)

    vals = [float(base_nox["p2p"]), float(base_nox["hub_spoke"])]
    bars = axes[1].bar(labels, vals, color=[BLUE, ORANGE], width=0.62)
    axes[1].set_title("B. NOx emissions", loc="left", fontweight="bold")
    axes[1].set_ylabel("Thousand tonnes in Q1 2019")
    axes[1].set_ylim(0, max(vals) * 1.18)
    axes[1].yaxis.set_major_formatter(lambda x, _: f"{x / 1e6:.1f}")
    bar_label(axes[1], bars, 1e6, "{:.2f}")
    axes[1].text(0.5, 0.92, f"Hub-and-spoke: +{100 * float(base_nox['rel_diff']):.1f}%",
                 transform=axes[1].transAxes, ha="center", fontsize=10)

    for ax in axes[:2]:
        ax.tick_params(axis="x", labelrotation=12)

    cases = [
        ("Baseline: ORD + DEN hubs", "baseline", "baseline"),
        ("ORD hub only", "hub_set", "ORD"),
        ("Hub load factor −10%", "load_factor", "load factor hub tilt -10.0%"),
        ("Hub load factor +10%", "load_factor", "load factor hub tilt +10.0%"),
        ("Exclude unmodelled aircraft", "unmapped_treatment", "exclude"),
        ("Q3 2019 demand + fleet", "quarter", "Q3"),
        ("Full-year 2019", "quarter", "annual"),
    ]
    vals = [100 * float(row(rows, a, l, "fuel_kg")["rel_diff"]) for _, a, l in cases]
    y = list(range(len(cases)))[::-1]
    colors = [RED if v < 0 else ORANGE for v in vals]
    axes[2].barh(y, vals, color=colors, height=0.62)
    axes[2].axvline(0, color=GREY, linewidth=1)
    axes[2].set_yticks(y, [c[0] for c in cases])
    axes[2].set_xlabel("Hub-and-spoke minus point-to-point fuel, % of point-to-point")
    axes[2].set_title("C. Fuel difference depends on assumptions", loc="left", fontweight="bold")
    axes[2].set_xlim(-5, 30)
    axes[2].set_xticks([-5, 0, 5, 10, 15, 20, 25, 30])
    if min(vals) < -5 or max(vals) > 27:
        raise SystemExit("Panel C limits no longer contain the plotted values and labels")
    for yy, v in zip(y, vals):
        axes[2].text(v + (0.6 if v >= 0 else -0.6), yy, f"{v:+.1f}%", va="center",
                     ha="left" if v >= 0 else "right", fontsize=9)
    axes[2].text(0.02, 0.02, "Red = sign reverses", color=RED, transform=axes[2].transAxes, fontsize=9)

    fig.suptitle("Current prototype outputs: same passengers, two network structures", fontsize=15,
                 fontweight="bold", x=0.01, ha="left")
    fig.text(0.01, 0.905,
             "Six-airport region (BOS, DEN, DTW, MSP, ORD, SFO), 2019 Q1 unless stated. Modelled fuel and NOx only; "
             "not exposure, air-quality, or health outcomes.", fontsize=10, color=GREY)
    fig.text(0.01, 0.025,
             "Source: data/sensitivity/part1-region/sensitivity_table.csv. Baseline: observed nonstops, nearest-hub "
             "assignment, size-class fallback for unmodelled aircraft, OpenAP fuel and NOx.",
             fontsize=8.5, color=GREY)
    fig.tight_layout(rect=(0, 0.06, 1, 0.88), w_pad=2.2)

    OUT.mkdir(exist_ok=True)
    fig.savefig(OUT / "current-outputs-part1.svg", metadata={"Date": None})
    fig.savefig(OUT / "current-outputs-part1.png", dpi=220, metadata={"Software": None})
    plt.close(fig)


if __name__ == "__main__":
    main()
