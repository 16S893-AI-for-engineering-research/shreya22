"""
NW-56: every routed leg with demand gets an aircraft mix.

Scientific contract
-------------------
For a leg (o, d) of length D nm that is NOT in the T-100 mix:
  1. 'origin_band': the origin's own T-100 departures on segments whose length is
     in D's stage-length band, pooled by type (p2p_rule.band_index);
  2. 'fallback': the same pooling over ALL origins (network-wide band mix);
  3. otherwise the leg stays unpriced and is listed.
Tiers 1 and 2 keep only types that can fly D at the leg's payload (payload_range)
and renormalise (ADR 0009); a tier that leaves no type hands over to the next.
A leg already in the mix is returned untouched (source 't100').

Toy world: 1-D coordinates, nm = |x_a - x_b|; types 'S' (50 seats, range ~1204 nm
at LF 0.8) and 'L' (150 seats, ~3144 nm) of test_p2p_rule's bilinear-fuel table
(payload convention: seats/dep x LF x 92.53 kg, reserves zero).

Mistakes each test should catch
-------------------------------
  A. a leg that already has a mix is overwritten or re-labelled,
  B. band ignored (all bands pooled) or origin ignored (all origins pooled in tier 1),
  C. a range-infeasible type kept / shares not renormalised / not summing to 1,
  D. no-mix legs silently priced at zero (must be listed) or silently invented
     when no band data exists,
  E. pooled seats/load factor not departure-/seat-weighted,
  F. non-idempotent or input mix mutated.
"""
from __future__ import annotations

import copy
import math
import pathlib
import random
import sys

import pytest

_SRC_DIR = pathlib.Path(__file__).resolve().parent.parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

import leg_mix as lm  # noqa: E402
import p2p_rule as pr  # noqa: E402
import payload_range as prng  # noqa: E402

R_GRID = [0.0, 100.0, 1000.0, 2000.0, 4000.0, 9000.0]
MF_GRID = [0.4, 0.7, 1.0]


def _range_model():
    def spec(mtow, oew, mfc, k):
        return {"mtow_kg": mtow, "oew_kg": oew, "mfc_kg": mfc, "mlw_kg": mtow, "cruise_mach": 0.7,
                "fuel_kg": [[k * R * mf for mf in MF_GRID] for R in R_GRID]}
    table = {"R_nm": R_GRID, "mass_fraction": MF_GRID,
             "models": {"short": spec(20000.0, 12000.0, 5000.0, 4.0),
                        "long": spec(80000.0, 40000.0, 25000.0, 10.0)}}
    return prng.RangeModel(table, prng.RangeParams(reserve_alternate_nm=0.0, reserve_hold_min=0.0,
                                                   contingency_frac=0.0))


_MODEL_OF = {"S": "short", "L": "long", "X": None}
# O: origin that flies several bands; Z: second origin; H: flies nothing; targets T1..T5.
_X = {"O": 0.0, "Z": 10000.0, "H": 20000.0,
      "A": 600.0, "B": 1300.0, "C": 450.0, "Y": 5000.0,
      "ZA": 10000.0 + 700.0, "ZB": 10000.0 + 1300.0,
      "T300": 300.0, "T600": 600.0, "T1300": 1300.0, "T5000": 5000.0, "T9999": 9999.0}


def _dist(a, b):
    if a == "H" and b.startswith("T"):
        return abs(_X[b] - 0.0)           # H sits 'at' 0 for its own legs
    return abs(_X[a] - _X[b])


def _stat(deps, spd, lf):
    return pr.TypeStat(deps=deps, seats=deps * spd, pax=deps * spd * lf)


def _entry(stats):
    deps = sum(s.deps for s in stats.values())
    seats = sum(s.seats for s in stats.values())
    pax = sum(s.pax for s in stats.values())
    return {"shares": {c: s.deps / deps for c, s in stats.items()}, "seats_per_departure": seats / deps,
            "load_factor": pax / seats, "_total_departures": deps}


# T-100: origin O flies O-C (450 nm, band 1): S only;  O-A (600, band 2): S 50 deps + L 20 deps;
#        O-B (1300, band 4): S only.   Origin Z flies Z-ZA (700, band 2): L 40 deps; Z-ZB (1300, band 4): L.
_STATS = {
    ("O", "C"): {"S": _stat(30, 50, 0.8)},
    ("O", "A"): {"S": _stat(50, 50, 0.8), "L": _stat(20, 150, 0.7)},
    ("O", "B"): {"S": _stat(10, 50, 0.8)},
    ("Z", "ZA"): {"L": _stat(40, 150, 0.9)},
    ("Z", "ZB"): {"L": _stat(10, 150, 0.9)},
}
_MIX = {seg: _entry(st) for seg, st in _STATS.items()}


def _fill(legs, mix=None, stats=None, params=None, **kw):
    """-> (filled mix, per-leg source dict, report)."""
    return lm.fill_leg_mixes(
        legs, _MIX if mix is None else mix, _STATS if stats is None else stats,
        distance_fn=_dist, range_model=_range_model(),
        params=params or pr.P2PParams(), model_for_code=_MODEL_OF.get, **kw)


