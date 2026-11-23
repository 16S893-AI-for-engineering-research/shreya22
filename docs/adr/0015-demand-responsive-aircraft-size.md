# Aircraft size responds to leg demand in both structures

Status: accepted (intent); method to be fixed at implementation

Currently every leg inherits the observed T-100 aircraft mix for that segment
(or the origin's mix in its distance band, `0009`) and its observed load
factor. Consolidating traffic at hubs then cannot produce larger or fuller
aircraft unless T-100 already shows them. Thin new nonstops likewise cannot
get smaller aircraft than the origin already flies. This biases the
comparison, and it is the main mechanism behind "conditions" (`0014`).

Decision: the aircraft on each leg responds to the passenger demand routed
onto it, in both structures. Legs with much more demand than observed shift
toward larger types. Legs with much less shift toward smaller types. Both are
limited to types the payload-range check allows (`0009`) and, where
possible, to types observed at that origin or in that distance band. Load
factor is kept within an observed plausible range, not inherited from a
segment whose traffic changed. The observed-mix model is kept as a
sensitivity case.

The exact rule (frequency vs gauge split, choice of size ladder, and
calibration against T-100 relationships between seats per departure and
segment demand) is chosen at implementation, made a parameter, and recorded
here or in a follow-up record.
