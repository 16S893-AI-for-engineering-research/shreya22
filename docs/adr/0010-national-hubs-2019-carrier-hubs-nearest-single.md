# National hub-and-spoke scenario: 2019 carrier hubs, nearest-hub assignment, one hub per itinerary

Status: accepted

**Hub set.** The national hub-and-spoke scenario uses the real 2019 hubs of US
carriers, not the top N airports by enplanements. Large airports that are not
hubs are not treated as hubs. The exact list and its source are recorded with
the implementation.

**Assignment.** Each non-hub airport is assigned to its nearest hub by
great-circle distance. Exact ties are broken by hub-list order. This is the
existing `nearest` mode, which had no record until now. Assignment by
dominant carrier was considered but not adopted.

**One hub per itinerary (for now).** Every hub-and-spoke itinerary connects
through at most one hub. If the origin and destination are assigned to
different hubs, the itinerary connects at one of them and does not chain
spoke&ndash;hub A&ndash;hub B&ndash;spoke. The code currently allows two hub
stops (spoke&ndash;hub A&ndash;hub B&ndash;spoke). Which of the two hubs is
used is settled when this is implemented. Reaching a spoke assigned to the
other hub may need a hub-to-spoke leg that the pure nearest-hub map would
not have. Revisit if a two-hub variant is wanted for sensitivity analysis.
