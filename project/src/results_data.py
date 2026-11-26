"""
results_data.py - loaders and tables for the interim proxy results page (NW-64).

Everything air-quality here is the ADR 0013 interim PROXY: near-ground emissions (kg) x WorldPop persons within R km of the
airport, summed over airports.  It is not exposure and not health burden.  Nothing in this module changes a committed number: it
reads the committed data directories (data/national-2019q1, data/hybrid, data/sensitivity, data/market, data/conditions) and
arranges them for plotting and for the page tables, so that rerunning after a data directory changes (e.g. NW-63) updates the
page.  Cross-file checks raise instead of mixing numbers from different runs.
"""
from __future__ import annotations

import hashlib
import json
import math
import pathlib
from typing import Iterable, List, Mapping, Sequence

import pandas as pd

STRUCTURES = ("p2p", "hybrid_fuel_led", "hybrid_both_axes", "hub_spoke")        # fixed plotting order
TOL_CROSS = 1e-6                                                                 # relative, between two files of one run
STRUCT_RUN = {"hybrid_fuel_led": "observed_fuel_led", "hybrid_both_axes": "observed_both_axes"}


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def dir_digest(root, names: Iterable[str]) -> str:
    """sha256 over the sorted lines 'relative-name TAB file-sha256'.  Order of ``names`` does not matter; a missing file raises."""
    root = pathlib.Path(root)
    lines = []
    for n in sorted(set(names)):
        p = root / n
        if not p.is_file():
            raise FileNotFoundError(str(p))
        lines.append(f"{n}\t{sha256_file(p)}\n")
    return hashlib.sha256("".join(lines).encode()).hexdigest()


# ── per-airport proxy change ──────────────────────────────────────────────────────────────────────────────────
def airport_changes(path, *, species: str = "NOx", radius_km: int = 25) -> pd.DataFrame:
    """One row per airport: hub-and-spoke and point-to-point proxy (kg x persons) and delta = hub_spoke - p2p, sorted by |delta|
    descending (ties by airport code).  An airport absent from one structure counts as 0 there."""
    d = pd.read_csv(path)
    d = d[(d["species"] == species) & (d["radius_km"] == radius_km)]
    if d.empty:
        raise ValueError(f"no rows for species {species!r} at radius {radius_km} km in {path}")
    if not set(d["structure"]) <= {"hub_spoke", "p2p"}:
        raise ValueError(f"unknown structures {sorted(set(d['structure']))}")
    v = d["proxy_kg_person"].astype(float)
    if not v.map(math.isfinite).all():
        raise ValueError("non-finite proxy values")
    if (v < 0).any():
        raise ValueError("negative proxy values")
    if d.duplicated(["structure", "airport"]).any():
        raise ValueError("duplicate (structure, airport) rows")
    if d[["lat", "lon"]].isna().any().any():
        raise ValueError("airport without coordinates")
    piv = d.pivot(index="airport", columns="structure", values="proxy_kg_person").reindex(columns=["hub_spoke", "p2p"]).fillna(0.0)
    ll = d.drop_duplicates("airport").set_index("airport")[["lat", "lon"]]
    out = piv.join(ll).reset_index()
    out["delta"] = out["hub_spoke"] - out["p2p"]
    out = out.assign(_a=out["delta"].abs()).sort_values(["_a", "airport"], ascending=[False, True], kind="mergesort").drop(columns="_a")
    return out[["airport", "lat", "lon", "hub_spoke", "p2p", "delta"]].reset_index(drop=True)


# ── network totals ──────────────────────────────────────────────────────────────────────────────────────────
def _close(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=TOL_CROSS)


