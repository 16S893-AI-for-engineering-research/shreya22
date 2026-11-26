"""
sensitivity.py — sensitivity harness for the proxy assumptions (NW-46).

What it does
------------
Reruns the pipeline (``pipeline.run_pipeline``, called through its public
signature only) under *declared perturbations* of each proxy assumption, and
tabulates, for every metric, the hub-and-spoke minus point-to-point difference
and whether its SIGN survives (matches the baseline sign).  Conclusions in
this project are relative differences that should be robust to a bias shared
by both structures (Data page); the table tests that claim rather than
assuming it.

Vocabulary
----------
RunConfig  one pipeline invocation (inputs, hubs, rules, perf transforms).
Level      a labelled perturbation: one or more RunConfigs whose metric values
           are SUMMED (so 'annual' = four quarterly runs; metrics must be
           additive masses/exposures/deaths).
Axis       one proxy and its Levels.  ``pending_axis`` declares an axis whose
           inputs are not decided yet (P2P feasibility rule, NW-32/NW-33): it
           is listed in the table as pending, never silently dropped.
Metric     ``extract(run) -> (p2p_value, hub_spoke_value)``.  FUEL and NOX are
           read from pipeline_totals.json.  Exposure and mortality (NW-43 /
           NW-44) plug in by passing a Metric whose extract reads the run's
           output directory (segments.csv etc.); until then
           ``pending_metric`` keeps them in the table as pending.

Pluggability (what NW-33 / NW-43 / NW-44 need to touch)
------------------------------------------------------
* New P2P rule: give ``RunConfig.p2p_rule`` the new pipeline value (and/or
  ``RunConfig.extra`` for extra keyword arguments) and add a level with
  ``p2p_rule_axis(base, rules=(...))``.
* New metric: ``Metric(name, unit, extract)``; extract is called once per
  distinct run, while that run's output directory still exists.
* New perturbation of per-flight performance: any object with
  ``wrap(perf) -> perf`` in ``RunConfig.perf_transforms`` (FuelBias is one).

Perf layering per run
---------------------
base perf (caller's CachedPerf; must be built for treatment 'size_class', the
superset)  ->  treatment mask (exactly the fleet tables' view of the run's
``unmapped_treatment``; this is what makes 'exclude' consistent with the
pipeline's own check)  ->  each perf transform in order.

Honest limits (see MODEL.txt written with the table)
---------------------------------------------------
* A sensitivity run changes ONE proxy at a time (one-at-a-time), except the
  hub-set axis which changes the whole set.  Interactions are not explored.
* The levels are declared ranges, not posterior distributions.
* A sign that survives every level of every axis here is robustness to THESE
  perturbations on THESE metrics, not a finding.
"""
from __future__ import annotations

import csv
import hashlib
import itertools
import json
import math
import pathlib
import shutil
import sys
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import fleet as _fleet
import pipeline as _pipeline

#: |relative difference| at or below this is "no difference" (sign 0), so float
#: noise cannot masquerade as a surviving sign.
SIGN_TOL = 1e-9

#: OpenAP models of the five narrowbody types in the T-2 check (BTS 694, 614,
#: 888, 698, 612; tests/test_t2_check.py ``_FIVE_TYPES_MAP``).
T2_MEASURED_OPENAP = frozenset({"a320", "b738", "b739", "a319", "b737"})


# ═══════════════════════════════════════════════════════════════════════════
# difference statistics
# ═══════════════════════════════════════════════════════════════════════════
def _check_mass(name: str, v: float) -> float:
    v = float(v)
    if not math.isfinite(v):
        raise ValueError(f"{name} must be finite, got {v!r}")
    if v < 0.0:
        raise ValueError(f"{name} must be non-negative, got {v!r}")
    return v


def diff_stats(p2p: float, hs: float) -> Dict[str, Any]:
    """Hub-and-spoke minus P2P: absolute, relative (to P2P) and sign.

    ``sign`` is +1 / -1 / 0; 0 when |rel_diff| <= SIGN_TOL (or both are 0).
    ``rel_diff`` is None when P2P is 0 (undefined baseline), in which case the
    sign is that of the absolute difference.
    """
    p = _check_mass("p2p value", p2p)
    h = _check_mass("hub_spoke value", hs)
    absd = h - p
    if p == 0.0:
        rel: Optional[float] = None
        sign = 0 if h == 0.0 else 1
    else:
        rel = absd / p
        sign = 0 if abs(rel) <= SIGN_TOL else (1 if rel > 0 else -1)
    return {"p2p": p, "hub_spoke": h, "abs_diff": absd, "rel_diff": rel, "sign": sign}


def sign_survives(base_sign: int, sign: int) -> bool:
    """The baseline conclusion survives iff the sign is unchanged.

    A difference collapsing to 0 does NOT survive (the claim that the two
    structures differ is lost); a baseline of 0 survives only as 0.
    """
    return base_sign == sign


# ═══════════════════════════════════════════════════════════════════════════
# metrics
# ═══════════════════════════════════════════════════════════════════════════
@dataclass(frozen=True)
class RunOutput:
    """What a metric sees for one pipeline run."""
    totals: Dict          # parsed pipeline_totals.json
    out_dir: pathlib.Path  # the run's output directory (exists during extract)
    config: "RunConfig"


@dataclass(frozen=True)
class Metric:
    name: str
    unit: str
    extract: Optional[Callable[[RunOutput], Tuple[float, float]]] = None
    pending_reason: Optional[str] = None  # set => listed as pending, not computed
    hidden: bool = False   # computed and kept in the baseline, but no rows of its own:
    #                        an Axis level reports it under another metric's name (Level.alias)
    model_note: str = ""   # text printed in the output MODEL.txt whenever this metric is used


