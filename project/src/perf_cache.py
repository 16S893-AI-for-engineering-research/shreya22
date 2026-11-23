"""
perf_cache.py — cached, optionally parallel / persistent per-flight performance
function for the national run (NW-36).

``CachedPerf`` is a drop-in for the inline ``_real_perf`` wrapper that used to
live in ``cli.main_pipeline``:

* BTS aircraft code -> OpenAP code through ``fleet.openap_code(code,
  treatment)`` (NW-37): exact/proxy table, then the size-class fallback under
  ``treatment='size_class'``; ``None`` (unmapped) returns ``None``.  Under
  ``'exclude'`` this equals the pre-NW-37 ``BTS_TO_OPENAP`` lookup.
* distance is rounded to the nearest 10 nm and the result is cached per
  ``(openap_code, rounded_distance)`` — identical numbers to before.

What is new
-----------
* ``prefetch(pairs, workers)``: evaluate every distinct key up front, in
  parallel processes (OpenAP trajectory generation is CPU-bound pure Python).
  Evaluation is a pure function of its key, so results are identical for any
  worker count.  A failing key is NOT cached and NOT swallowed: the later
  direct call re-raises.
* optional on-disk cache (``path``): JSON, floats stored with ``repr`` so they
  round-trip exactly, guarded by a *fingerprint* (OpenAP version + hash of
  openap_perf.py + rounding step).  A cache with a different fingerprint, or a
  corrupt file, is ignored — stale physics is worse than a slow run.

Species mode (NW-51)
-------------------
``CachedPerf(species=(...))`` additionally returns ``fuel_phase_kg`` and
``species_kg`` ({name: {"LTO","CCD"}}) per flight from
``flight_emissions.flight_species`` (names must be in its registry).  The
legacy ``fuel_kg`` / ``nox_kg`` still come from ``openap_perf.flight_fuel_nox``
exactly as before, so they are bit-identical to a run without species; the
pipeline checks that LTO+CCD reproduces them.  The BTS -> OpenAP lookup
(unmapped treatment) and the 10 nm distance rounding are unchanged.  ``species=None``
(default) is exactly the pre-NW-51 behaviour, including its cache fingerprint.

Only the standard library is imported at module load; OpenAP is imported
lazily inside the evaluation function (so tests with an injected ``evaluate``
never import it).
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import tempfile
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Tuple

#: Distance rounding step (nm) used for cache keys.  Kept identical to the
#: pre-NW-36 CLI wrapper so results do not change.
ROUND_NM = 10.0

_Key = Tuple[str, float]
_Eval = Callable[[str, float], Mapping[str, float]]


def _round_key(distance_nm: float) -> float:
    return round(distance_nm / ROUND_NM) * ROUND_NM


def _default_evaluate(openap_code: str, distance_nm: float, cfg: Optional[Mapping] = None) -> Dict:
    # Top-level (picklable) so it can run inside worker processes.
    # ``cfg`` (species mode, NW-51): {"species": tuple, "fuel_sulfur_ppm", "s6_fraction"}.
    from openap_perf import flight_fuel_nox

    r = flight_fuel_nox(openap_code, distance_nm)
    out: Dict = {"fuel_kg": r["fuel_kg"], "nox_kg": r["nox_kg"]}
    if cfg is not None and cfg.get("species"):
        from flight_emissions import flight_species

        sp = flight_species(
            openap_code, distance_nm, species=tuple(cfg["species"]),
            fuel_sulfur_ppm=cfg["fuel_sulfur_ppm"], s6_fraction=cfg["s6_fraction"],
        )
        out["fuel_phase_kg"] = dict(sp["fuel_kg"])
        out["species_kg"] = {k: dict(v) for k, v in sp["species_kg"].items()}
    return out


def _worker_task(key: _Key, cfg: Optional[Mapping] = None):
    """Process-pool task: returns (key, result-or-None, error-string-or-None)."""
    try:
        return key, _default_evaluate(*key, cfg), None
    except Exception as exc:  # reported, never cached
        return key, None, f"{type(exc).__name__}: {exc}"


def _species_fingerprint(cfg: Mapping) -> str:
    """Extra fingerprint for species mode: set, sulfur assumption, EEDB data and code."""
    here = pathlib.Path(__file__).resolve().parent
    parts = []
    for rel in ("flight_emissions.py", "eedb.py", "../data/eedb_engine_ei.csv"):
        f = here / rel
        parts.append(hashlib.sha256(f.read_bytes()).hexdigest()[:12] if f.exists() else "nosrc")
    return (f";species={','.join(cfg['species'])};sulfur_ppm={cfg['fuel_sulfur_ppm']!r};"
            f"s6={cfg['s6_fraction']!r};emis={'/'.join(parts)}")


def default_fingerprint() -> str:
    """Identify the physics that produced cached numbers."""
    try:
        import openap

        ver = getattr(openap, "__version__", "unknown")
    except Exception:  # pragma: no cover - openap is a hard dependency
        ver = "unavailable"
    src = pathlib.Path(__file__).resolve().parent / "openap_perf.py"
    h = hashlib.sha256(src.read_bytes()).hexdigest()[:16] if src.exists() else "nosrc"
    return f"openap={ver};openap_perf={h};round_nm={ROUND_NM}"


class CachedPerf:
    """Callable ``(bts_code, distance_nm) -> {'fuel_kg','nox_kg'} | None``."""

    def __init__(
        self,
        evaluate: Optional[_Eval] = None,
        code_map: Optional[Mapping[str, Optional[str]]] = None,
        path: Optional[os.PathLike] = None,
        fingerprint: Optional[str] = None,
        workers: int = 1,
        treatment: Optional[str] = None,
        species: Optional[Iterable[str]] = None,
        fuel_sulfur_ppm: Optional[float] = None,
        s6_fraction: Optional[float] = None,
    ) -> None:
        self._custom_eval = evaluate is not None
        # NW-51 species mode (None = legacy fuel/NOx only)
        self._cfg: Optional[Dict] = None
        if species is not None:
            import eedb
            import flight_emissions

            names = tuple(species)
            unknown = [n for n in names if n not in flight_emissions.SPECIES]
            if not names or unknown or len(set(names)) != len(names):
                raise ValueError(
                    f"species must be a non-empty list of distinct registered names; "
                    f"got {names!r}, unknown {unknown}, registered {sorted(flight_emissions.SPECIES)}"
                )
            self._cfg = {
                "species": names,
                "fuel_sulfur_ppm": float(eedb.DEFAULT_FUEL_SULFUR_PPM
                                         if fuel_sulfur_ppm is None else fuel_sulfur_ppm),
                "s6_fraction": float(eedb.DEFAULT_S6_FRACTION
                                     if s6_fraction is None else s6_fraction),
            }
        elif fuel_sulfur_ppm is not None or s6_fraction is not None:
            raise ValueError("fuel_sulfur_ppm / s6_fraction only apply with species=...")
        if evaluate is not None:
            self._evaluate: _Eval = evaluate
        else:
            self._evaluate = lambda code, d, _cfg=self._cfg: _default_evaluate(code, d, _cfg)
        # code_map (tests / explicit override) wins; otherwise resolve through
        # fleet.openap_code under the unmapped-aircraft treatment.
        if code_map is None:
            from fleet import DEFAULT_UNMAPPED_TREATMENT, UNMAPPED_TREATMENTS, openap_code

            if treatment is None:
                treatment = DEFAULT_UNMAPPED_TREATMENT
            if treatment not in UNMAPPED_TREATMENTS:
                raise ValueError(
                    f"unknown unmapped treatment {treatment!r}; "
                    f"expected one of {sorted(UNMAPPED_TREATMENTS)}"
                )
            self.treatment = treatment
            self._lookup: Callable[[str], Optional[str]] = (
                lambda code, _t=treatment: openap_code(code, _t)
            )
        else:
            self.treatment = treatment
            self._lookup = code_map.get
        self._path = pathlib.Path(path) if path is not None else None
        self._fingerprint = fingerprint if fingerprint is not None else default_fingerprint()
        if self._cfg is not None:
            self._fingerprint += _species_fingerprint(self._cfg)
        self.workers = workers
        self._cache: Dict[_Key, Dict] = {}
        self._evaluated = 0
        self._from_disk = 0
        self._prefetch_errors: Dict[_Key, str] = {}
        self._dirty = False
        if self._path is not None:
            self._load()

    # ── persistence ───────────────────────────────────────────────────────
    @staticmethod
    def _enc(key: _Key) -> str:
        return f"{key[0]}|{key[1]!r}"

    def _load(self) -> None:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if data.get("fingerprint") != self._fingerprint:
                return
            loaded: Dict[_Key, Dict] = {}
            for k, v in data["entries"].items():
                code, dist = k.rsplit("|", 1)
                loaded[(code, float(dist))] = self._decode(v)
        except (OSError, ValueError, KeyError, TypeError):
            return  # missing / corrupt / foreign file: ignore, recompute
        self._cache.update(loaded)
        self._from_disk = len(loaded)

    def _decode(self, v) -> Dict:
        if self._cfg is None:
            fuel, nox = v
            return {"fuel_kg": float(fuel), "nox_kg": float(nox)}
        fuel, nox, fphase, sp = v
        return self._normalise({"fuel_kg": fuel, "nox_kg": nox, "fuel_phase_kg": fphase,
                                "species_kg": sp})

    def _encode(self, v: Mapping):
        if self._cfg is None:
            return [v["fuel_kg"], v["nox_kg"]]
        return [v["fuel_kg"], v["nox_kg"], v["fuel_phase_kg"], v["species_kg"]]

    def _normalise(self, r: Mapping) -> Dict:
        """Cache entry from an evaluator result; species mode demands the species."""
        hit: Dict = {"fuel_kg": float(r["fuel_kg"]), "nox_kg": float(r["nox_kg"])}
        if self._cfg is not None:
            want = set(self._cfg["species"])
            sp = r.get("species_kg")
            fp = r.get("fuel_phase_kg")
            if not sp or not fp or set(sp) != want:
                raise ValueError(
                    f"species mode: evaluator must return fuel_phase_kg and species_kg for exactly "
                    f"{sorted(want)}; got {sorted(sp) if sp else None}"
                )
            hit["fuel_phase_kg"] = {ph: float(x) for ph, x in fp.items()}
            hit["species_kg"] = {n: {ph: float(x) for ph, x in sp[n].items()} for n in self._cfg["species"]}
        return hit

    def emission_config(self) -> Optional[Dict]:
        """Species-mode parameters (names, fuel-sulfur assumption), or None in legacy mode."""
        if self._cfg is None:
            return None
        return {"species": list(self._cfg["species"]),
                "fuel_sulfur_ppm": self._cfg["fuel_sulfur_ppm"],
                "s6_fraction": self._cfg["s6_fraction"]}

    def save(self) -> None:
        """Write the cache atomically (no-op without a path)."""
        if self._path is None:
            return
        entries = {
            self._enc(k): self._encode(v)
            for k, v in sorted(self._cache.items())
        }
        payload = {"fingerprint": self._fingerprint, "entries": entries}
        self._path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(self._path.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh)
            os.replace(tmp, self._path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        self._dirty = False

    # ── core ──────────────────────────────────────────────────────────────
    def _key(self, bts_code: str, distance_nm: float) -> Optional[_Key]:
        openap_code = self._lookup(bts_code)
        if openap_code is None:
            return None
        return (openap_code, float(_round_key(distance_nm)))

    def __call__(self, bts_code: str, distance_nm: float) -> Optional[Dict[str, float]]:
        key = self._key(bts_code, distance_nm)
        if key is None:
            return None
        hit = self._cache.get(key)
        if hit is None:
            hit = self._normalise(self._evaluate(*key))
            self._cache[key] = hit
            self._evaluated += 1
            self._dirty = True
        return hit

    def prefetch(
        self,
        pairs: Iterable[Tuple[str, float]],
        workers: Optional[int] = None,
    ) -> None:
        """Evaluate every distinct uncached key for ``(bts_code, distance)`` pairs."""
        n_workers = self.workers if workers is None else workers
        todo: List[_Key] = []
        seen = set()
        for bts_code, d in pairs:
            key = self._key(bts_code, d)
            if key is None or key in self._cache or key in seen:
                continue
            seen.add(key)
            todo.append(key)
        todo.sort()  # grouped by aircraft: each worker builds few models
        if not todo:
            return
        if n_workers > 1 and not self._custom_eval:
            from concurrent.futures import ProcessPoolExecutor
            import multiprocessing as mp

            chunk = max(1, len(todo) // (n_workers * 8))
            import functools

            with ProcessPoolExecutor(
                max_workers=n_workers, mp_context=mp.get_context("spawn")
            ) as pool:
                results = pool.map(functools.partial(_worker_task, cfg=self._cfg), todo,
                                   chunksize=chunk)
                for key, res, err in results:
                    self._accept(key, res, err)
        else:
            for key in todo:
                try:
                    res, err = self._evaluate(*key), None
                except Exception as exc:
                    res, err = None, f"{type(exc).__name__}: {exc}"
                self._accept(key, res, err)

    def _accept(self, key: _Key, res, err) -> None:
        if err is not None:
            self._prefetch_errors[key] = err
            return
        try:
            self._cache[key] = self._normalise(res)
        except ValueError as exc:  # evaluator ignored the species request: not cached
            self._prefetch_errors[key] = f"ValueError: {exc}"
            return
        self._evaluated += 1
        self._dirty = True

    def stats(self) -> Dict[str, int]:
        return {
            "cached_keys": len(self._cache),
            "evaluated": self._evaluated,
            "loaded_from_disk": self._from_disk,
            "prefetch_errors": len(self._prefetch_errors),
        }
