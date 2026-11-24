"""
NW-59 tests: market-level attribution of fuel, NOx and the interim exposure proxy (ADR 0014).

Scientific contract (written before the implementation)
-------------------------------------------------------
A *market* is a directed OD pair with non-zero demand.  Each market is routed through each
structure; a *leg* (directed airport pair) can be shared by many markets.

* AVERAGE attribution (the default): a market gets, from every leg on its route, the leg's
  value times (market passengers on the leg) / (all passengers on the leg).  Hand example
  (written out below): leg value 8000 shared by markets with 100 and 300 passengers gives them
  2000 and 6000.  Mistakes caught: weighting by anything but passengers, dropping or doubling a
  shared leg.
* CONSERVATION: summed over markets, every attributed quantity equals the same quantity summed
  over legs (= the network total of that structure in pipeline_totals.json).  Property-tested
  on random networks for every column.
* Attribution is linear: scaling every leg value scales every market value; scaling every
  passenger count (market and leg) changes nothing; the order of markets is irrelevant.
* Unpriced legs (no entry in segments.csv) contribute nothing and are counted per market, never
  silently zero.
* The proxy of a market is the same average attribution of the leg proxy
  NG x (s P(origin, R) + (1 - s) P(destination, R)) (NG = LTO + ground kg of the leg), so the
  sum over markets equals the NW-58 network proxy (differential test against exposure_proxy).
* REPLAY: routes are rebuilt from the run's manifest; if the rebuilt leg loads differ from
  segments.csv the table is refused (ReplayMismatch), never written.
* MARGINAL check: the whole pipeline is rerun without the market.  With fixed aircraft mixes
  (gauge 'observed') flights are linear in leg load, so marginal == average to rounding; with
  gauge 'responsive' they differ.  Expected marginal values are computed in the test from two
  separate run_pipeline calls, not from the code under test.

World (real coordinates; hub ORD; p2p_rule 'all'; fake per-flight fuel 2000 (type 675, 50 seats)
and 5000 (type 614, 150 seats), NOx LTO = 2 / 5 kg, CCD double; ground per flight 60 + 30 fuel,
NOx 0.6 + 0.3):
  T-100  ORD->ATL, ATL->ORD: 675 and 614, 20 departures each -> 100 seats/dep, LF 0.8, fuel/flight 3500
         BOS->ORD, ORD->BOS: 614 only -> 150 seats, LF 0.8, 120 pax/flight
  Demand BOS->ATL 1000 (hub: BOS-ORD-ATL; p2p nonstop with BOS's 751 nm 614 mix)
         ORD->ATL 2000, ATL->ORD 1500, BOS->ORD 500, ORD->BOS 500 (nonstop in both)
Hand numbers (observed gauge):
  HS legs BOS->ORD q 1500: 12.5 flights, 62,500 kg;  ORD->ATL q 3000: 37.5 flights, 131,250 kg;
          ATL->ORD q 1500: 18.75 flights, 65,625;     ORD->BOS q 500: 4.1667 flights, 20,833.3
  HS BOS->ATL = 62,500 (1000/1500) + 131,250 (1000/3000) = 85,416.67 ; ORD->ATL 87,500
  P2P BOS->ATL = 1000/120 flights x 5000 = 41,666.67
"""
from __future__ import annotations

import csv
import gzip
import json
import math
import pathlib
import random
import sys

import pytest

_SRC = pathlib.Path(__file__).resolve().parent.parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import flight_emissions as fe  # noqa: E402
import gauge as gg  # noqa: E402
import market as mk  # noqa: E402
import p2p_rule as pr  # noqa: E402
import pipeline  # noqa: E402
import exposure_proxy as xp  # noqa: E402

NAMES = tuple(fe.SPECIES)
_HDR = ("DEPARTURES_PERFORMED,SEATS,PASSENGERS,DISTANCE,AIR_TIME,UNIQUE_CARRIER,"
        "ORIGIN,DEST,AIRCRAFT_TYPE,AIRCRAFT_CONFIG,YEAR,MONTH\n")
_ROWS = [
    "20.00,1000.00,800.00,527.00,90.00,UA,ORD,ATL,675,1,2019,1\n",
    "20.00,3000.00,2400.00,527.00,90.00,UA,ORD,ATL,614,1,2019,1\n",
    "20.00,1000.00,800.00,527.00,90.00,UA,ATL,ORD,675,1,2019,1\n",
    "20.00,3000.00,2400.00,527.00,90.00,UA,ATL,ORD,614,1,2019,1\n",
    "20.00,3000.00,2400.00,751.00,120.00,UA,BOS,ORD,614,1,2019,1\n",
    "20.00,3000.00,2400.00,751.00,120.00,UA,ORD,BOS,614,1,2019,1\n",
]
_FUEL = {"675": 2000.0, "614": 5000.0}
DEMAND = [("BOS", "ATL", 1000.0), ("ORD", "ATL", 2000.0), ("ATL", "ORD", 1500.0),
          ("BOS", "ORD", 500.0), ("ORD", "BOS", 500.0)]


