"""The quality report of the silver, and the decision it carries (ADR 0013).

A single bad reading is expected and goes to the quarantine. What fails a run
is the share of readings with one reason above its limit in
``settings.QUARANTINE_MAX_RATE``. The share is always over all the readings of
the export.

The report has no time of execution and no path: the same inputs give the same
report.
"""

from collections.abc import Iterable, Mapping
import dataclasses
from typing import Any

import pandas as pd

from peabiru.silver import settings
from peabiru.silver import split
from peabiru.silver import trips as trips_module

ROUTE_NOT_IN_GTFS = "route_not_in_gtfs"
"""The GTFS of the day does not have the route."""

OUTSIDE_CITY = "outside_city"
"""More than ``OUTSIDE_CITY_M`` outside the city."""

OFF_ROUTE = "off_route"
"""More than ``OFF_ROUTE_M`` from the shape."""

IMPOSSIBLE_JUMP = "impossible_jump"
"""In the middle of a jump that returns in the next reading."""

REASONS = (ROUTE_NOT_IN_GTFS, OUTSIDE_CITY, OFF_ROUTE, IMPOSSIBLE_JUMP)
"""Every quarantine reason, in the order they are checked."""

_EXCLUSIONS = (
    split.NO_SHAPE,
    split.NO_READINGS,
    split.TOO_FEW_READINGS,
    split.POOR_FIT,
)
_JUMP_ACTIONS = (
    trips_module.QUARANTINE,
    trips_module.NEW_TRIP,
    trips_module.NO_TRIP,
)


@dataclasses.dataclass
class ReadingCounts:
    """What the report says about the readings, added up part by part.

    Attributes:
        valid: Readings that are not in the quarantine.
        quarantined: Readings in the quarantine, by reason.
        outside_city: Valid readings outside the city, so without district.
        in_corridor: Valid readings that run along a corridor.
        without_trip: Valid readings without trip.
        of_excluded_routes: Valid readings of the routes that the split left
            out, by the reason of the exclusion.
        corrected: Readings moved to the other direction (ADR 0018), valid
            or not.
        corrected_valid: The ones of them that are valid.
        corrected_vehicles: Vehicles with a corrected reading.
        corrected_stretches: Runs of readings corrected.
    """

    valid: int = 0
    quarantined: dict[str, int] = dataclasses.field(default_factory=dict)
    outside_city: int = 0
    in_corridor: int = 0
    without_trip: int = 0
    of_excluded_routes: dict[str, int] = dataclasses.field(default_factory=dict)
    corrected: int = 0
    corrected_valid: int = 0
    corrected_vehicles: int = 0
    corrected_stretches: int = 0

    @property
    def total(self) -> int:
        """All the readings, valid or not."""
        return self.valid + sum(self.quarantined.values())

    def add(
        self,
        valid: pd.DataFrame,
        quarantined: Mapping[str, int],
        excluded_routes: Mapping[str, str],
    ) -> None:
        """Adds the readings of one part.

        Args:
            valid: The valid ones, with ``route_id``, ``direction_id``,
                ``reported_direction_id``, ``trip_id``, ``corridor_id`` and
                ``distance_outside_city_m``.
            quarantined: How many went to the quarantine, by reason.
            excluded_routes: Why the split left out each route it did.
        """
        self.valid += len(valid)
        self.outside_city += int((valid["distance_outside_city_m"] > 0).sum())
        self.in_corridor += int(valid["corridor_id"].notna().sum())
        self.without_trip += int(valid["trip_id"].isna().sum())
        self.corrected_valid += int(
            (valid["direction_id"] != valid["reported_direction_id"]).sum()
        )
        for reason, count in quarantined.items():
            self.quarantined[reason] = self.quarantined.get(reason, 0) + count
        by_route = valid["route_id"].value_counts()
        for route_id, reason in excluded_routes.items():
            self.of_excluded_routes[reason] = self.of_excluded_routes.get(
                reason, 0
            ) + int(by_route.get(route_id, 0))

    def add_corrections(self, readings: pd.DataFrame, stretches: int) -> None:
        """Adds the corrections of the direction of one part.

        Args:
            readings: What ``direction.correct_directions`` returned, before
                any of them goes to the quarantine.
            stretches: How many runs of readings it corrected.
        """
        reported = readings["reported_direction_id"]
        corrected = readings["direction_id"] != reported
        self.corrected += int(corrected.sum())
        vehicles = readings.loc[corrected, "vehicle_id"]
        self.corrected_vehicles += vehicles.nunique()
        self.corrected_stretches += stretches


