"""Every limit of the silver, with the names of docs/spec/SPEC-silver.md.

The spec says where each value comes from. They are calibrated on a sample of
2 hours (2026-12-18) and go to the quality report with the results. The ones
the spec does not list are details of the split and of the trips.
"""

from collections.abc import Mapping
import types

OFF_ROUTE_M = 50
"""A reading farther than this from its shape is off route."""

JUMP_MIN_DISTANCE_M = 2_000
"""A jump covers at least this distance..."""

JUMP_MIN_SPEED_KMH = 120
"""...at no less than this apparent speed."""

JUMP_RETURN_M = 500
"""A jump is undone if the next reading is this close to where it began."""

TRIP_MAX_GAP_S = 300
"""A longer time without readings starts another trip."""

TRIP_MAX_BACKWARD_M = 500
"""Moving back more than this along the route starts another trip."""

SPLIT_MIN_READINGS = 20
"""Readings needed in each direction to estimate a split point."""

SPLIT_MIN_FIT = 0.95
"""Share of readings that must fall on the right half of a split shape."""

SPLIT_FIT_DISTANCE_M = 20.0
"""A reading this close to a half of a split shape fits it.

Same value as in docs/evidencias/sentido-unico-2026-12-18.md.
"""

SPLIT_MOVED_M = 30.0
"""How far a bus moves before it counts again, in the second chance of a cut.

Only for routes below ``SPLIT_MIN_FIT``: a bus parked for hours with the wrong
direction repeats the same reading hundreds of times (ADR 0017).
"""

SPLIT_MIN_SHARE = 0.05
"""The split point is never before this share of the shape..."""

SPLIT_MAX_SHARE = 0.95
"""...nor after this one, so that there are always two halves."""

TRIP_END_TOLERANCE_M = 500.0
"""A complete trip gets at least this close to both ends of the shape.

SPTrans reports a bus every 45 s, 500 m at 40 km/h, so the last reading before
the end can be this far from it.
"""

TRIP_END_TOLERANCE_SHARE = 0.1
"""The same tolerance as a share of the shape, for shapes shorter than 5 km.

The smaller of the two applies: a complete trip always covers at least 80% of
the shape.
"""

OUTSIDE_CITY_M = 2_000
"""A reading farther than this from the city boundary is outside the city."""

DIRECTION_FIX_MIN_ADVANCE_M = 1_500
"""A stretch goes to the other direction only if it advances this much on it.

Checked by hand in docs/evidencias/sentido-errado-2026-12-20.md: above it,
19 of 19 stretches were a wrong direction; from 1,000 m, 6 of 8.
"""

DIRECTION_FIX_MIN_READINGS = 4
"""...with at least this many readings..."""

DIRECTION_FIX_MAX_SPEED_KMH = 60
"""...at an average speed no higher than this."""

DIRECTION_FIX_SWITCH_M = 500
"""Cost of going to the other direction, in meters of moving back.

Paid again to come back, even at the ends of a stretch.
"""

CORRIDOR_MAX_DISTANCE_M = 30
"""How far from a corridor a stretch of shape still runs along it."""

CORRIDOR_MAX_GAP_M = 50
"""Gap accepted inside a stretch that runs along a corridor."""

CORRIDOR_MIN_OVERLAP_M = 300
"""Shortest stretch that counts as running along a corridor."""

QUARANTINE_MAX_RATE: Mapping[str, float] = types.MappingProxyType(
    {
        "route_not_in_gtfs": 0.005,
        "outside_city": 0.001,
        "off_route": 0.001,
        "impossible_jump": 0.005,
    }
)
"""Highest accepted share of all readings, by quarantine reason.

The order is the one in which the reasons are checked: a reading gets only the
first that applies.
"""

STAGE_PARTS = 16
"""Files the staged readings are split into, by vehicle.

Not a rule of the domain: it bounds the memory of the steps that process one
part at a time, and must not change any result.
"""

STAGE_BATCH_ROWS = 500_000
"""Readings held in memory at a time while staging."""