def _perf(code, nm):
    f = _FUEL[code]
    sp = {n: {"LTO": (i + 1) * f / 1000.0, "CCD": 2.0 * (i + 1) * f / 1000.0} for i, n in enumerate(NAMES)}
    return {"fuel_kg": f, "nox_kg": sp["NOx"]["LTO"] + sp["NOx"]["CCD"],
            "fuel_phase_kg": {"LTO": 0.1 * f, "CCD": 0.9 * f}, "species_kg": sp}


class _Ground:
    species = NAMES

    def config(self):
        return {"params": {"fake": True}, "species": list(NAMES)}

    def taxi_minutes(self, airport, kind):
        return (10.0, "bts_otp")

    def __call__(self, code, airport, kind):
        f, taxi, apu = (60.0, 40.0, 20.0) if kind == "dep" else (30.0, 10.0, 20.0)
        k = f / 100.0
        return {"fuel_kg": f, "species_kg": {n: k * (i + 1) for i, n in enumerate(NAMES)},
                "taxi": {"fuel_kg": taxi, "species_kg": {n: 0.5 * k * (i + 1) for i, n in enumerate(NAMES)}},
                "apu": {"fuel_kg": apu, "species_kg": {n: 0.5 * k * (i + 1) for i, n in enumerate(NAMES)}}}


def _params(beta=0.5, gamma=0.0, lf=(0.5, 0.9)):
    nb = len(pr.DEFAULT_BAND_EDGES_NM) + 1
    return gg.GaugeParams(band_edges_nm=pr.DEFAULT_BAND_EDGES_NM, seats_elasticity=(beta,) * nb,
                          lf_elasticity=(gamma,) * nb, lf_range=(lf,) * nb)


def _write_world(tmp_path, demand=DEMAND):
    d = tmp_path / "demand.csv"
    d.write_text("origin,destination,passengers\n" + "".join(f"{o},{x},{p}\n" for o, x, p in demand))
    t = tmp_path / "t100.csv"
    if not t.exists():
        t.write_text(_HDR + "".join(_ROWS))
    return d, t


def _perf_legacy(code, nm):
    return {"fuel_kg": _FUEL[code], "nox_kg": 15.0 * _FUEL[code] / 5000.0}


def _run(tmp_path, name="run", demand=DEMAND, ground=True, species=NAMES, **kw):
    d, t = _write_world(tmp_path, demand)
    out = tmp_path / name
    out.mkdir(exist_ok=True)
    kw.setdefault("p2p_rule", "all")
    perf = _perf if species else _perf_legacy
    rc = pipeline.run_pipeline(str(d), ["ORD"], [str(t)], str(out), perf, species=species,
                               ground=_Ground() if ground else None, **kw)
    assert rc == 0
    return d, t, out


POPS = {25.0: {"BOS": 50.0, "ORD": 1000.0, "ATL": 100.0}}


def _rows(table):
    return {(r["origin"], r["dest"]): r for r in table.rows()}


# ═══════════════════════════════════════════════════════════════════════════
# pure attribution
# ═══════════════════════════════════════════════════════════════════════════
def test_average_attribution_hand_example_shared_leg():
    """Leg ORD->ATL (value 8000) carries 100 + 300 passengers -> 2000 and 6000; own legs go whole."""
    routes = [(("BOS", "ATL"), ("BOS", "ORD", "ATL"), 100.0),
              (("JFK", "ATL"), ("JFK", "ORD", "ATL"), 300.0)]
    legs = {("BOS", "ORD"): [1000.0], ("JFK", "ORD"): [2400.0], ("ORD", "ATL"): [8000.0]}
    a = mk.attribute_average(routes, legs, ["fuel"])
    got = {k: float(v[0]) for k, v in zip(a.keys, a.values)}
    assert got[("BOS", "ATL")] == pytest.approx(1000.0 + 2000.0, rel=1e-12)
    assert got[("JFK", "ATL")] == pytest.approx(2400.0 + 6000.0, rel=1e-12)
    assert sum(got.values()) == pytest.approx(1000.0 + 2400.0 + 8000.0, rel=1e-12)
    assert list(a.unpriced_legs) == [0, 0]


