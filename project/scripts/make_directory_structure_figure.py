"""Draw a curated directory map of the repository for presentations.

This is a hand-curated overview, not an exhaustive file listing. Generated caches,
virtual environments, Git internals, and bytecode are intentionally omitted.
Outputs: figures/directory-structure.{svg,png}
"""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "figures"

COLUMNS = [
    ("Public website", "#2563eb", [
        ("index.html, devlog.html", "Home, about and devlog pages"),
        ("project*.html", "Project, methods, progress, trip tool"),
        ("css/", "Page styles"),
        ("js/", "Navigation, maps, trip tool, tests"),
        ("figures/", "Presentation result figures"),
    ]),
    ("Research model", "#7c3aed", [
        ("project/src/", "Demand, routing, fleet, emissions, exposure"),
        ("project/tests/", "Unit, property and regression tests"),
        ("project/scripts/", "Data builders and figure scripts"),
        ("project/data/", "Airports, engine, APU, CRF inputs"),
        ("project/pyproject.toml + uv.lock", "Reproducible Python environment"),
    ]),
    ("Data and outputs", "#059669", [
        ("data/bts-cache/", "Local BTS downloads (ignored by Git)"),
        ("data/part1-region*/", "Six-airport results"),
        ("data/sensitivity/", "Assumption-sensitivity tables"),
        ("data/national-hubs-2019/", "Sourced 2019 hub list"),
        ("data/trips_top50.json", "Precomputed trip-tool data"),
    ]),
    ("Decisions and AI workflow", "#d97706", [
        ("CONTEXT.md", "Agreed project terminology"),
        ("docs/adr/", "Scientific and modelling decisions"),
        (".pi/skills/", "Class and project agent skills"),
        ("backlog/backlog/tasks/", "Agent task records"),
        ("AGENTS.md + data/devlog.json", "Agent context and reflections"),
    ]),
]

EXTRA = [
    ("assignment2/", "Paper reconstruction: code, sources, evidence, outputs"),
    (".github/workflows/ci.yml", "Automated test workflow"),
    ("nono/", "Sandbox permission profile"),
]


def box(ax, x, y, w, h, fc, ec, lw=1.2, radius=0.012):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0.006,rounding_size={radius}",
                                facecolor=fc, edgecolor=ec, linewidth=lw))


def main() -> None:
    plt.rcParams.update({"font.family": "DejaVu Sans", "svg.hashsalt": "directory-structure"})
    fig = plt.figure(figsize=(16, 9))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    ax.text(0.035, 0.94, "Repository structure: Project root", fontsize=24, fontweight="bold", color="#111827")
    ax.text(0.035, 0.905, "Curated overview of the main folders; caches, virtual environments and Git internals omitted.",
            fontsize=12, color="#4b5563")

    box(ax, 0.405, 0.805, 0.19, 0.055, "#111827", "#111827", radius=0.018)
    ax.text(0.5, 0.833, "Project root", ha="center", va="center", fontsize=17, color="white", fontweight="bold")
    ax.plot([0.5, 0.5], [0.805, 0.775], color="#9ca3af", lw=2)
    ax.plot([0.13, 0.87], [0.775, 0.775], color="#9ca3af", lw=2)

    xs = [0.035, 0.275, 0.515, 0.755]
    w = 0.21
    for x, (title, color, items) in zip(xs, reversed(COLUMNS)):
        cx = x + w / 2
        ax.plot([cx, cx], [0.775, 0.735], color="#9ca3af", lw=2)
        box(ax, x, 0.245, w, 0.49, "#ffffff", color, lw=2)
        box(ax, x, 0.68, w, 0.055, color, color)
        ax.text(cx, 0.707, title, ha="center", va="center", color="white", fontsize=14, fontweight="bold")
        for i, (path, desc) in enumerate(items):
            y = 0.618 - i * 0.075
            ax.text(x + 0.015, y, path, fontsize=11.1, fontweight="bold", family="DejaVu Sans Mono",
                    color="#111827", va="center")
            ax.text(x + 0.015, y - 0.027, desc, fontsize=9.6, color="#4b5563", va="center")

    box(ax, 0.035, 0.07, 0.93, 0.13, "#f9fafb", "#d1d5db", lw=1.3)
    ax.text(0.055, 0.17, "Also in the repository", fontsize=13, fontweight="bold", color="#111827")
    for i, (path, desc) in enumerate(EXTRA):
        x = 0.055 + i * 0.31
        ax.text(x, 0.123, path, fontsize=11, fontweight="bold", family="DejaVu Sans Mono", color="#111827")
        ax.text(x, 0.093, desc, fontsize=9.6, color="#4b5563")

    ax.text(0.965, 0.025, "Generated from the local working tree; untracked items such as backlog/ and figures/ may not be in Git.",
            ha="right", fontsize=8.8, color="#6b7280")
    OUT.mkdir(exist_ok=True)
    fig.savefig(OUT / "directory-structure.svg", metadata={"Date": None})
    fig.savefig(OUT / "directory-structure.png", dpi=200, metadata={"Software": None})
    plt.close(fig)


if __name__ == "__main__":
    main()