def test_leg_already_in_mix_is_untouched_and_labelled_t100():
    filled, src, rep = _fill([("O", "A")])
    assert filled[("O", "A")] == _MIX[("O", "A")]
    assert src == {("O", "A"): "t100"}
    assert rep["legs_by_source"] == {"t100": 1, "origin_band": 0, "fallback": 0, "unpriced": 0}
    assert rep["unpriced_legs"] == []


def test_origin_band_uses_only_that_origins_departures_in_that_band():
    # O -> T300 (300 nm, band 1): O flies only S there (O-C), not the L it flies in band 2.
    filled, src, rep = _fill([("O", "T300")])
    e = filled[("O", "T300")]
    assert e["shares"] == {"S": pytest.approx(1.0)}
    assert e["seats_per_departure"] == pytest.approx(50.0)
    assert e["load_factor"] == pytest.approx(0.8)
    assert src[("O", "T300")] == "origin_band"
    assert rep["legs_by_source"]["origin_band"] == 1


def test_origin_band_pooling_is_departure_and_seat_weighted_hand_values():
    # O -> T600 (600 nm, band 2).  Pool O-A: S 50 deps (50 seats, LF .8), L 20 deps (150 seats, LF .7).
    # shares S 5/7, L 2/7; seats/dep = (50*50 + 20*150)/70 = 5500/70; LF = pax/seats
    # = (2500*.8 + 3000*.7)/5500 = 4100/5500.   Both types feasible at 600 nm.
    # (payload convention: the SEGMENT's LF is applied to every type, spd_S*LF*92.53 etc.)
    filled, src, _ = _fill([("O", "T600")])
    e = filled[("O", "T600")]
    assert e["shares"]["S"] == pytest.approx(5 / 7) and e["shares"]["L"] == pytest.approx(2 / 7)
    assert e["seats_per_departure"] == pytest.approx(5500 / 70)
    assert e["load_factor"] == pytest.approx(4100 / 5500)
    assert e["_total_departures"] == pytest.approx(70.0)
    assert src[("O", "T600")] == "origin_band"


def test_origin_with_no_departures_in_band_falls_back_to_network_band_pool():
    # H flies nothing.  H -> T600 (band 2): pool over all origins in band 2:
    #   O-A (S 50, L 20 as above) + Z-ZA (700 nm, L 40 deps, 150 seats, LF .9).
    # deps S 50, L 60; seats: S 2500, L 3000 + 6000 = 9000; pax: S 2000, L 2100 + 5400 = 7500.
    filled, src, _ = _fill([("H", "T600")])
    e = filled[("H", "T600")]
    assert src[("H", "T600")] == "fallback"
    assert e["shares"]["S"] == pytest.approx(50 / 110) and e["shares"]["L"] == pytest.approx(60 / 110)
    assert e["seats_per_departure"] == pytest.approx((2500 + 9000) / 110)
    assert e["load_factor"] == pytest.approx((2000 + 7500) / (2500 + 9000))


def test_infeasible_type_dropped_and_shares_renormalised_in_origin_band():
    # Band 4 (1000-1500).  O flies S only at 1300 nm -> S range ~1204 -> infeasible at 1300:
    # origin tier leaves nothing; the network pool has Z's L (and O's S): L kept alone.
    filled, src, _ = _fill([("O", "T1300")])
    e = filled[("O", "T1300")]
    assert src[("O", "T1300")] == "fallback"
    assert e["shares"] == {"L": pytest.approx(1.0)}
    assert e["seats_per_departure"] == pytest.approx(150.0)
    # LF is the pool's (S+L): seats 500+1500, pax 400+1350 -> 1750/2000
    assert e["load_factor"] == pytest.approx(1750 / 2000)


def test_no_data_in_band_leaves_leg_unpriced_and_listed():
    filled, src, rep = _fill([("O", "T5000"), ("O", "T600")])
    assert ("O", "T5000") not in filled and src[("O", "T5000")] == "unpriced"
    assert rep["unpriced_legs"] == [("O", "T5000")]
    assert ("O", "T600") in filled


def test_no_feasible_type_anywhere_leaves_leg_unpriced():
    # 1300 nm leg, pool only S: nothing feasible.
    stats = {("O", "B"): {"S": _stat(10, 50, 0.8)}}
    filled, _, rep = _fill([("O", "T1300")], mix={s: _entry(v) for s, v in stats.items()}, stats=stats)
    assert rep["unpriced_legs"] == [("O", "T1300")] and ("O", "T1300") not in filled


def test_unverifiable_type_is_never_assumed_feasible():
    stats = {("O", "C"): {"X": _stat(30, 50, 0.8)}}
    filled, _, rep = _fill([("O", "T300")], mix={s: _entry(v) for s, v in stats.items()}, stats=stats)
    assert rep["unpriced_legs"] == [("O", "T300")]


