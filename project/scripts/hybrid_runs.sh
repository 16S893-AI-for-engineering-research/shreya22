#!/bin/bash
# NW-62: the national Q1 2019 full-pipeline hybrid runs behind data/hybrid/ (scratch output, not committed).
#   source .tools/env.sh && bash project/scripts/hybrid_runs.sh [WORKDIR]      # about 6 minutes on 10 cores, 4 runs at a time
# then: uv run --directory project -p 3.11 python scripts/hybrid_band_edges.py run NAME WORKDIR/band   (NAME = base e1500_1250 e1500_1750 scale0.833 scale1.167)
#       uv run --directory project -p 3.11 python scripts/hybrid_band_edges.py fit WORKDIR/band ../data/hybrid
#       uv run --directory project -p 3.11 python scripts/hybrid_results.py --runs WORKDIR --band WORKDIR/band
# WORKDIR may hold perf-observed.json / perf-responsive.json (OpenAP per-flight caches; cold about 20 min, warm about 1 min) and
# pop_cache.json (copy of data/bts-cache/population/airport_population_proxy_*.json; the shared cache is never written).
set -e
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT"
W="${1:-/tmp/nw62}"; mkdir -p "$W/band"
D=data/bts-cache; T="$D/t100_2019_01.csv $D/t100_2019_02.csv $D/t100_2019_03.csv"
R=data/conditions/hybrid_rules; H=data/hybrid/rules
[ -f "$W/pop_cache.json" ] || cp $D/population/airport_population_proxy_*.json "$W/pop_cache.json"
one() {  # NAME GAUGE RULE [extra cli pipeline args]
  local name=$1 g=$2 rule=$3; shift 3
  local out="$W/run-$name"; rm -rf "$out"; mkdir -p "$out"
  [ -f "$W/perf-$name.json" ] || { [ -f "$W/perf-$g.json" ] && cp "$W/perf-$g.json" "$W/perf-$name.json" || true; }
  uv run --directory project -p 3.11 python src/cli.py pipeline --demand ../$D/demand_national_2019Q1.csv --hubs national2019 \
    --t100 $(for f in $T; do echo ../$f; done) --out "$out" --p2p-rule adr0009 --species all --ground on --gauge $g \
    --perf-cache "$W/perf-$name.json" --structure hybrid --hybrid-rule ../$rule "$@"
  uv run --directory project -p 3.11 python src/cli.py exposure-proxy --run "$out" --out "$out/proxy" --cache "$W/pop_cache.json"
}
one observed_fuel_led observed $R/observed_fuel_led.json &                         # headline
one observed_both_axes observed $R/observed_both_axes.json &                       # headline
one responsive_fuel_led responsive $R/responsive_fuel_led.json &                   # sensitivity (ADR 0015)
one observed_fuel_led_hsout observed $R/observed_fuel_led.json --hybrid-outside hs &   # sensitivity: routing outside the decision set
wait
one always_nonstop_hsout observed $H/always_nonstop.json --hybrid-outside hs &     # reference: isolates the 'outside' choice
one bandedge_e1500_1250 observed $H/bandedge_e1500_1250_fuel_led.json --p2p-band-edges 250,500,750,1000,1250,2000,2500,3500 &
one bandedge_e1500_1750 observed $H/bandedge_e1500_1750_fuel_led.json --p2p-band-edges 250,500,750,1000,1750,2000,2500,3500 &
one bandedge_scale0.833 observed $H/bandedge_scale0.833_fuel_led.json --p2p-band-edges 208.333333,416.666667,625,833.333333,1250,1666.666667,2083.333333,2916.666667 &
one bandedge_scale1.167 observed $H/bandedge_scale1.167_fuel_led.json --p2p-band-edges 291.666667,583.333333,875,1166.666667,1750,2333.333333,2916.666667,4083.333333 &
wait
