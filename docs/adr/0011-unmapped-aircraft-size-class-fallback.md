# Aircraft with no OpenAP model get a size-class fallback model

Status: accepted

About 12% of national 2019 Q1 departures are aircraft codes with no OpenAP
model (`None` in `fleet.BTS_TO_OPENAP`). By default they use an explicit
fallback model chosen by size class (c550, glf6, e145, e170, e190, a320,
b734, b772). They are no longer counted as zero fuel and NOx.

Alternatives considered: exclude them (zero fuel, a lower bound; kept as
`--unmapped-treatment exclude`), renormalise the mapped types' shares on each
segment (biases regional segments toward the mapped types), and scale a
reference aircraft per seat.

Consequences: national fuel rises about 5% compared with exclude. The fallback
is biased upward for pistons, helicopters and 9-seat turboprops, because the
smallest OpenAP model is a 6.8 t light jet. It is roughly right for 717,
MD-80 and MD-90. The choice moves the hub/point-to-point fuel ratio
(six-airport region, ORD hub: 1.235 with exclude, 1.252 with fallback),
because hub-and-spoke puts more small and legacy types on spokes. Both
treatments are run in the sensitivity analysis.