def _random_network(seed):
    rnd = random.Random(seed)
    ap = [f"A{i}" for i in range(8)]
    hubs = ap[:2]
    routes, markets = [], set()
    while len(markets) < 25:
        o, d = rnd.sample(ap, 2)
        if (o, d) in markets:
            continue
        markets.add((o, d))
        path = (o, d) if rnd.random() < 0.4 or o in hubs or d in hubs else (o, rnd.choice(hubs), d)
        routes.append(((o, d), path, rnd.uniform(1.0, 500.0)))
    legs = {}
    for _, path, _ in routes:
        for a, b in zip(path, path[1:]):
            legs.setdefault((a, b), [rnd.uniform(0.0, 1e6) for _ in range(3)])
    return routes, legs


@pytest.mark.parametrize("seed", range(20))
def test_conservation_every_column_on_random_networks(seed):
    routes, legs = _random_network(seed)
    a = mk.attribute_average(routes, legs, ["a", "b", "c"])
    for c in range(3):
        assert math.fsum(float(v) for v in a.values[:, c]) == pytest.approx(
            math.fsum(v[c] for v in legs.values()), rel=1e-12)


def test_scale_invariance_and_linearity():
    routes, legs = _random_network(3)
    base = mk.attribute_average(routes, legs, ["a", "b", "c"]).values
    scaled_vals = {k: [7.0 * x for x in v] for k, v in legs.items()}
    assert mk.attribute_average(routes, scaled_vals, ["a", "b", "c"]).values == pytest.approx(7.0 * base, rel=1e-12)
    # passengers x 1000 (market and, implicitly, leg totals): unchanged shares
    big = [(k, p, 1000.0 * q) for k, p, q in routes]
    assert mk.attribute_average(big, legs, ["a", "b", "c"]).values == pytest.approx(base, rel=1e-12)


def test_market_order_is_irrelevant():
    routes, legs = _random_network(5)
    a = mk.attribute_average(routes, legs, ["a", "b", "c"])
    shuffled = list(routes)
    random.Random(1).shuffle(shuffled)
    b = mk.attribute_average(shuffled, legs, ["a", "b", "c"])
    da = {k: tuple(v) for k, v in zip(a.keys, a.values)}
    db = {k: tuple(v) for k, v in zip(b.keys, b.values)}
    assert set(da) == set(db)
    for k in da:
        assert db[k] == pytest.approx(da[k], rel=1e-12)


def test_unpriced_leg_contributes_nothing_and_is_counted():
    routes = [(("A", "C"), ("A", "H", "C"), 10.0), (("A", "H"), ("A", "H"), 30.0)]
    legs = {("A", "H"): [400.0]}                       # H->C is unpriced
    a = mk.attribute_average(routes, legs, ["fuel"])
    got = {k: (float(v[0]), int(u)) for k, v, u in zip(a.keys, a.values, a.unpriced_legs)}
    assert got[("A", "C")] == (pytest.approx(100.0), 1)          # 400 x 10/40 on A-H, nothing on H-C
    assert got[("A", "H")] == (pytest.approx(300.0), 0)
    assert sum(v for v, _ in got.values()) == pytest.approx(400.0)


def test_leg_value_length_mismatch_is_rejected():
    with pytest.raises(ValueError):
        mk.attribute_average([(("A", "B"), ("A", "B"), 1.0)], {("A", "B"): [1.0, 2.0]}, ["x"])