def totals_metric(name: str, key: str, unit: str) -> Metric:
    """Metric read from pipeline_totals.json: totals[p2p|hub_spoke][key]."""
    def extract(run: RunOutput) -> Tuple[float, float]:
        return float(run.totals["p2p"][key]), float(run.totals["hub_spoke"][key])
    return Metric(name=name, unit=unit, extract=extract)


def pending_metric(name: str, depends_on: str, unit: str = "") -> Metric:
    """A metric that cannot be computed yet (e.g. exposure: NW-43)."""
    return Metric(name=name, unit=unit, extract=None, pending_reason=depends_on)


FUEL = totals_metric("fuel_kg", "fuel_kg", "kg")
NOX = totals_metric("nox_kg", "nox_kg", "kg")
EXPOSURE = pending_metric("exposure", "NW-43")
MORTALITY = pending_metric("mortality", "NW-44")


# ═══════════════════════════════════════════════════════════════════════════
# perf transforms
# ═══════════════════════════════════════════════════════════════════════════
def _combine(r: Any, ref: Any, frac: float, mode: str) -> Any:
    """Apply the bias to every numeric leaf of a perf result."""
    if isinstance(r, dict):
        return {k: _combine(v, ref[k] if isinstance(ref, dict) else None, frac, mode)
                for k, v in r.items()}
    if mode == "proportional":
        return r * (1.0 + frac)
    return r + frac * ref


class _Wrapped:
    """Callable perf wrapper that also forwards ``prefetch``."""

    def __init__(self, inner: Callable, fn: Callable, extra_pairs: Optional[Callable] = None):
        self._inner = inner
        self._fn = fn
        self._extra_pairs = extra_pairs

    def __call__(self, code: str, d: float):
        return self._fn(self._inner, code, d)

    def prefetch(self, pairs: Iterable[Tuple[str, float]]) -> None:
        pf = getattr(self._inner, "prefetch", None)
        if not callable(pf):
            return
        pairs = list(pairs)
        if self._extra_pairs is not None:
            pairs = pairs + list(self._extra_pairs(pairs))
        pf(pairs)

    def __getattr__(self, name: str):  # stats(), save(), ... of the base perf
        return getattr(self._inner, name)


@dataclass(frozen=True)
class FuelBias:
    """Declared bias in OpenAP per-flight fuel (the T-2 check, project-progress).

    fraction     b; fuel' = fuel * (1 + b) ('proportional') or
                 fuel + b * fuel(ref_nm) ('per_departure': a fixed extra mass
                 per departure equal to b times the fuel of a ref_nm flight of
                 the same aircraft, e.g. taxi/APU/holding, which do not scale
                 with stage length).
    applies_to   only these OpenAP models are biased (None = all).
    excludes     these OpenAP models are not biased.
    classes      only these mapping classes (exact/proxy/fallback) are biased.
    nox_follows_fuel  NOx (and species / phase masses) are scaled the same way
                 (a bias of the burn model); False leaves them untouched.
    """
    fraction: float
    mode: str = "proportional"
    applies_to: Optional[frozenset] = None
    excludes: frozenset = frozenset()
    classes: Optional[frozenset] = None
    nox_follows_fuel: bool = True
    ref_nm: float = 1000.0

    def __post_init__(self) -> None:
        f = self.fraction
        if not (isinstance(f, (int, float)) and math.isfinite(f)) or f <= -1.0:
            raise ValueError(f"bias fraction must be finite and > -1, got {f!r}")
        if self.mode not in ("proportional", "per_departure"):
            raise ValueError(f"mode must be 'proportional' or 'per_departure', got {self.mode!r}")
        if not (math.isfinite(self.ref_nm) and self.ref_nm > 0):
            raise ValueError(f"ref_nm must be positive, got {self.ref_nm!r}")

    def _selected(self, code: str) -> bool:
        model = _fleet.openap_code(code, "size_class")
        if model is None:
            return False
        if self.applies_to is not None and model not in self.applies_to:
            return False
        if model in self.excludes:
            return False
        if self.classes is not None and _fleet.mapping_class(code, "size_class") not in self.classes:
            return False
        return True

    def wrap(self, perf: Callable) -> Callable:
        def fn(inner, code, d):
            r = inner(code, d)
            if r is None or self.fraction == 0.0 or not self._selected(code):
                return r
            ref = inner(code, self.ref_nm) if self.mode == "per_departure" else None
            out = dict(r)
            keys = ["fuel_kg", "fuel_phase_kg"]
            if self.nox_follows_fuel:
                keys += ["nox_kg", "species_kg"]
            for k in keys:
                if k in r:
                    out[k] = _combine(r[k], ref[k] if ref is not None else None,
                                      self.fraction, self.mode)
            return out

        extra = None
        if self.mode == "per_departure":
            extra = lambda pairs: [(c, self.ref_nm) for c in sorted({c for c, _ in pairs})]  # noqa: E731
        return _Wrapped(perf, fn, extra)

    def describe(self) -> str:
        return (f"FuelBias({self.fraction:+.4f},{self.mode}"
                f"{',applies_to=' + '|'.join(sorted(self.applies_to)) if self.applies_to else ''}"
                f"{',excludes=' + '|'.join(sorted(self.excludes)) if self.excludes else ''}"
                f"{',nox_follows_fuel=False' if not self.nox_follows_fuel else ''})")


def _treatment_mask(perf: Callable, treatment: str) -> Callable:
    """Return None for codes the run's treatment leaves unmapped (consistency
    with fleet.mapping_class, which the pipeline cross-checks)."""
    def fn(inner, code, d):
        if _fleet.mapping_class(code, treatment) == "unmapped":
            return None
        return inner(code, d)

    w = _Wrapped(perf, fn)
    inner_prefetch = w.prefetch

    def prefetch(pairs):
        inner_prefetch([(c, d) for c, d in pairs
                        if _fleet.mapping_class(c, treatment) != "unmapped"])
    w.prefetch = prefetch  # type: ignore[method-assign]
    return w


