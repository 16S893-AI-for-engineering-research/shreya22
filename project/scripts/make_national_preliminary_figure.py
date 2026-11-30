"""Make a figure from the newest preliminary all-airport 2019 Q1 runs.

Default inputs are temporary, uncommitted runs in /private/tmp/nw59:
  base-observed   observed / origin-band aircraft mix
  base-responsive in-progress demand-responsive aircraft size (NW-60)

The script writes a small CSV of plotted values with source hashes, then SVG/PNG.
It does not rerun the model. Values are modelled fuel and emissions only.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RUNS = {
    "Observed aircraft mix": Path("/private/tmp/nw59/base-observed"),
    "Demand-responsive aircraft size": Path("/private/tmp/nw59/base-responsive"),
}
OUT = ROOT / "figures"
BLUE, ORANGE, GREY, DARK = "#2563eb", "#d97706", "#4b5563", "#111827"
SPECIES = ("NOx", "nvPM", "CO", "HC")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(run: Path) -> dict:
    totals_path, manifest_path, coverage_path = (run / n for n in
                                                  ("pipeline_totals.json", "manifest.json", "coverage.json"))
    totals = json.loads(totals_path.read_text())
    manifest = json.loads(manifest_path.read_text())
    coverage = json.loads(coverage_path.read_text())
    expected = manifest["outputs"]["pipeline_totals.json"]["sha256"]
    if sha256(totals_path) != expected:
        raise SystemExit(f"{totals_path}: hash does not match manifest")
    params = manifest["parameters"]
    if params.get("p2p_rule") != "adr0009" or not params.get("ground"):
        raise SystemExit(f"{run}: not the constructed-P2P run with ground emissions")
    for s in ("p2p", "hub_spoke"):
        if coverage["legs"][s]["unpriced_leg_share"] or totals[s]["missing_segment_passengers"]:
            raise SystemExit(f"{run}: {s} has unpriced passengers or legs")
    if totals["p2p"]["passengers"] != totals["hub_spoke"]["passengers"]:
        raise SystemExit(f"{run}: passenger totals differ")
    return {"totals": totals, "manifest": manifest, "totals_sha256": expected,
            "demand_sha256": manifest["inputs"]["demand"]["sha256"], "gauge": params.get("gauge", "observed")}


def values(data: dict) -> dict:
    t = data["totals"]
    out = {}
    for s in ("p2p", "hub_spoke"):
        x = t[s]
        out[(s, "passengers")] = x["passengers"]
        out[(s, "passenger_legs")] = x["passenger_legs"]
        out[(s, "flights")] = x["flights"]
        out[(s, "fuel_all_in_kg")] = x["all_in"]["fuel_kg"]
        out[(s, "NOx_all_in_kg")] = x["all_in"]["species_kg"]["NOx"]
        for sp in SPECIES:
            out[(s, f"{sp}_near_ground_kg")] = x["species_kg"][sp]["LTO"] + x["ground"]["species_kg"][sp]
    return out


def ratio(v: dict, metric: str) -> float:
    return v[("hub_spoke", metric)] / v[("p2p", metric)]


def write_values(path: Path, runs: dict) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["aircraft_size_case", "structure", "metric", "value", "unit",
                    "source_run", "pipeline_totals_sha256", "demand_sha256"])
        for label, (run, data, v) in runs.items():
            for (structure, metric), value in sorted(v.items()):
                unit = "persons" if metric in ("passengers", "passenger_legs") else (
                    "fractional flights" if metric == "flights" else "kg")
                w.writerow([label, structure, metric, repr(float(value)), unit, str(run),
                            data["totals_sha256"], data["demand_sha256"]])


def annotate_bars(ax, bars, divisor, fmt):
    for bar in bars:
        ax.annotate(fmt.format(bar.get_height() / divisor), (bar.get_x() + bar.get_width() / 2, bar.get_height()),
                    xytext=(0, 3), textcoords="offset points", ha="center", va="bottom", fontsize=8.5)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--observed", type=Path, default=DEFAULT_RUNS["Observed aircraft mix"])
    ap.add_argument("--responsive", type=Path, default=DEFAULT_RUNS["Demand-responsive aircraft size"])
    args = ap.parse_args()
    paths = {"Observed aircraft mix": args.observed, "Demand-responsive aircraft size": args.responsive}
    runs = {}
    for label, run in paths.items():
        data = load(run)
        runs[label] = (run, data, values(data))
    if len({d["demand_sha256"] for _, d, _ in runs.values()}) != 1:
        raise SystemExit("Runs use different demand inputs")

    OUT.mkdir(exist_ok=True)
    write_values(OUT / "current-outputs-national-preliminary-values.csv", runs)

    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "axes.spines.top": False,
                         "axes.spines.right": False, "svg.hashsalt": "current-outputs-national-preliminary"})
    fig, axes = plt.subplots(1, 3, figsize=(16, 6.0), gridspec_kw={"width_ratios": [1.15, 1.15, 1.7]})
    labels = list(runs)
    xs = [0, 1]
    width = 0.34

    for ax, metric, divisor, ylabel, title, fmt in (
        (axes[0], "fuel_all_in_kg", 1e9, "Million tonnes in Q1 2019", "A. Fuel burn (flight + ground)", "{:.2f}"),
        (axes[1], "NOx_all_in_kg", 1e6, "Thousand tonnes in Q1 2019", "B. NOx emissions (flight + ground)", "{:.0f}"),
    ):
        p2p = [runs[l][2][("p2p", metric)] for l in labels]
        hs = [runs[l][2][("hub_spoke", metric)] for l in labels]
        b1 = ax.bar([x - width / 2 for x in xs], p2p, width, color=BLUE, label="Point-to-point")
        b2 = ax.bar([x + width / 2 for x in xs], hs, width, color=ORANGE, label="Hub-and-spoke")
        annotate_bars(ax, b1, divisor, fmt)
        annotate_bars(ax, b2, divisor, fmt)
        ax.set_title(title, loc="left", fontweight="bold")
        ax.set_ylabel(ylabel)
        ax.set_xticks(xs, ["Observed\naircraft mix", "Demand-responsive\naircraft size"])
        ax.set_ylim(0, max(hs + p2p) * 1.24)
        ax.yaxis.set_major_formatter(lambda y, _, d=divisor: f"{y / d:.0f}" if d == 1e6 else f"{y / d:.0f}")
        for x, label in zip(xs, labels):
            pct = 100 * (ratio(runs[label][2], metric) - 1)
            ax.text(x, max(hs + p2p) * 1.13, f"HS {pct:+.1f}%", ha="center", fontsize=9, color=DARK)
    axes[0].legend(frameon=False, loc="upper center", bbox_to_anchor=(1.06, -0.18), ncol=2, fontsize=9)

    rows = [
        ("Fuel, flight + ground", "fuel_all_in_kg"),
        ("NOx, flight + ground", "NOx_all_in_kg"),
        ("Near-ground NOx", "NOx_near_ground_kg"),
        ("Near-ground nvPM", "nvPM_near_ground_kg"),
        ("Near-ground CO", "CO_near_ground_kg"),
        ("Near-ground HC", "HC_near_ground_kg"),
        ("Passenger-legs", "passenger_legs"),
        ("Fractional flights", "flights"),
    ]
    y = list(range(len(rows)))[::-1]
    h = 0.34
    obs = [100 * (ratio(runs[labels[0]][2], m) - 1) for _, m in rows]
    resp = [100 * (ratio(runs[labels[1]][2], m) - 1) for _, m in rows]
    axes[2].barh([v + h / 2 for v in y], obs, h, color="#6b7280", label="Observed aircraft mix")
    axes[2].barh([v - h / 2 for v in y], resp, h, color="#7c3aed", label="Demand-responsive size")
    axes[2].axvline(0, color=GREY, linewidth=1)
    axes[2].set_yticks(y, [r[0] for r in rows])
    axes[2].set_xlim(0, 55)
    axes[2].set_xticks([0, 10, 20, 30, 40, 50])
    axes[2].set_xlabel("Hub-and-spoke minus point-to-point, % of point-to-point")
    axes[2].set_title("C. Hub-and-spoke difference by quantity", loc="left", fontweight="bold")
    if max(obs + resp) > 47 or min(obs + resp) < 0:
        raise SystemExit("Panel C limits no longer fit the values")
    for vals, offset in ((obs, h / 2), (resp, -h / 2)):
        for yy, v in zip(y, vals):
            axes[2].text(v + 0.6, yy + offset, f"{v:+.1f}%", va="center", fontsize=8)
    axes[2].legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.18), ncol=2, fontsize=9)

    fig.suptitle("Newest all-airport outputs: same passengers, two network structures", x=0.01, ha="left",
                 fontsize=15, fontweight="bold")
    fig.text(0.01, 0.905,
             "PRELIMINARY 2019 Q1 national runs: 423 airports, 133.5 million O–D passengers, uncommitted /tmp outputs. "
             "Modelled fuel and emissions only; not exposure, air-quality, or health outcomes.",
             color="#991b1b", fontsize=9.8)
    fig.text(0.01, 0.035,
             "Rules: constructed point-to-point network (payload-range and demand floor); 2019 carrier hubs; one hub "
             "per connection; ground taxi/APU included. Demand-responsive aircraft size is in-progress work.",
             color=GREY, fontsize=8.3)
    fig.text(0.01, 0.012,
             "Near-ground = below 3,000 ft plus taxi/APU; not population-weighted. Values and source hashes: "
             "figures/current-outputs-national-preliminary-values.csv.", color=GREY, fontsize=8.3)
    fig.tight_layout(rect=(0, 0.13, 1, 0.88), w_pad=2.0)
    fig.savefig(OUT / "current-outputs-national-preliminary.svg", metadata={"Date": None})
    fig.savefig(OUT / "current-outputs-national-preliminary.png", dpi=220, metadata={"Software": None})
    plt.close(fig)


if __name__ == "__main__":
    main()