def test_nonpositive_or_nonfinite_passengers_rejected():
    for bad in (0.0, -1.0, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            mk.attribute_average([(("A", "B"), ("A", "B"), bad)], {("A", "B"): [1.0]}, ["x"])


# ═══════════════════════════════════════════════════════════════════════════
# characterisation
# ═══════════════════════════════════════════════════════════════════════════
def test_detour_ratio_hand_values():
    table = {frozenset(("A", "B")): 300.0, frozenset(("B", "C")): 400.0, frozenset(("A", "C")): 500.0}
    dist = lambda x, y: table[frozenset((x, y))]
    assert mk.path_length_nm(("A", "B", "C"), dist) == pytest.approx(700.0)
    assert mk.detour_ratio(("A", "B", "C"), dist) == pytest.approx(1.4)
    assert mk.detour_ratio(("A", "C"), dist) == 1.0
    with pytest.raises(ValueError):
        mk.detour_ratio(("A", "A"), lambda x, y: 0.0)


def test_classify_airports_hub_large_small_and_threshold_is_inclusive():
    """total 1000; threshold 0.2 -> an airport with exactly 200 originating passengers is large."""
    origin_pax = {"H": 10.0, "L": 200.0, "S": 199.0, "M": 591.0}
    cl = mk.classify_airports(origin_pax, hubs={"H", "M"}, large_share=0.2)
    assert cl == {"H": "hub", "M": "hub", "L": "large", "S": "small"}
    with pytest.raises(ValueError):
        mk.classify_airports(origin_pax, hubs=set(), large_share=1.5)


@pytest.mark.parametrize("a,b,want", [("hub", "hub", "hub-hub"), ("small", "hub", "hub-small"),
                                      ("large", "hub", "hub-large"), ("small", "large", "large-small"),
                                      ("small", "small", "small-small"), ("large", "large", "large-large")])
def test_endpoint_class_is_symmetric(a, b, want):
    assert mk.endpoint_class(a, b) == want == mk.endpoint_class(b, a)


@pytest.mark.parametrize("hs,p2p,want", [
    (("A", "B"), ("A", "B"), "identical_nonstop"),
    (("A", "H", "B"), ("A", "H", "B"), "identical_connecting"),
    (("A", "H1", "B"), ("A", "H2", "B"), "different_connecting"),
    (("A", "H", "B"), ("A", "B"), "p2p_nonstop_hs_connecting"),
    (("A", "B"), ("A", "H", "B"), "hs_nonstop_p2p_connecting")])
def test_routing_case(hs, p2p, want):
    assert mk.routing_case(hs, p2p) == want


# ═══════════════════════════════════════════════════════════════════════════
# the market table from a real pipeline run
# ═══════════════════════════════════════════════════════════════════════════
def test_table_hand_numbers_observed(tmp_path):
    d, t, out = _run(tmp_path)
    tab = mk.build_market_table(out, d, [t], pops=POPS)
    r = _rows(tab)
    assert float(r[("BOS", "ATL")]["hs_fuel_kg"]) == pytest.approx(62500 * 1000 / 1500 + 131250 / 3, rel=1e-9)
    assert float(r[("BOS", "ATL")]["hs_fuel_kg"]) == pytest.approx(85416.6667, rel=1e-7)
    assert float(r[("BOS", "ATL")]["p2p_fuel_kg"]) == pytest.approx(1000 / 120 * 5000, rel=1e-9)
    assert float(r[("ORD", "ATL")]["hs_fuel_kg"]) == pytest.approx(87500.0, rel=1e-9)
    assert float(r[("ORD", "ATL")]["p2p_fuel_kg"]) == pytest.approx(87500.0, rel=1e-9)
    assert float(r[("BOS", "ATL")]["hs_flights"]) == pytest.approx(12.5 * 1000 / 1500 + 37.5 / 3, rel=1e-9)
    assert float(r[("BOS", "ATL")]["hs_fuel_gnd_kg"]) == pytest.approx(
        (12.5 * 1000 / 1500 + 37.5 / 3) * 90.0, rel=1e-9)         # 60 + 30 per flight
    assert float(r[("BOS", "ATL")]["hs_nox_kg"]) == pytest.approx(
        # NOx per flight: 614 = 5 + 10 = 15 kg; the 50/50 ORD-ATL mix = (6 + 15) / 2 = 10.5 kg
        (12.5 * 1000 / 1500) * 15.0 + (37.5 / 3) * 10.5, rel=1e-9)
    # characterisation
    b = r[("BOS", "ATL")]
    assert b["hs_route"] == "BOS>ORD>ATL" and b["p2p_route"] == "BOS>ATL"
    assert b["routing_case"] == "p2p_nonstop_hs_connecting" and b["routing_identical"] == "0"
    assert float(b["passengers_per_day"]) == pytest.approx(1000.0 / 90.0, rel=1e-10)
    assert float(b["hs_detour"]) > 1.0 and float(b["p2p_detour"]) == 1.0
    o = r[("ORD", "ATL")]
    assert o["routing_identical"] == "1" and o["routing_case"] == "identical_nonstop"
    assert o["endpoint_class"].startswith("hub")
    # BOS originates 1500 of 5500 passengers (27 %, >= the large-airport share) and is not the hub
    assert b["origin_class"] == "large" and b["dest_class"] == "large" and b["endpoint_class"] == "large-large"


def test_conservation_against_pipeline_totals_json(tmp_path):
    """Network totals per structure from pipeline_totals.json equal the sum over markets."""
    d, t, out = _run(tmp_path)
    tab = mk.build_market_table(out, d, [t], pops=POPS)
    tot = json.loads((out / "pipeline_totals.json").read_text())
    rows = tab.rows()
    for x, s in (("hs", "hub_spoke"), ("p2p", "p2p")):
        assert math.fsum(float(r[f"{x}_flights"]) for r in rows) == pytest.approx(tot[s]["flights"], rel=1e-9)
        assert math.fsum(float(r[f"{x}_fuel_kg"]) for r in rows) == pytest.approx(tot[s]["fuel_kg"], rel=1e-9)
        assert math.fsum(float(r[f"{x}_nox_kg"]) for r in rows) == pytest.approx(tot[s]["nox_kg"], rel=1e-9)
        assert math.fsum(float(r[f"{x}_fuel_gnd_kg"]) for r in rows) == pytest.approx(
            tot[s]["ground"]["fuel_kg"], rel=1e-9)
        assert math.fsum(float(r[f"{x}_nox_gnd_kg"]) for r in rows) == pytest.approx(
            tot[s]["ground"]["species_kg"]["NOx"], rel=1e-9)
        assert math.fsum(float(r[f"{x}_nox_lto_kg"]) for r in rows) == pytest.approx(
            tot[s]["species_kg"]["NOx"]["LTO"], rel=1e-9)
    assert all(c["passed"] for c in tab.summary()["conservation"])
    assert tab.summary()["conservation"], "the checks themselves must be recorded"


def test_proxy_hand_numbers_and_every_species_radius_column(tmp_path):
    """HS BOS->ATL: 8.3333 flights on BOS->ORD (NG 5 + 0.9 NOx per 614 flight) at 0.5x50 + 0.5x1000,
    12.5 flights on ORD->ATL (NG 3.5 + 0.9) at 0.5x1000 + 0.5x100; P2P: 8.3333 x 5.9 x (25 + 50)."""
    d, t, out = _run(tmp_path)
    tab = mk.build_market_table(out, d, [t], pops=POPS)
    b = _rows(tab)[("BOS", "ATL")]
    assert float(b["hs_proxy_NOx_R25"]) == pytest.approx(
        (1000 / 120) * 5.9 * 525.0 + 12.5 * 4.4 * 550.0, rel=1e-9)
    assert float(b["hs_proxy_NOx_R25"]) == pytest.approx(56062.5, rel=1e-9)
    assert float(b["p2p_proxy_NOx_R25"]) == pytest.approx((1000 / 120) * 5.9 * 75.0, rel=1e-9)
    cols = tab.columns
    for st in ("hs", "p2p"):
        for sp in NAMES:
            assert f"{st}_proxy_{sp}_R25" in cols


def test_proxy_sum_over_markets_equals_nw58_network_proxy(tmp_path):
    """Differential: independent implementation in exposure_proxy (NW-58) on the same segments.csv."""
    d, t, out = _run(tmp_path)
    tab = mk.build_market_table(out, d, [t], pops=POPS, origin_share=0.3)
    ng = xp.read_near_ground(out / "segments.csv", origin_share=0.3)
    ref = xp.compute_proxy(ng, POPS)
    rows = tab.rows()
    for x, s in (("hs", "hub_spoke"), ("p2p", "p2p")):
        for sp in NAMES:
            got = math.fsum(float(r[f"{x}_proxy_{sp}_R25"]) for r in rows)
            assert got == pytest.approx(ref[s][sp][25.0]["proxy_kg_person"], rel=1e-9)


def test_proxy_needs_population_for_every_airport(tmp_path):
    d, t, out = _run(tmp_path)
    with pytest.raises(KeyError):
        mk.build_market_table(out, d, [t], pops={25.0: {"BOS": 1.0, "ORD": 1.0}})   # ATL missing


def test_legacy_run_without_species_gives_fuel_and_nox_only(tmp_path):
    d, t, out = _run(tmp_path, ground=False, species=None)
    tab = mk.build_market_table(out, d, [t], pops=None)
    assert "hs_fuel_kg" in tab.columns and "hs_nox_kg" in tab.columns
    assert not [c for c in tab.columns if "proxy" in c] and "hs_fuel_gnd_kg" not in tab.columns
    with pytest.raises(ValueError):
        mk.build_market_table(out, d, [t], pops=POPS)           # proxy asked, no species columns


def test_replay_refuses_when_demand_differs_from_the_run(tmp_path):
    d, t, out = _run(tmp_path)
    other = tmp_path / "other.csv"
    other.write_text("origin,destination,passengers\n" + "".join(
        f"{o},{x},{p + 1.0 if (o, x) == ('BOS', 'ATL') else p}\n" for o, x, p in DEMAND))
    with pytest.raises(mk.ReplayMismatch):
        mk.build_market_table(out, other, [t], pops=POPS)


def test_replay_refuses_a_tampered_segments_file(tmp_path):
    d, t, out = _run(tmp_path)
    seg = out / "segments.csv"
    lines = seg.read_text().splitlines(True)
    cells = lines[1].split(",")
    cells[3] = repr(float(cells[3]) * 1.01)               # passengers on the first leg
    lines[1] = ",".join(cells)
    seg.write_text("".join(lines))
    with pytest.raises(mk.ReplayMismatch):
        mk.build_market_table(out, d, [t], pops=POPS)


def test_table_files_are_deterministic_and_readable(tmp_path):
    d, t, out = _run(tmp_path)
    a, b = tmp_path / "a", tmp_path / "b"
    mk.build_market_table(out, d, [t], pops=POPS).write(a)
    mk.build_market_table(out, d, [t], pops=POPS).write(b)
    for name in ("market_table.csv.gz", "market_summary.json", "MODEL.txt"):
        assert (a / name).read_bytes() == (b / name).read_bytes()
    with gzip.open(a / "market_table.csv.gz", "rt", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == len(DEMAND)
    for r in rows:
        for k, v in r.items():
            if k.endswith(("_kg", "_flights")) or "_proxy_" in k:
                assert math.isfinite(float(v)), (k, v)
    txt = (a / "MODEL.txt").read_text().lower()
    for must in ("average cost per passenger", "proxy", "not exposure", "origin_share", "non-unique"):
        assert must in txt, must


def test_responsive_run_still_conserves(tmp_path):
    d, t, out = _run(tmp_path, gauge="responsive", gauge_params=_params())
    tab = mk.build_market_table(out, d, [t], pops=POPS)
    tot = json.loads((out / "pipeline_totals.json").read_text())
    for x, s in (("hs", "hub_spoke"), ("p2p", "p2p")):
        assert math.fsum(float(r[f"{x}_fuel_kg"]) for r in tab.rows()) == pytest.approx(tot[s]["fuel_kg"], rel=1e-9)
    assert all(c["passed"] for c in tab.summary()["conservation"])


def test_demand_pair_listed_twice_is_rejected(tmp_path):
    d, t, out = _run(tmp_path)
    dup = tmp_path / "dup.csv"
    dup.write_text(d.read_text() + "BOS,ATL,5.0\n")
    with pytest.raises(ValueError):
        mk.build_market_table(out, dup, [t], pops=POPS)


# ═══════════════════════════════════════════════════════════════════════════
# average vs marginal
# ═══════════════════════════════════════════════════════════════════════════
def _runner(tmp_path, **kw):
    """Whole-network rerun without a market, via run_pipeline directly (the code under test only
    supplies the demand file; the totals come from the rerun's own segments.csv)."""
    cfg = dict(kw)

    def run(market):
        sub = [x for x in DEMAND if (x[0], x[1]) != market]
        dd = tmp_path / f"d_{market[0]}_{market[1]}.csv"
        dd.write_text("origin,destination,passengers\n" + "".join(f"{o},{x},{p}\n" for o, x, p in sub))
        out = tmp_path / f"m_{market[0]}_{market[1]}"
        out.mkdir(exist_ok=True)
        t = tmp_path / "t100.csv"
        rc = pipeline.run_pipeline(str(dd), ["ORD"], [str(t)], str(out), _perf, species=NAMES,
                                   ground=_Ground(), p2p_rule="all", **cfg)
        assert rc == 0
        return out
    return run


def test_observed_gauge_marginal_equals_average(tmp_path):
    """Flights are linear in leg load with fixed mixes -> removing a market removes exactly its average
    share.  Mistakes caught: wrong weights, shared-leg double counting, rerun of the wrong demand."""
    d, t, out = _run(tmp_path)
    tab = mk.build_market_table(out, d, [t], pops=POPS)
    res = mk.marginal_check(tab, out, _runner(tmp_path), markets=[(o, x) for o, x, _ in DEMAND],
                            pops=POPS, metrics=("flights", "fuel_kg", "nox_kg", "proxy_NOx_R25"))
    assert len(res.rows) == len(DEMAND) * 2 * 4
    for r in res.rows:
        assert r["marginal"] == pytest.approx(r["average"], rel=1e-9, abs=1e-9), r


def test_responsive_gauge_marginal_differs_from_average_on_a_shared_leg(tmp_path):
    kw = dict(gauge="responsive", gauge_params=_params())
    d, t, out = _run(tmp_path, **kw)
    tab = mk.build_market_table(out, d, [t], pops=POPS)
    markets = [("BOS", "ATL"), ("ORD", "ATL")]
    res = mk.marginal_check(tab, out, _runner(tmp_path, **kw), markets=markets, pops=POPS,
                            metrics=("fuel_kg",))
    by = {(r["origin"], r["dest"], r["structure"]): r for r in res.rows}
    # independent expectation of the marginal from two separate pipeline runs
    base = json.loads((out / "pipeline_totals.json").read_text())
    for m in markets:
        o2 = _runner(tmp_path, **kw)(m)
        t2 = json.loads((o2 / "pipeline_totals.json").read_text())
        for s in ("hub_spoke", "p2p"):
            assert by[(m[0], m[1], s)]["marginal"] == pytest.approx(
                base[s]["fuel_kg"] - t2[s]["fuel_kg"], rel=1e-9)
    # the hub-routed market shares ORD->ATL with ORD->ATL: gauge is nonlinear -> the two methods disagree
    r = by[("BOS", "ATL", "hub_spoke")]
    assert abs(r["marginal"] - r["average"]) > 1e-3 * abs(r["average"])
    # P2P legs are exclusive to their market: marginal == average whatever the gauge
    r = by[("BOS", "ATL", "p2p")]
    assert r["marginal"] == pytest.approx(r["average"], rel=1e-9)
    s = res.summary()
    assert "hub_spoke" in s["by_structure"] and "sign_agreement" in s


def test_marginal_refuses_unknown_market(tmp_path):
    d, t, out = _run(tmp_path)
    tab = mk.build_market_table(out, d, [t], pops=POPS)
    with pytest.raises(KeyError):
        mk.marginal_check(tab, out, _runner(tmp_path), markets=[("XXX", "YYY")], pops=POPS)


def test_sample_markets_is_deterministic_stratified_and_skips_sole_market_airports(tmp_path):
    d, t, out = _run(tmp_path)
    tab = mk.build_market_table(out, d, [t], pops=POPS)
    s1 = mk.sample_markets(tab, quantiles=(0.5,), per_stratum_cap=10)
    s2 = mk.sample_markets(tab, quantiles=(0.5,), per_stratum_cap=10)
    assert s1 == s2 and s1
    assert all(isinstance(m, tuple) and len(m) == 2 for m in s1)
    # every airport of a sampled market has another market (removing it must not remove an airport)
    deg = {}
    for o, x, _ in DEMAND:
        for a in {o, x}:
            deg[a] = deg.get(a, 0) + 1
    for o, x in s1:
        assert deg[o] > 1 and deg[x] > 1
    solo = DEMAND + [("SFO", "ATL", 100.0)]
    d2, t2, out2 = _run(tmp_path, name="run2", demand=solo)
    tab2 = mk.build_market_table(out2, d2, [t2], pops={25.0: {**POPS[25.0], "SFO": 1.0}})
    assert ("SFO", "ATL") not in mk.sample_markets(tab2, quantiles=(0.0, 0.5, 1.0), per_stratum_cap=10)


# ═══════════════════════════════════════════════════════════════════════════
# CLI
# ═══════════════════════════════════════════════════════════════════════════
def test_cli_market_table_dispatch_and_outputs(tmp_path):
    import cli
    d, t, out = _run(tmp_path)
    o = tmp_path / "mt"
    rc = cli._dispatch(["market-table", "--run", str(out), "--demand", str(d), "--t100", str(t),
                        "--out", str(o), "--no-proxy"])
    assert rc == 0
    assert sorted(p.name for p in o.iterdir()) == ["MODEL.txt", "market_summary.json", "market_table.csv.gz"]
    with gzip.open(o / "market_table.csv.gz", "rt", newline="") as f:
        header = next(csv.reader(f))
    assert "hs_fuel_kg" in header and not any("proxy" in h for h in header)


def test_cli_market_table_bad_inputs_exit_2(tmp_path):
    import cli
    assert cli._dispatch(["market-table", "--run", str(tmp_path / "nope"), "--demand", "x", "--t100", "y",
                          "--out", str(tmp_path / "o"), "--no-proxy"]) == 2
    d, t, out = _run(tmp_path)
    assert cli._dispatch(["market-table", "--run", str(out), "--demand", str(d), "--t100", str(t),
                          "--out", str(tmp_path / "o2"), "--population", str(tmp_path / "missing.tif")]) == 2
    other = tmp_path / "other.csv"
    other.write_text("origin,destination,passengers\nBOS,ATL,1.0\n")
    assert cli._dispatch(["market-table", "--run", str(out), "--demand", str(other), "--t100", str(t),
                          "--out", str(tmp_path / "o3"), "--no-proxy"]) == 2
    assert not (tmp_path / "o3").exists() or not any((tmp_path / "o3").iterdir())


# ═══════════════════════════════════════════════════════════════════════════
# compact output (committed tables): species subset and digits
# ═══════════════════════════════════════════════════════════════════════════
def test_species_subset_drops_other_species_columns_but_keeps_values_and_conservation(tmp_path):
    d, t, out = _run(tmp_path)
    full = mk.build_market_table(out, d, [t], pops=POPS)
    slim = mk.build_market_table(out, d, [t], pops=POPS, species_columns=("NOx", "nvPM"))
    for c in slim.columns:
        assert c in full.columns
    assert not [c for c in slim.columns if any(s in c.lower() for s in ("_hc_", "_co_", "_so2_", "_so4_"))]
    assert "hs_proxy_nvPM_R25" in slim.columns and "hs_proxy_HC_R25" not in slim.columns
    assert "hs_nox_gnd_kg" in slim.columns and "hs_fuel_gnd_kg" in slim.columns
    for c in slim.columns:
        if c in full.num_columns():
            assert slim.num(c) == pytest.approx(full.num(c), rel=1e-15)
    assert all(c["passed"] for c in slim.summary()["conservation"])
    assert slim.summary()["species_columns"] == ["NOx", "nvPM"]


def test_species_subset_unknown_species_rejected(tmp_path):
    d, t, out = _run(tmp_path)
    with pytest.raises(ValueError):
        mk.build_market_table(out, d, [t], pops=POPS, species_columns=("NOx", "Ozone"))


def test_digits_changes_only_the_text_not_the_checks(tmp_path):
    d, t, out = _run(tmp_path)
    a = mk.build_market_table(out, d, [t], pops=POPS, digits=12)
    b = mk.build_market_table(out, d, [t], pops=POPS, digits=6)
    ra, rb = _rows(a)[("BOS", "ATL")], _rows(b)[("BOS", "ATL")]          # 85416.6666...: not a round number
    assert ra["hs_fuel_kg"] == "85416.6666667"
    assert rb["hs_fuel_kg"] == "85416.7"
    assert all(c["passed"] for c in b.summary()["conservation"])
    with pytest.raises(ValueError):
        mk.build_market_table(out, d, [t], pops=POPS, digits=0)


def test_cli_species_columns_and_digits(tmp_path):
    import cli
    d, t, out = _run(tmp_path)
    o = tmp_path / "mt2"
    assert cli._dispatch(["market-table", "--run", str(out), "--demand", str(d), "--t100", str(t), "--out", str(o),
                          "--no-proxy", "--species-columns", "NOx", "--digits", "6"]) == 0
    with gzip.open(o / "market_table.csv.gz", "rt", newline="") as f:
        header = next(csv.reader(f))
    assert "hs_nox_lto_kg" in header and "hs_hc_lto_kg" not in header


def test_winner_agreement_treats_rounding_level_differences_as_ties():
    """Average says exactly equal (identical routing); the rerun differs at the 1e-7 level (CSV digits).
    Mistake caught: counting float noise as a changed winner."""
    rows = []
    for st, avg, marg in (("hub_spoke", 100.0, 100.0), ("p2p", 100.0, 100.0 - 5e-5)):
        rows.append({"origin": "A", "dest": "B", "structure": st, "metric": "fuel_kg", "average": avg, "marginal": marg})
    s = mk.MarginalResult(rows, {}).summary()
    assert s["sign_agreement"]["fuel_kg"]["share_same_winner"] == 1.0
    rows[0]["average"] = 100.0 + 3e-5                           # tiny non-zero average difference, opposite sign
    s = mk.MarginalResult(rows, {}).summary()
    assert s["sign_agreement"]["fuel_kg"]["share_same_winner"] == 1.0
    rows[0]["average"] = 100.0
    rows[1]["marginal"] = 90.0                                  # a real difference: p2p now clearly lower
    s = mk.MarginalResult(rows, {}).summary()
    assert s["sign_agreement"]["fuel_kg"]["share_same_winner"] == 0.0
    assert s["sign_agreement"]["fuel_kg"]["flipped"] == [["A", "B"]]


def test_rerun_reuse_requires_a_matching_stamp(tmp_path):
    """--reuse must never pick up a rerun made for another base run / demand (stale work dir)."""
    d, t, out = _run(tmp_path)
    work = tmp_path / "work"
    r1 = mk.PipelineRerun(out, d, [t], work, perf_fn=_perf, ground=_Ground(), reuse=False)
    p = r1(("BOS", "ORD"))
    seg = pathlib.Path(p) / "segments.csv"
    assert seg.is_file() and (pathlib.Path(p) / "rerun_stamp.json").is_file()
    stamp = json.loads((pathlib.Path(p) / "rerun_stamp.json").read_text())
    assert stamp["market"] == ["BOS", "ORD"] and stamp["base_segments_sha256"]
    mtime = seg.stat().st_mtime_ns
    r2 = mk.PipelineRerun(out, d, [t], work, perf_fn=_perf, ground=_Ground(), reuse=True)
    assert r2(("BOS", "ORD")) == p and seg.stat().st_mtime_ns == mtime          # reused, not rewritten
    # a different base run (different demand) invalidates the stamp -> recomputed
    d2, t2, out2 = _run(tmp_path, name="run2", demand=DEMAND[:-1])
    r3 = mk.PipelineRerun(out2, d2, [t2], work, perf_fn=_perf, ground=_Ground(), reuse=True)
    p3 = r3(("BOS", "ORD"))
    assert json.loads((pathlib.Path(p3) / "rerun_stamp.json").read_text())["base_segments_sha256"] != \
        stamp["base_segments_sha256"]