# ═══════════════════════════════════════════════════════════════════════════
# run configuration, levels, axes
# ═══════════════════════════════════════════════════════════════════════════
@dataclass(frozen=True)
class RunConfig:
    demand_path: str
    t100_paths: Tuple[str, ...]
    hubs: Tuple[str, ...]
    p2p_rule: str = "observed"
    hub_assign: str = "nearest"
    unmapped_treatment: str = "size_class"
    scale: float = 1.0
    perf_transforms: Tuple[Any, ...] = ()
    extra: Tuple[Tuple[str, Any], ...] = ()  # extra kwargs for run_pipeline (future rules)
    #: NW-46 v2: ground_emissions.GroundParams (None = no ground phase).  The ground callable
    #: is built per run from these, the run's ``species`` (in ``extra``) and its unmapped treatment.
    ground_params: Optional[Any] = None


def with_extra(cfg: "RunConfig", **kw: Any) -> "RunConfig":
    """cfg with run_pipeline keywords set (existing keys replaced, None removes a key, order canonical), so two levels
    that end up with the same options are the same RunConfig and run once."""
    d = dict(cfg.extra)
    for k, v in kw.items():
        if v is None:
            d.pop(k, None)       # None = back to the pipeline default (so equal options are equal configs)
        else:
            d[k] = v
    return replace(cfg, extra=tuple(sorted(d.items())))