def totals_frame(data_root, *, gauge: str = "observed") -> pd.DataFrame:
    """Network totals of point-to-point, the two headline hybrids and hub-and-spoke (observed gauge), Q1 2019.

    p2p / hub_spoke: fuel, NOx and flights summed from the national run's segments.csv.gz, proxy (NOx, R = 25 km) from its
    exposure-proxy output.  Hybrids: from data/hybrid/results.json, after checking that the hybrid file's own point-to-point and
    hub-and-spoke totals equal the national run's (same network, same pipeline) so numbers of different runs are never mixed.
    """
    root = pathlib.Path(data_root)
    nat = root / "national-2019q1" / f"gauge-{gauge}"
    seg = pd.read_csv(nat / "segments.csv.gz", usecols=["structure", "flights", "fuel_kg", "nox_kg"])
    g = seg.groupby("structure")[["flights", "fuel_kg", "nox_kg"]].sum()
    prox = pd.read_csv(nat / "exposure-proxy" / "exposure_proxy_by_structure.csv")
    prox = prox[(prox["species"] == "NOx") & (prox["radius_km"] == 25)].set_index("structure")["proxy_kg_person"]
    base = {st: {"flights": float(g.loc[st, "flights"]), "fuel_kg": float(g.loc[st, "fuel_kg"]), "nox_kg": float(g.loc[st, "nox_kg"]),
                 "proxy": float(prox[st])} for st in ("p2p", "hub_spoke")}
    runs = json.loads((root / "hybrid" / "results.json").read_text())["runs"]
    vals = {"p2p": base["p2p"], "hub_spoke": base["hub_spoke"]}
    for st, run in STRUCT_RUN.items():
        r = runs[run]["values"]
        for net in ("p2p", "hub_spoke"):
            for k_file, k_run in (("fuel_kg", "fuel_kg"), ("proxy", "proxy_NOx_R25"), ("nox_kg", "nox_kg"), ("flights", "flights")):
                if not _close(base[net][k_file], r[net][k_run]):
                    raise ValueError(f"data/hybrid/results.json run {run!r}: {net} {k_run} {r[net][k_run]!r} differs from the national run's "
                                     f"{base[net][k_file]!r}; the two directories are not from the same run")
        vals[st] = {"flights": r["hybrid"]["flights"], "fuel_kg": r["hybrid"]["fuel_kg"], "nox_kg": r["hybrid"]["nox_kg"],
                    "proxy": r["hybrid"]["proxy_NOx_R25"]}
    rows = []
    p2p = vals["p2p"]
    for st in STRUCTURES:
        v = vals[st]
        for k, x in v.items():
            if not (isinstance(x, (int, float)) and math.isfinite(x) and x > 0):
                raise ValueError(f"{st}: {k} must be finite and positive, got {x!r}")
        rows.append({"structure": st, "flights_M": v["flights"] / 1e6, "fuel_Mt": v["fuel_kg"] / 1e9, "nox_kt": v["nox_kg"] / 1e6,
                     "proxy_NOx_R25_1e13": v["proxy"] / 1e13,
                     "flights_vs_p2p_pct": 100 * (v["flights"] / p2p["flights"] - 1), "fuel_vs_p2p_pct": 100 * (v["fuel_kg"] / p2p["fuel_kg"] - 1),
                     "nox_vs_p2p_pct": 100 * (v["nox_kg"] / p2p["nox_kg"] - 1), "proxy_vs_p2p_pct": 100 * (v["proxy"] / p2p["proxy"] - 1)})
    return pd.DataFrame(rows)


def species_proxy_table(proxy_dir) -> pd.DataFrame:
    """Hub-and-spoke / point-to-point ratio of the proxy per species at R = 10, 25, 50 km, and of the near-ground mass alone
    (no population).  Species in the order the CLI wrote them."""
    s = pd.read_csv(pathlib.Path(proxy_dir) / "exposure_proxy_by_structure.csv")
    order: List[str] = list(dict.fromkeys(s["species"]))
    rows = []
    for sp in order:
        row = {"species": sp}
        for r in (10, 25, 50):
            q = s[(s["species"] == sp) & (s["radius_km"] == r)].set_index("structure")
            if set(q.index) != {"hub_spoke", "p2p"}:
                raise ValueError(f"{sp} R{r}: need exactly hub_spoke and p2p rows")
            row[f"ratio_R{r}"] = float(q.loc["hub_spoke", "proxy_kg_person"] / q.loc["p2p", "proxy_kg_person"])
            if r == 25:
                row["near_ground_mass_ratio"] = float(q.loc["hub_spoke", "proxy_near_ground_kg"] / q.loc["p2p", "proxy_near_ground_kg"])
                row["hs_R25_kg_person"] = float(q.loc["hub_spoke", "proxy_kg_person"])
                row["p2p_R25_kg_person"] = float(q.loc["p2p", "proxy_kg_person"])
        rows.append(row)
    return pd.DataFrame(rows)


# ── sensitivity sign survival ───────────────────────────────────────────────────────────────────────────────
def sensitivity_grid(path) -> pd.DataFrame:
    """One row per (axis, metric) in the harness' own order: levels, levels whose sign equals the baseline's, all_survive and the
    range of the relative difference.  The harness' summary is recounted from its per-level rows and a mismatch raises."""
    d = json.loads(pathlib.Path(path).read_text())
    rows = pd.DataFrame(d["rows"])
    out = []
    for s in d["summary"]:
        sub = rows[(rows["axis"] == s["axis"]) & (rows["metric"] == s["metric"])]
        n, k = len(sub), int((sub["sign"] == sub["baseline_sign"]).sum())
        if n != s["levels"] or k != s["survive"] or bool(s["all_survive"]) != (k == n):
            raise ValueError(f"recount of {s['axis']}/{s['metric']} gives {k}/{n}, summary says {s['survive']}/{s['levels']}")
        out.append({"axis": s["axis"], "metric": s["metric"], "levels": n, "survive": k, "all_survive": k == n,
                    "min_rel_diff": float(s["min_rel_diff"]), "max_rel_diff": float(s["max_rel_diff"])})
    if not out:
        raise ValueError("empty sensitivity summary")
    return pd.DataFrame(out)