@dataclasses.dataclass(frozen=True)
class Tables:
    """The tables small enough to be counted whole.

    Attributes:
        split_points: The ones from ``split.split_routes``.
        trips: The trips of all the parts.
        jumps: The jumps of all the parts.
    """

    split_points: pd.DataFrame
    trips: pd.DataFrame
    jumps: pd.DataFrame


def build_report(
    run_id: str,
    gtfs_date: str,
    readings: ReadingCounts,
    tables: Tables,
    prediction_matches: Mapping[str, int],
) -> dict[str, Any]:
    """Builds the quality report, ready to be written as JSON.

    Args:
        run_id: The collection run.
        gtfs_date: Day of the GTFS the run was compared to.
        readings: The counts of all the parts.
        tables: The tables that are counted whole.
        prediction_matches: From ``predictions.count_matches``.

    Returns:
        The report. ``passed`` says if every rate is within its limit.
    """
    trips, jumps = tables.trips, tables.jumps
    total = readings.total
    quarantine = {}
    for reason, max_rate in settings.QUARANTINE_MAX_RATE.items():
        count = readings.quarantined.get(reason, 0)
        rate = count / total if total else 0.0
        quarantine[reason] = {
            "count": count,
            "rate": rate,
            "max_rate": max_rate,
            "passed": rate <= max_rate,
        }
    excluded = _count(tables.split_points["excluded_reason"], _EXCLUSIONS)
    return {
        "collection_run_id": run_id,
        "gtfs_date": gtfs_date,
        "passed": all(entry["passed"] for entry in quarantine.values()),
        "readings": {
            "total": total,
            "valid": readings.valid,
            "quarantined": total - readings.valid,
            "outside_city": readings.outside_city,
            "in_corridor": readings.in_corridor,
            "without_trip": readings.without_trip,
        },
        "quarantine": quarantine,
        "direction_corrections": {
            "readings": readings.corrected,
            "valid": readings.corrected_valid,
            "quarantined": readings.corrected - readings.corrected_valid,
            "vehicles": readings.corrected_vehicles,
            "stretches": readings.corrected_stretches,
            "trips": int(trips["is_direction_corrected"].sum()),
        },
        "split": {
            "routes_cut": int(
                tables.split_points["excluded_reason"].isna().sum()
            ),
            "routes_excluded": sum(excluded.values()),
            "excluded": {
                reason: {
                    "routes": count,
                    "readings": readings.of_excluded_routes.get(reason, 0),
                }
                for reason, count in excluded.items()
            },
        },
        "trips": {
            "total": len(trips),
            "complete": int(trips["is_complete"].sum()),
            "by_start_reason": _count(
                trips["start_reason"], trips_module.START_REASONS
            ),
        },
        "jumps": {
            "total": len(jumps),
            "by_action": _count(jumps["action"], _JUMP_ACTIONS),
        },
        "predictions": {
            "total": sum(prediction_matches.values()),
            "by_stop_match": dict(prediction_matches),
        },
        "limits": _limits(),
    }


def failures(report: Mapping[str, Any]) -> list[str]:
    """Describes each rate above its limit.

    Args:
        report: From ``build_report``.

    Returns:
        One sentence per reason, none if the run passed.
    """
    return [
        f"{reason}: {entry['count']} readings, {entry['rate']:.3%} of all, "
        f"above the limit of {entry['max_rate']:.3%}"
        for reason, entry in report["quarantine"].items()
        if not entry["passed"]
    ]


def _count(values: pd.Series, names: Iterable[str]) -> dict[str, int]:
    """Counts each name, including the ones that do not appear."""
    counts = values.value_counts()
    return {name: int(counts.get(name, 0)) for name in names}


def _limits() -> dict[str, Any]:
    """Every limit of the settings, by name.

    All but the ``STAGE_`` ones, which divide the work and change no result.
    """
    limits = {
        name: value
        for name, value in vars(settings).items()
        if name.isupper() and not name.startswith("STAGE_")
    }
    return limits | {"QUARANTINE_MAX_RATE": dict(settings.QUARANTINE_MAX_RATE)}
