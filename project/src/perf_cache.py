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


def _default_evaluate(openap_code: str, distance_nm: float) -> Dict[str, float]:
    # Top-level (picklable) so it can run inside worker processes.
    from openap_perf import flight_fuel_nox

    r = flight_fuel_nox(openap_code, distance_nm)
    return {"fuel_kg": r["fuel_kg"], "nox_kg": r["nox_kg"]}


def _worker_task(key: _Key):
    """Process-pool task: returns (key, result-or-None, error-string-or-None)."""
    try:
        return key, _default_evaluate(*key), None
    except Exception as exc:  # reported, never cached
        return key, None, f"{type(exc).__name__}: {exc}"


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
    ) -> None:
        self._custom_eval = evaluate is not None
        self._evaluate: _Eval = evaluate or _default_evaluate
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
        self.workers = workers
        self._cache: Dict[_Key, Dict[str, float]] = {}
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
            loaded: Dict[_Key, Dict[str, float]] = {}
            for k, (fuel, nox) in data["entries"].items():
                code, dist = k.rsplit("|", 1)
                loaded[(code, float(dist))] = {"fuel_kg": float(fuel), "nox_kg": float(nox)}
        except (OSError, ValueError, KeyError, TypeError):
            return  # missing / corrupt / foreign file: ignore, recompute
        self._cache.update(loaded)
        self._from_disk = len(loaded)

    def save(self) -> None:
        """Write the cache atomically (no-op without a path)."""
        if self._path is None:
            return
        entries = {
            self._enc(k): [v["fuel_kg"], v["nox_kg"]]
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
            r = self._evaluate(*key)
            hit = {"fuel_kg": r["fuel_kg"], "nox_kg": r["nox_kg"]}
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
            with ProcessPoolExecutor(
                max_workers=n_workers, mp_context=mp.get_context("spawn")
            ) as pool:
                results = pool.map(_worker_task, todo, chunksize=chunk)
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
        self._cache[key] = {"fuel_kg": res["fuel_kg"], "nox_kg": res["nox_kg"]}
        self._evaluated += 1
        self._dirty = True

    def stats(self) -> Dict[str, int]:
        return {
            "cached_keys": len(self._cache),
            "evaluated": self._evaluated,
            "loaded_from_disk": self._from_disk,
            "prefetch_errors": len(self._prefetch_errors),
        }
