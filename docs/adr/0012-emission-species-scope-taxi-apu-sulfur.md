# Emission scope: taxi and APU included; fuel sulfur 600 ppm with 2% to sulfate

Status: accepted

**Taxi, idle and APU are in scope.** OpenAP trajectories start at brake
release, so ground emissions are added separately: taxi and idle time-in-mode
at idle emission indices, plus APU. Leaving them out would understate
airport-level HC, CO and nvPM, which is where hub concentration matters most.
Time-in-mode and APU sources must be cited when implemented. ICAO default
times-in-mode were considered as the simplest option.

**Fuel sulfur.** 600 ppm fuel sulfur (1.2 g SO2 per kg fuel), with 2% of
sulfur emitted as S(VI), meaning sulfate. These values are accepted for now.
The citation for the 2% conversion has not been checked against a primary
source yet and must be before the published run. Both values are varied in
the sensitivity analysis.

Still open: the final species list must match the GEOS-Chem adjoint tracers,
which is deferred (adjoint work postponed). FOA3 nvPM constants still need
checking against ICAO Doc 9889 or the primary source. See
`docs/emissions-species.md`.
