"""Every limit of the silver, with the names of docs/spec/SPEC-silver.md.

The spec says where each value comes from. They are calibrated on a sample of
2 hours (2026-12-18) and go to the quality report with the results.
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

OUTSIDE_CITY_M = 2_000
"""A reading farther than this from the city boundary is outside the city."""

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