@dataclass(frozen=True)
class Level:
    label: str
    configs: Tuple[RunConfig, ...]
    note: str = ""
    #: ((reported_metric, source_metric), ...): if set, this level yields rows ONLY
    #: for these pairs, the value of ``source_metric`` reported as ``reported_metric``
    #: and compared with its baseline (e.g. the exposure proxy at another radius R).
    alias: Tuple[Tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Axis:
    name: str
    proxy: str
    levels: Tuple[Level, ...]
    pending: Optional[str] = None  # dependency that must land first


def pending_axis(name: str, proxy: str, depends_on: str) -> Axis:
    """Declare an axis that cannot run yet (listed as pending in the table)."""
    return Axis(name=name, proxy=proxy, levels=(), pending=depends_on)


def _pct(x: float) -> str:
    return f"{x * 100:+.1f}%"


# ── input perturbations (files) ─────────────────────────────────────────────
def scale_t100_load_factor(
    src_paths: Sequence[str],
    dst_dir,
    factor: float,
    *,
    hubs: Sequence[str] = (),
    tilt: Optional[float] = None,
) -> List[str]:
    """Write copies of T-100 CSVs with PASSENGERS scaled (so load factor scales).

    PASSENGERS' = PASSENGERS * factor * m, with m = (1 + tilt) for segments
    with ORIGIN or DEST in *hubs* and (1 - tilt) otherwise (m = 1 without
    tilt).  When the result would exceed SEATS it is capped at
    max(SEATS, original PASSENGERS) so a load factor above 1 is never created
    and no cap lowers an existing value.  All other columns are untouched.
    Returns the written paths (same basenames as the sources).
    """
    if not (isinstance(factor, (int, float)) and math.isfinite(factor)) or factor <= 0:
        raise ValueError(f"load-factor factor must be finite and > 0, got {factor!r}")
    if tilt is not None and not (math.isfinite(tilt) and -1.0 < tilt < 1.0):
        raise ValueError(f"tilt must be in (-1, 1), got {tilt!r}")
    hubset = {h.upper() for h in hubs}
    dst = pathlib.Path(dst_dir)
    dst.mkdir(parents=True, exist_ok=True)
    out_paths: List[str] = []
    for src in src_paths:
        sp = pathlib.Path(src)
        with open(sp, newline="", encoding="utf-8") as f:
            rdr = csv.DictReader(f)
            fields = rdr.fieldnames
            rows = list(rdr)
        for r in rows:
            m = factor
            if tilt is not None:
                at_hub = r["ORIGIN"].upper() in hubset or r["DEST"].upper() in hubset
                m *= (1.0 + tilt) if at_hub else (1.0 - tilt)
            try:
                pax = float(r["PASSENGERS"])
                seats = float(r["SEATS"])
            except ValueError:
                continue  # unparseable row stays as-is (pipeline coerces/drops it itself)
            new = pax * m
            if m > 1.0 and seats > 0:
                new = min(new, max(seats, pax))
            r["PASSENGERS"] = repr(new)
        dp = dst / sp.name
        with open(dp, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)
        out_paths.append(str(dp))
    return out_paths


def enumerate_hub_sets(candidates: Sequence[str], sizes: Sequence[int] = (1, 2)) -> List[Tuple[str, ...]]:
    """All hub subsets of the given sizes, each in candidate order (deterministic)."""
    cands = [c.upper() for c in candidates]
    out: List[Tuple[str, ...]] = []
    for k in sizes:
        out.extend(itertools.combinations(cands, k))
    return out


def top_airports_by_demand(demand_path: str, n: int) -> Tuple[str, ...]:
    """The n airports with most (origin + destination) passengers; ties by code."""
    tot: Dict[str, float] = {}
    with open(demand_path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            p = float(row["passengers"])
            for k in ("origin", "destination"):
                a = row[k].strip().upper()
                tot[a] = tot.get(a, 0.0) + p
    return tuple(a for a, _ in sorted(tot.items(), key=lambda kv: (-kv[1], kv[0]))[:n])


# ── axis builders ───────────────────────────────────────────────────────────
def fuel_bias_axis(
    base: RunConfig,
    *,
    uniform: Sequence[float] = (0.08, 0.115, 0.15),
    per_departure: Sequence[float] = (0.08, 0.15),
    measured_only: Sequence[float] = (0.08, 0.15),
    unmeasured_only: Sequence[float] = (0.08, 0.15),
) -> Axis:
    """OpenAP fuel bias, the T-2 check's +8..+15% (task NW-46).

    uniform         proportional bias on every aircraft (shared bias).
    per_departure   a fixed extra mass per departure (taxi/APU-like).
    measured_only   proportional, only on the five narrowbody models the T-2
                    check measured (a320/b738/b739/a319/b737).
    unmeasured_only proportional, on every other model (the T-2 check cannot
                    say whether regional jets / widebodies are biased).
    """
    levels: List[Level] = []

    def add(label: str, bias: FuelBias, note: str) -> None:
        levels.append(Level(label, (replace(base, perf_transforms=base.perf_transforms + (bias,)),), note))

    for b in uniform:
        add(f"uniform {_pct(b)}", FuelBias(b),
            "fuel and NOx of every departure scaled by (1+b): shared multiplicative bias")
    for b in per_departure:
        add(f"per-departure {_pct(b)}", FuelBias(b, mode="per_departure"),
            "fixed extra fuel/NOx per departure = b x a 1000 nm flight of the same aircraft")
    for b in measured_only:
        add(f"T-2-measured types only {_pct(b)}", FuelBias(b, applies_to=T2_MEASURED_OPENAP),
            "bias on a320/b738/b739/a319/b737 only")
    for b in unmeasured_only:
        add(f"unmeasured types only {_pct(b)}", FuelBias(b, excludes=T2_MEASURED_OPENAP),
            "bias on every model except the five T-2-measured narrowbodies")
    return Axis("openap_fuel_bias",
                "OpenAP per-flight fuel/NOx is biased low vs BTS T-2 (8-15%, NW-22 check)",
                tuple(levels))


def load_factor_axis(
    base: RunConfig,
    work,
    *,
    factors: Sequence[float] = (0.9, 1.1),
    tilts: Sequence[float] = (0.1, -0.1),
) -> Axis:
    """Load-factor perturbation of the T-100 passengers/seats proxy.

    A uniform factor f scales every segment's load factor by f (capped at 1).
    A tilt t raises hub-touching segments' load factor by (1+t) and lowers the
    others' by (1-t) (hubs fill more than thin spokes, or the reverse).
    Perturbed T-100 copies are written under *work*.
    """
    work = pathlib.Path(work)
    levels: List[Level] = []
    for f in factors:
        d = work / f"lf_x{f!r}"
        paths = scale_t100_load_factor(base.t100_paths, d, f)
        levels.append(Level(f"load factor x{f:g}", (replace(base, t100_paths=tuple(paths)),),
                            "every T-100 segment's passengers x factor, load factor capped at 1"))
    for t in tilts:
        d = work / f"lf_tilt{t!r}"
        paths = scale_t100_load_factor(base.t100_paths, d, 1.0, hubs=base.hubs, tilt=t)
        levels.append(Level(f"load factor hub tilt {_pct(t)}", (replace(base, t100_paths=tuple(paths)),),
                            "hub-touching segments x(1+t), other segments x(1-t)"))
    return Axis("load_factor", "load factor from T-100 passengers/seats (flight count = load / (seats x LF))",
                tuple(levels))


def lf_guard_axis(
    base: RunConfig,
    *,
    lf_floors: Sequence[float] = (0.0, 0.3, 0.7),
    min_seats: Sequence[float] = (0.0, 5.0, 20.0),
) -> Axis:
    """NW-57 flight-count guard: floor on segment load factor / seats per departure.

    Baseline is the pipeline default (lf_floor 0.5, min seats 10).  Levels vary
    one parameter at a time; (0, 0) is the unguarded pre-NW-57 behaviour.
    """
    levels: List[Level] = [Level(
        "unguarded (lf_floor 0, min seats 0)",
        (with_extra(base, lf_floor=0.0, min_seats_per_departure=0.0),),
        "pre-NW-57: flights use each segment's observed T-100 load factor and seats")]
    for f in lf_floors:
        if f != 0.0:
            levels.append(Level(f"lf_floor {f:g}", (with_extra(base, lf_floor=f),),
                                "floor on segment load factor"))
    for m in min_seats:
        if m != 0.0:
            levels.append(Level(f"min seats {m:g}", (with_extra(base, min_seats_per_departure=m),),
                                "floor on segment seats per departure"))
    return Axis("lf_guard", "flight-count guard on degenerate T-100 load factors (NW-57)", tuple(levels))


def unmapped_axis(base: RunConfig) -> Axis:
    """Unmapped-aircraft treatment: the other of size_class / exclude."""
    other = "exclude" if base.unmapped_treatment == "size_class" else "size_class"
    note = {"exclude": "codes with no OpenAP model carry zero fuel/NOx (lower bound)",
            "size_class": "codes with no OpenAP model use a size-class fallback model"}[other]
    return Axis("unmapped_treatment", "aircraft with no OpenAP model (~12% of national departures, NW-37)",
                (Level(other, (replace(base, unmapped_treatment=other),), note),))


def quarter_axis(base: RunConfig, quarter_inputs: Mapping[int, Tuple[str, Sequence[str]]]) -> Axis:
    """Season: each quarter's demand + T-100 months, plus 'annual' = their sum."""
    cfgs = {q: replace(base, demand_path=d, t100_paths=tuple(t)) for q, (d, t) in sorted(quarter_inputs.items())}
    levels = [Level(f"Q{q}", (c,), "that quarter's DB1B demand and T-100 months") for q, c in cfgs.items()]
    levels.append(Level("annual", tuple(cfgs.values()), "sum of the quarterly runs"))
    return Axis("quarter", "season: DB1B quarter and T-100 months", tuple(levels))


def hub_assign_axis(base: RunConfig) -> Axis:
    """Hub assignment: the other of nearest / first."""
    other = "first" if base.hub_assign == "nearest" else "nearest"
    note = {"first": "every non-hub assigned to the first hub in the list",
            "nearest": "every non-hub assigned to its nearest hub"}[other]
    return Axis("hub_assign", "hub assignment rule (nearest vs first; ADR pending, NW-34)",
                (Level(other, (replace(base, hub_assign=other),), note),))


def hub_set_axis(base: RunConfig, hub_sets: Mapping[str, Sequence[str]]) -> Axis:
    """Alternative hub sets (label -> hubs)."""
    levels = tuple(Level(label, (replace(base, hubs=tuple(h.upper() for h in hubs)),),
                         "hubs: " + ",".join(h.upper() for h in hubs))
                   for label, hubs in hub_sets.items())
    return Axis("hub_set", "hub set (undecided, NW-34)", levels)


def p2p_rule_axis(base: RunConfig, rules: Sequence[str] = ("all",)) -> Axis:
    """P2P nonstop rules the pipeline currently implements (not the ADR 0007
    range-feasibility rule: that is a pending_axis until NW-32/NW-33 land)."""
    return Axis("p2p_rule", "P2P nonstop rule among the implemented rules",
                tuple(Level(r, (replace(base, p2p_rule=r),), f"p2p_rule={r}")
                      for r in rules if r != base.p2p_rule))


def demand_scale_axis(base: RunConfig, scales: Sequence[float] = (0.9, 1.1)) -> Axis:
    """Scale all demand (the DB1B x10 sampling assumption, and demand coverage)."""
    return Axis("demand_scale", "DB1B 10% sample x10 / demand coverage",
                tuple(Level(f"demand x{s:g}", (replace(base, scale=base.scale * s),),
                            "all OD passengers multiplied by the factor") for s in scales))


# ── NW-46 v2 axes ───────────────────────────────────────────────────────────
def gauge_axis(base: RunConfig, *, scales: Sequence[float] = (0.5, 1.5)) -> Axis:
    """Aircraft-size response to routed demand (ADR 0015, NW-60): the other gauge mode, and the
    responsive rule with both calibrated elasticities scaled (0.5 / 1.5).

    The baseline's own mode is read from ``base.extra['gauge']`` (default 'observed'); the level for
    the OTHER mode is added, plus 'responsive x<s>' for every scale (the scale-1 level is the
    responsive baseline itself).  ``gauge_scale`` multiplies the seats and load-factor elasticities.
    """
    mode = dict(base.extra).get("gauge", _pipeline.DEFAULT_GAUGE)
    levels: List[Level] = []
    if mode != "observed":
        levels.append(Level("gauge observed", (with_extra(base, gauge="observed", gauge_scale=None),),
                            "each leg keeps its T-100 (or origin-band) mix, seats per departure and load factor"))
    elif mode != "responsive":
        levels.append(Level("gauge responsive", (with_extra(base, gauge="responsive", gauge_scale=None),),
                            "aircraft size and load factor respond to routed passengers (calibrated, scale 1)"))
    for sc in scales:
        levels.append(Level(f"gauge responsive x{sc:g}",
                            (with_extra(base, gauge="responsive", gauge_scale=float(sc)),),
                            f"responsive rule with both elasticities x{sc:g}"))
    return Axis("gauge", "aircraft size responds to leg demand (ADR 0015, NW-60)", tuple(levels))


def ground_axis(base: RunConfig) -> Axis:
    """Ground (taxi/idle + APU, ADR 0012, NW-55): ground off; ICAO default taxi times instead of BTS
    airport means; APU off.  The baseline must have ``ground_params`` set.  Flight-phase fuel and NOx
    (the two mass metrics) do not change; the near-ground proxy does."""
    gp = base.ground_params
    if gp is None:
        raise ValueError("ground_axis needs a baseline with ground_params set")
    return Axis("ground", "taxi/idle and APU emissions at the airport (ADR 0012, NW-55)", (
        Level("ground off", (replace(base, ground_params=None),),
              "no GND phase: the proxy then sees LTO only"),
        Level("taxi source icao", (replace(base, ground_params=replace(gp, taxi_source="icao")),),
              "ICAO Doc 9889 default taxi times (19 min out, 7 min in) at every airport"),
        Level("APU off", (replace(base, ground_params=replace(gp, apu=False)),),
              "taxi/idle only"),
    ))


def p2p_params_axis(base: RunConfig, *, floors: Sequence[float] = (0.0, 5.0),
                    alternates_nm: Sequence[float] = (100.0,)) -> Axis:
    """ADR 0009 parameters of the constructed P2P network: demand floor (passengers per day each way;
    baseline P2PParams default 1) and the alternate distance in the payload-range reserve (baseline 200 nm).
    The parameters also set the leg-fill (NW-56) and gauge rules, which share them."""
    import p2p_rule as _p2p
    from payload_range import RangeParams
    p0 = dict(base.extra).get("p2p_params") or _p2p.P2PParams()
    levels: List[Level] = []
    for f in floors:
        if f != p0.floor_pax_per_day:
            levels.append(Level(f"demand floor {f:g} pax/day",
                                (with_extra(base, p2p_params=replace(p0, floor_pax_per_day=float(f))),),
                                "a pair below this demand per day stays connecting"))
    for a in alternates_nm:
        if a != p0.range_params.reserve_alternate_nm:
            rp = replace(p0.range_params, reserve_alternate_nm=float(a))
            levels.append(Level(f"alternate {a:g} nm",
                                (with_extra(base, p2p_params=replace(p0, range_params=rp)),),
                                "alternate-airport distance in the reserve of the payload-range test"))
    return Axis("p2p_adr0009_params", "ADR 0009 P2P construction parameters (demand floor, reserve alternate)",
                tuple(levels))


def leg_fallback_axis(base: RunConfig) -> Axis:
    """Leg-fill fallback tier (NW-56): network-wide band pool (baseline) vs excluded (such legs are
    left unpriced, so both structures' totals become lower bounds; their share is on each row)."""
    return Axis("leg_fill_fallback", "aircraft mix of a leg the origin's band pool cannot price (NW-56)",
                (Level("exclude network band", (with_extra(base, leg_mix_fallback="exclude"),),
                       "legs priced only by the origin's own band pool; others unpriced (lower bound)"),))


# ═══════════════════════════════════════════════════════════════════════════
# runner
# ═══════════════════════════════════════════════════════════════════════════
_sha_cache: Dict[str, str] = {}


def _sha(path: str) -> str:
    if path not in _sha_cache:
        _sha_cache[path] = hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()
    return _sha_cache[path]


def _describe(cfg: RunConfig) -> Dict[str, Any]:
    return {
        "demand": {"name": pathlib.Path(cfg.demand_path).name, "sha256": _sha(cfg.demand_path)},
        "t100": [{"name": pathlib.Path(p).name, "sha256": _sha(p)} for p in cfg.t100_paths],
        "hubs": list(cfg.hubs),
        "p2p_rule": cfg.p2p_rule,
        "hub_assign": cfg.hub_assign,
        "unmapped_treatment": cfg.unmapped_treatment,
        "scale": cfg.scale,
        "perf_transforms": [t.describe() if hasattr(t, "describe") else type(t).__name__
                            for t in cfg.perf_transforms],
        "extra": {k: repr(v) for k, v in cfg.extra},
        "ground": (cfg.ground_params.as_dict() if cfg.ground_params is not None else None),
    }


#: Per-structure completeness fields copied into each run record so a level
#: whose run is incomplete (unmapped aircraft, segments absent from the T-100
#: mix) is visible next to its numbers.
_DIAG_KEYS = ("flights", "passengers", "unmapped_share", "missing_segment_count",
              "missing_segment_passengers")


def _make_ground(params: Any, species: Sequence[str], treatment: str) -> Callable:
    """The ground callable of one run (ground_emissions.GroundPerf).  Module-level so tests can replace it."""
    import ground_emissions
    return ground_emissions.GroundPerf(tuple(species), params, treatment=treatment)


def _execute(cfg: RunConfig, metrics: Sequence[Metric], base_perf: Callable,
             run_dir: pathlib.Path, label: str):
    perf: Callable = _treatment_mask(base_perf, cfg.unmapped_treatment)
    for t in cfg.perf_transforms:
        perf = t.wrap(perf)
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)
    kw = dict(cfg.extra)
    if cfg.ground_params is not None:
        sp = kw.get("species")
        if not sp:
            raise ValueError(f"{label!r}: ground emissions need a species run (RunConfig.extra 'species')")
        kw["ground"] = _make_ground(cfg.ground_params, sp, cfg.unmapped_treatment)
    rc = _pipeline.run_pipeline(
        cfg.demand_path, list(cfg.hubs), list(cfg.t100_paths), str(run_dir), perf,
        p2p_rule=cfg.p2p_rule, scale=cfg.scale, hub_assign=cfg.hub_assign,
        unmapped_treatment=cfg.unmapped_treatment, **kw,
    )
    if rc != 0:
        raise RuntimeError(f"pipeline run failed (rc={rc}) for {label!r}; "
                           "the sensitivity table must not omit a level silently")
    totals = json.loads((run_dir / "pipeline_totals.json").read_text(encoding="utf-8"))
    run = RunOutput(totals=totals, out_dir=run_dir, config=cfg)
    vals: Dict[str, Tuple[float, float]] = {}
    for m in metrics:
        if m.extract is None:
            continue
        p, h = m.extract(run)
        vals[m.name] = (float(p), float(h))
    diag = {s: {k: totals[s][k] for k in _DIAG_KEYS if k in totals[s]}
            for s in ("p2p", "hub_spoke")}
    return vals, diag


def run_sensitivity(
    baseline: RunConfig,
    axes: Sequence[Axis],
    metrics: Sequence[Metric],
    base_perf: Callable,
    workdir,
    *,
    scope: str = "scope",
    keep_runs: bool = False,
    log: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Run the baseline and every level of every axis; return the table dict.

    Identical RunConfigs are executed once.  A failed run raises RuntimeError
    naming the level (never silently skipped).  Metric extraction errors
    propagate.
    """
    workdir = pathlib.Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    live = [m for m in metrics if m.extract is not None]
    shown = [m for m in live if not m.hidden]
    pending_metrics = [{"metric": m.name, "depends_on": m.pending_reason}
                       for m in metrics if m.extract is None]
    memo: Dict[RunConfig, Tuple[int, Dict[str, Tuple[float, float]]]] = {}
    runs_meta: Dict[str, Any] = {}

    def run_cfg(cfg: RunConfig, label: str) -> Tuple[int, Dict[str, Tuple[float, float]]]:
        if cfg in memo:
            return memo[cfg]
        rid = len(memo)
        if log:
            log(f"[run {rid}] {label}")
        rd = workdir / "runs" / f"run{rid:03d}"
        vals, diag = _execute(cfg, live, base_perf, rd, label)
        if not keep_runs:
            shutil.rmtree(rd, ignore_errors=True)
        memo[cfg] = (rid, vals)
        runs_meta[f"run{rid:03d}"] = {"label": label, **_describe(cfg), "diagnostics": diag}
        return memo[cfg]

    def level_values(configs: Sequence[RunConfig], label: str):
        ids, acc = [], {m.name: ([], []) for m in live}
        miss = {"p2p": [0.0, 0.0], "hub_spoke": [0.0, 0.0]}  # missing pax, pax
        for c in configs:
            rid, vals = run_cfg(c, label)
            ids.append(f"run{rid:03d}")
            for st in miss:
                d = runs_meta[f"run{rid:03d}"]["diagnostics"][st]
                miss[st][0] += float(d.get("missing_segment_passengers", 0.0))
                miss[st][1] += float(d.get("passengers", 0.0))
            for name, (p, h) in vals.items():
                acc[name][0].append(p)
                acc[name][1].append(h)
        comp = {
            "p2p_missing_pax_share": miss["p2p"][0] / miss["p2p"][1] if miss["p2p"][1] else None,
            "hs_missing_pax_share": miss["hub_spoke"][0] / miss["hub_spoke"][1] if miss["hub_spoke"][1] else None,
        }
        return ids, {n: (math.fsum(p), math.fsum(h)) for n, (p, h) in acc.items()}, comp

    base_ids, base_vals, base_comp = level_values([baseline], "baseline")
    baseline_stats = {n: diff_stats(*v) for n, v in base_vals.items()}

    rows: List[Dict[str, Any]] = []
    summary: List[Dict[str, Any]] = []
    pending_axes: List[Dict[str, Any]] = []
    axes_meta: List[Dict[str, Any]] = []
    for ax in axes:
        if ax.pending is not None:
            pending_axes.append({"axis": ax.name, "proxy": ax.proxy, "depends_on": ax.pending})
            continue
        axes_meta.append({"axis": ax.name, "proxy": ax.proxy,
                          "levels": [{"level": l.label, "note": l.note} for l in ax.levels]})
        ax_rows: List[Dict[str, Any]] = []
        for lvl in ax.levels:
            ids, vals, comp = level_values(lvl.configs, f"{ax.name}/{lvl.label}")
            pairs = list(lvl.alias) if lvl.alias else [(m.name, m.name) for m in shown]
            by_name = {m.name: m for m in live}
            for rep, src in pairs:
                m = by_name[rep]
                st = diff_stats(*vals[src])
                b = baseline_stats[rep]
                ax_rows.append({
                    "scope": scope, "axis": ax.name, "level": lvl.label, "metric": m.name,
                    "unit": m.unit,
                    "p2p": st["p2p"], "hub_spoke": st["hub_spoke"],
                    "abs_diff": st["abs_diff"], "rel_diff": st["rel_diff"], "sign": st["sign"],
                    "baseline_sign": b["sign"],
                    "rel_diff_shift": (None if st["rel_diff"] is None or b["rel_diff"] is None
                                       else st["rel_diff"] - b["rel_diff"]),
                    "survives": sign_survives(b["sign"], st["sign"]),
                    **comp,
                    "runs": ids,
                })
        rows.extend(ax_rows)
        ax_metrics = shown if not any(l.alias for l in ax.levels) else \
            [m for m in shown if any(r["metric"] == m.name for r in ax_rows)]
        for m in ax_metrics:
            mr = [r for r in ax_rows if r["metric"] == m.name]
            rels = [r["rel_diff"] for r in mr if r["rel_diff"] is not None]
            summary.append({
                "axis": ax.name, "metric": m.name, "levels": len(mr),
                "survive": sum(1 for r in mr if r["survives"]),
                "all_survive": all(r["survives"] for r in mr),
                "min_rel_diff": min(rels) if rels else None,
                "max_rel_diff": max(rels) if rels else None,
            })

    return {
        "scope": scope,
        "baseline": baseline_stats,
        "baseline_completeness": base_comp,
        "baseline_config": {"label": "baseline", **_describe(baseline)},
        "rows": rows,
        "summary": summary,
        "axes": axes_meta,
        "pending_axes": pending_axes,
        "pending_metrics": pending_metrics,
        "model_notes": sorted({m.model_note for m in live if m.model_note}),
        "runs": runs_meta,
    }


# ═══════════════════════════════════════════════════════════════════════════
# outputs
# ═══════════════════════════════════════════════════════════════════════════
_MODEL_TEXT = """\
SENSITIVITY HARNESS - sensitivity.py NW-46
==========================================
What it does
  Reruns pipeline.run_pipeline (public signature only) under declared
  perturbations of each proxy, one axis at a time, and tabulates for each
  metric: P2P value, hub-and-spoke value, absolute difference (HS - P2P),
  relative difference ((HS - P2P) / P2P), its sign, and whether the sign
  equals the baseline sign ('survives').  A difference that collapses to zero
  (|relative| <= 1e-9) does NOT survive.  A level whose run fails raises; it
  is never omitted.

Axes (levels in the table)
  openap_fuel_bias   +8/+11.5/+15% uniform (proportional); per-departure
                     (fixed mass = b x fuel of a 1000 nm flight); only on the
                     five T-2-measured narrowbody models; only on all others.
                     Range taken from the task (T-2 check: OpenAP 8-15% below
                     BTS T-2 fuel per nm).  Inverting a shortfall of 8-15%
                     exactly would give +8.7..+17.6%; T-2 also includes
                     taxi/APU and non-revenue flying, so the T-2 gap is not
                     purely an OpenAP bias.  Treated as a declared range.
  load_factor        T-100 passengers x0.9 / x1.1 (cap at 1.0); hub-tilt +/-10%
                     (hub-touching segments x(1+t), others x(1-t)).
  unmapped_treatment size_class (default) vs exclude (zero fuel).
  quarter            Q1..Q4 and annual (sum of quarters; hubs, rule fixed).
  hub_assign         nearest (default) vs first.
  hub_set            alternative hub sets (see the table's hub_set levels).
  p2p_rule           implemented rules only ('all' vs 'observed').
  demand_scale       all demand x0.9 / x1.1 (DB1B x10 assumption).

Pending (listed in the table, no numbers fabricated)
  P2P range-feasibility rule (ADR 0007): NW-32 / NW-33.
  Exposure and mortality metrics: NW-43 / NW-44.  Plug in as Metric objects.

Flagged modelling choices (not ADRs; reversible)
  * One-at-a-time perturbations, declared ranges, not distributions.
  * Fuel-bias levels also scale NOx (the burn model is biased, not only the
    fuel total) unless nox_follows_fuel=False.
  * Per-departure bias reference stage length: 1000 nm.
  * 'annual' sums quarters with the SAME hubs/rule; additive metrics only.
  * Load-factor perturbation edits the T-100 passengers column; the pipeline
    then recomputes seats-weighted load factors itself.

Completeness
  Fuel/NOx of passengers routed on segments absent from the T-100 mix are not
  computed (pipeline missing_segment_passengers).  Every row carries the
  missing-passenger share of each structure; compare levels only with that
  share in view (e.g. p2p_rule 'all' routes thousands of OD pairs on
  segments no airline flew, so its P2P fuel is a large undercount).

Not a finding: outputs of a modelled prototype.  A sign that survives these
perturbations on fuel and NOx says nothing yet about exposure or mortality.
"""


def _fmt(x: Any) -> str:
    if x is None:
        return ""
    if isinstance(x, bool):
        return "yes" if x else "NO"
    if isinstance(x, float):
        return repr(x)
    return str(x)


def _md_num(x: Optional[float], pct: bool = False) -> str:
    if x is None:
        return "n/a"
    return f"{x * 100:+.2f}%" if pct else f"{x:,.6g}"


def write_outputs(table: Dict[str, Any], out_dir, *, model_extra: str = "") -> None:
    """Write sensitivity_table.{json,csv,md} and MODEL.txt (deterministic).
    ``model_extra`` (e.g. the scope-specific description of a rerun) is appended to MODEL.txt."""
    out = pathlib.Path(out_dir)
    (out / "sensitivity_table.json").write_text(
        json.dumps(table, indent=2, sort_keys=False) + "\n", encoding="utf-8")

    cols = ["scope", "axis", "level", "metric", "unit", "p2p", "hub_spoke", "abs_diff",
            "rel_diff", "rel_diff_shift", "sign", "baseline_sign", "survives",
            "p2p_missing_pax_share", "hs_missing_pax_share"]
    with open(out / "sensitivity_table.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(cols)
        for m, st in table["baseline"].items():
            w.writerow([table["scope"], "baseline", "baseline", m, "", repr(st["p2p"]),
                        repr(st["hub_spoke"]), repr(st["abs_diff"]), _fmt(st["rel_diff"]), "",
                        st["sign"], st["sign"], "yes",
                        _fmt(table["baseline_completeness"]["p2p_missing_pax_share"]),
                        _fmt(table["baseline_completeness"]["hs_missing_pax_share"])])
        for r in table["rows"]:
            w.writerow([_fmt(r[c]) for c in cols])

    L: List[str] = [f"# Sensitivity of the hub-and-spoke vs point-to-point difference: {table['scope']}", ""]
    L += ["Difference = hub-and-spoke minus point-to-point; relative to point-to-point. "
          "'Survives' = sign equals the baseline sign. Outputs of a modelled prototype, not findings.", ""]
    bc = table.get("baseline_completeness", {})
    L += ["## Baseline", "", f"Share of passengers on segments absent from the T-100 mix (their fuel is NOT computed): "
          f"P2P {_md_num(bc.get('p2p_missing_pax_share'), True)}, hub-and-spoke {_md_num(bc.get('hs_missing_pax_share'), True)}.",
          "A level with a different missing share is not like-for-like.", "",
          "| metric | P2P | hub-and-spoke | HS - P2P | relative | sign |", "|---|---|---|---|---|---|"]
    for m, st in table["baseline"].items():
        L.append(f"| {m} | {_md_num(st['p2p'])} | {_md_num(st['hub_spoke'])} | "
                 f"{_md_num(st['abs_diff'])} | {_md_num(st['rel_diff'], True)} | {st['sign']:+d} |")
    L.append("")
    L += ["## Does the sign survive?", "", "| axis | metric | levels | survive | all survive | relative-difference range |",
          "|---|---|---|---|---|---|"]
    for s in table["summary"]:
        rng = ("n/a" if s["min_rel_diff"] is None else
               f"{_md_num(s['min_rel_diff'], True)} to {_md_num(s['max_rel_diff'], True)}")
        L.append(f"| {s['axis']} | {s['metric']} | {s['levels']} | {s['survive']} | "
                 f"{'yes' if s['all_survive'] else 'NO'} | {rng} |")
    L.append("")
    for ax in table["axes"]:
        L += [f"## {ax['axis']}", "", f"Proxy: {ax['proxy']}", ""]
        L += ["| level | metric | P2P | hub-and-spoke | relative | shift vs baseline | sign survives | missing pax P2P / HS |",
              "|---|---|---|---|---|---|---|---|"]
        for r in table["rows"]:
            if r["axis"] == ax["axis"]:
                L.append(f"| {r['level']} | {r['metric']} | {_md_num(r['p2p'])} | {_md_num(r['hub_spoke'])} | "
                         f"{_md_num(r['rel_diff'], True)} | {_md_num(r['rel_diff_shift'], True)} | "
                         f"{'yes' if r['survives'] else 'NO'} | "
                         f"{_md_num(r.get('p2p_missing_pax_share'), True)} / "
                         f"{_md_num(r.get('hs_missing_pax_share'), True)} |")
        L.append("")
    L += ["## Pending (not computed)", ""]
    for p in table["pending_axes"]:
        L.append(f"- axis **{p['axis']}**: {p['proxy']} - pending {p['depends_on']}")
    for p in table["pending_metrics"]:
        L.append(f"- metric **{p['metric']}** - pending {p['depends_on']}")
    if not table["pending_axes"] and not table["pending_metrics"]:
        L.append("- none")
    L.append("")
    (out / "sensitivity_table.md").write_text("\n".join(L), encoding="utf-8")
    model = _MODEL_TEXT
    for note in table.get("model_notes", []):   # e.g. NW-58: ADR 0013 proxy limitations
        model += "\n" + note.rstrip("\n") + "\n"
    if model_extra:
        model += "\n" + model_extra.rstrip("\n") + "\n"
    (out / "MODEL.txt").write_text(model, encoding="utf-8")