def test_input_mix_not_mutated_and_idempotent():
    mix0 = copy.deepcopy(_MIX)
    legs = [("O", "T300"), ("O", "T600"), ("H", "T600"), ("O", "T5000")]
    filled, _, rep = _fill(legs)
    assert _MIX == mix0
    again, src2, rep2 = _fill(legs, mix=filled)
    assert again == filled
    assert rep2["unpriced_legs"] == rep["unpriced_legs"]
    assert all(src2[s] == "t100" for s in filled if s in src2)      # already filled -> in the mix now


def test_filled_keys_are_exactly_input_mix_plus_requested_fillable_legs():
    legs = [("O", "T300"), ("H", "T600"), ("O", "T5000"), ("O", "A")]
    filled, _, rep = _fill(legs)
    assert set(filled) == set(_MIX) | {("O", "T300"), ("H", "T600")}


def test_property_filled_entries_are_valid_and_every_type_is_range_feasible():
    rng = random.Random(7)
    rm = _range_model()
    targets = [k for k in _X if k.startswith("T")]
    origins = ["O", "Z", "H"]
    for _ in range(60):
        legs = [(rng.choice(origins), rng.choice(targets)) for _ in range(rng.randint(1, 6))]
        filled, src, rep = _fill(legs)
        assert set(src) == set(legs)
        assert sum(rep["legs_by_source"].values()) == len(set(legs))
        for seg in legs:
            if seg in _MIX:
                continue
            if seg not in filled:
                assert seg in rep["unpriced_legs"]
                continue
            e = filled[seg]
            assert math.isclose(sum(e["shares"].values()), 1.0, rel_tol=1e-12)
            assert e["seats_per_departure"] > 0 and 0.0 < e["load_factor"] <= 1.0
            d = _dist(*seg)
            for code in e["shares"]:
                payload = e["seats_per_departure"] * e["load_factor"] * rm.params.passenger_kg
                # independent re-check at the entry's own seats/departure (>= the type's own for S,
                # <= for L), using the type's seat count from the toy world
                spd_t = {"S": 50.0, "L": 150.0}[code]
                assert rm.feasible(_MODEL_OF[code], spd_t * e["load_factor"] * rm.params.passenger_kg, d)


def test_lf_floor_raises_the_pooled_load_factor_used_as_payload_of_the_range_test():
    """NW-57.  Pool: S only (50 seats) at LF 0.05 at origin O.  At 1300 nm the toy S is feasible
    when nearly empty but not at LF 0.8 (range ~1204 nm); both facts are asserted from the range
    model itself, then the floor must change the verdict from origin_band to unpriced."""
    rm = _range_model()
    p_low = 50 * 0.05 * rm.params.passenger_kg
    p_floor = 50 * 0.8 * rm.params.passenger_kg
    d = 1300.0                                  # toy S range ~1204 at LF 0.8 (module docstring)
    assert not rm.feasible("short", p_floor, d)
    assert rm.feasible("short", p_low, d)
    stats = {("O", "B"): {"S": _stat(10, 50, 0.05)}}
    mix = {s: _entry(v) for s, v in stats.items()}
    f0, src0, _ = _fill([("O", "T1300")], mix=mix, stats=stats)
    f1, src1, rep1 = _fill([("O", "T1300")], mix=mix, stats=stats, lf_floor=0.8)
    assert src0[("O", "T1300")] == "origin_band" and f0[("O", "T1300")]["shares"] == {"S": 1.0}
    assert src1[("O", "T1300")] == "unpriced" and rep1["unpriced_legs"] == [("O", "T1300")]


# ── NW-46 v2: the network-band fallback can be switched off (sensitivity 'exclude') ──────────
def test_no_network_fallback_leaves_origin_without_band_data_unpriced():
    # H flies nothing: with the fallback it is priced from the network pool (see above); without, unpriced.
    filled, src, rep = _fill([("H", "T600")], network_fallback=False)
    assert ("H", "T600") not in filled and src[("H", "T600")] == "unpriced"
    assert rep["unpriced_legs"] == [("H", "T600")]


def test_no_network_fallback_leaves_origin_with_only_infeasible_types_unpriced():
    # O flies S only at 1300 nm: origin tier infeasible; the network tier (Z's L) is switched off.
    filled, src, _ = _fill([("O", "T1300")], network_fallback=False)
    assert src[("O", "T1300")] == "unpriced" and ("O", "T1300") not in filled


def test_no_network_fallback_leaves_origin_band_legs_identical():
    legs = [("O", "T300"), ("O", "T600"), ("H", "T600"), ("O", "T1300")]
    on, s_on, _ = _fill(legs)
    off, s_off, _ = _fill(legs, network_fallback=False)
    for seg in [("O", "T300"), ("O", "T600")]:
        assert s_on[seg] == s_off[seg] == "origin_band" and on[seg] == off[seg]
    assert {s for s in s_on if s_on[s] == "fallback"} == {("H", "T600"), ("O", "T1300")}
    assert set(off) == set(on) - {("H", "T600"), ("O", "T1300")}


def test_network_fallback_default_is_on():
    a, sa, _ = _fill([("H", "T600")])
    b, sb, _ = _fill([("H", "T600")], network_fallback=True)
    assert a == b and sa == sb and sa[("H", "T600")] == "fallback"
