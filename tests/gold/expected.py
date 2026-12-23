"""The numbers the gold must give, worked out from the silver in DuckDB.

The gold is built with dbt, in BigQuery. This is a second account of the same
numbers, written from docs/spec/SPEC-gold.md and not from the dbt models, so
that a wrong reading of the spec shows up as a difference. It must never be
changed only to agree with them.

Use. ``read_run`` reads a silver, whole or only some routes. ``speeds`` and
``waits`` return the tables, with the names of the spec, as data frames::

    run = expected.read_run(silver_dir, reference_dir, routes=["6450-10"])
    expected.speeds(run).route_speed_hourly
    expected.waits(run).headways

Hours. The key is ``local_date`` and ``hour``, the date and the hour of the day
(0 to 23) in São Paulo, so the same hour of two days is two rows. pandas gives
the date as a timestamp at midnight, without time zone. A movement belongs to
the date and hour of its second reading, and a headway to the ones of its
second passage. The scheduled headways have no date and match by hour only.

Joining rows. Every hourly table has the sums and the counts. ``speed_kmh``,
``average_wait_secs`` and ``scheduled_wait_secs`` add them up before dividing.
"""

from collections.abc import Collection
import dataclasses
import pathlib

import duckdb
import pandas as pd
import pyarrow.parquet as pq

TIMEZONE = "America/Sao_Paulo"

# The rules of the spec, in "Configuração".
TERMINAL_CUT_M = 500
TERMINAL_CUT_SHARE = 0.10
MAX_SPEED_KMH = 120
STAND_STEP_M = 20
STAND_MIN_S = 1800
REPEATED_PASSAGE_S = 1200
BUNCHED_SHARE = 0.25
GAP_SHARE = 2.0

_ROUTE_DIRECTION = ["route_id", "direction_id"]


@dataclasses.dataclass(frozen=True)
class Run:
    """The part of a silver, and of the reference, that the gold needs.

    Attributes:
        readings: The readings with a trip: ``trip_id``, ``vehicle_id``,
            ``route_id``, ``direction_id``, ``captured_at``,
            ``distance_along_m`` and ``corridor_id``.
        stops: ``route_id``, ``direction_id``, ``stop_sequence``, ``stop_id``
            and ``distance_along_m``.
        route_directions: ``route_id``, ``direction_id`` and ``length_m``.
        split_points: The ``route_id`` of the routes cut in two halves.
        scheduled_headways: ``route_id``, ``direction_id``, ``start_secs`` and
            ``headway_secs``, as in the reference.
    """

    readings: pd.DataFrame
    stops: pd.DataFrame
    route_directions: pd.DataFrame
    split_points: pd.DataFrame
    scheduled_headways: pd.DataFrame


@dataclasses.dataclass(frozen=True)
class Speeds:
    """The speed tables.

    Both have ``distance_m``, ``duration_secs`` and ``movement_count`` of the
    movements that count, ``too_fast_count`` of the ones above the limit, and
    ``speed_kmh``, null if no movement counts.

    Attributes:
        route_speed_hourly: By ``route_id``, ``direction_id``,
            ``local_date`` and ``hour``.
        corridor_speed_hourly: By ``corridor_id``, ``local_date`` and
            ``hour``. A null ``corridor_id`` is the row of what is outside
            every corridor.
    """

    route_speed_hourly: pd.DataFrame
    corridor_speed_hourly: pd.DataFrame


@dataclasses.dataclass(frozen=True)
class Waits:
    """The passages, the headways and the wait.

    Attributes:
        stop_passages: One row for each trip and stop passed, with
            ``passed_at`` and ``is_repeated``.
        headways: One row for each headway, at its second passage, with
            ``local_date``, ``hour``, ``scheduled_headway_secs`` (null if
            that hour has none), ``is_out_of_service`` and
            ``is_near_terminal``.
        route_wait_hourly: By ``route_id``, ``direction_id``,
            ``local_date`` and ``hour``, without the headways out of
            service or near a terminal. An hour with no headway left has no
            row.
            ``scheduled_product_sum`` is the sum of each headway times the
            scheduled one.
    """

    stop_passages: pd.DataFrame
    headways: pd.DataFrame
    route_wait_hourly: pd.DataFrame


def read_run(
    silver_dir: pathlib.Path,
    reference_dir: pathlib.Path,
    *,
    routes: Collection[str] | None = None,
) -> Run:
    """Reads what the gold needs from a silver.

    Args:
        silver_dir: The folder of the collection run.
        reference_dir: Where the ``peabiru reference`` commands wrote.
        routes: Which routes to read; all of them if None.

    Returns:
        The tables, ready for ``speeds`` and ``waits``.

    Raises:
        ValueError: If a route is not in the silver.
    """

    def read(path: pathlib.Path, columns: list[str]) -> pd.DataFrame:
        only = None if routes is None else [("route_id", "in", list(routes))]
        return pq.read_table(path, columns=columns, filters=only).to_pandas()

    route_directions = read(
        silver_dir / "route_directions.parquet",
        [*_ROUTE_DIRECTION, "length_m"],
    )
    unknown = set(routes or ()) - set(route_directions["route_id"])
    if unknown:
        raise ValueError(
            f"{silver_dir} has no route {', '.join(sorted(unknown))}"
        )
    readings = read(
        silver_dir / "readings.parquet",
        [
            "trip_id",
            "vehicle_id",
            *_ROUTE_DIRECTION,
            "captured_at",
            "distance_along_m",
            "corridor_id",
        ],
    )
    return Run(
        readings=readings[readings["trip_id"].notna()],
        stops=read(
            silver_dir / "stops.parquet",
            [*_ROUTE_DIRECTION, "stop_sequence", "stop_id", "distance_along_m"],
        ),
        route_directions=route_directions,
        split_points=read(silver_dir / "split_points.parquet", ["route_id"]),
        scheduled_headways=read(
            reference_dir / "scheduled_headways.parquet",
            [*_ROUTE_DIRECTION, "start_secs", "headway_secs"],
        ),
    )


def speeds(run: Run) -> Speeds:
    """Works out the speed by route direction and by corridor.

    Args:
        run: The silver.

    Returns:
        The hourly tables, sorted by their keys.
    """
    with _connect(run) as connection:
        connection.execute(f"""
            CREATE TABLE counted AS
            SELECT
                m.*,
                abs(to_m - from_m) * 3.6 > {MAX_SPEED_KMH} * secs
                    AS is_too_fast
            FROM (
                SELECT
                    *,
                    -- A stand is a row of steps this short. It is found over
                    -- the whole trip, before the cut of the terminals.
                    is_still AND sum(secs) FILTER (is_still) OVER (
                        PARTITION BY trip_id, steps_before
                    ) >= {STAND_MIN_S} AS is_standing
                FROM (
                    SELECT
                        *,
                        abs(to_m - from_m) < {STAND_STEP_M} AS is_still,
                        count(*) FILTER (abs(to_m - from_m) >= {STAND_STEP_M})
                            OVER (PARTITION BY trip_id ORDER BY to_at)
                            AS steps_before
                    FROM movements
                )
            ) AS m
            JOIN route_directions AS d USING (route_id, direction_id)
            -- How far from each end the readings have to be.
            CROSS JOIN LATERAL (
                SELECT least(
                    {TERMINAL_CUT_M}, {TERMINAL_CUT_SHARE} * d.length_m
                ) AS cut_m
            )
            WHERE from_m >= cut_m AND to_m >= cut_m
                AND d.length_m - from_m >= cut_m
                AND d.length_m - to_m >= cut_m
                AND NOT is_standing
        """)

        def hourly(keys: str, where: str) -> pd.DataFrame:
            return connection.execute(f"""
                SELECT *, distance_m / nullif(duration_secs, 0) * 3.6
                    AS speed_kmh
                FROM (
                    SELECT
                        {keys},
                        local_date,
                        hour,
                        coalesce(sum(to_m - from_m)
                            FILTER (NOT is_too_fast), 0) AS distance_m,
                        coalesce(sum(secs)
                            FILTER (NOT is_too_fast), 0) AS duration_secs,
                        count(*) FILTER (NOT is_too_fast) AS movement_count,
                        count(*) FILTER (is_too_fast) AS too_fast_count
                    FROM counted
                    WHERE {where}
                    GROUP BY {keys}, local_date, hour
                )
                ORDER BY {keys}, local_date, hour
            """).df()

        return Speeds(
            route_speed_hourly=hourly("route_id, direction_id", "true"),
            # Both in the same corridor, or both in none.
            corridor_speed_hourly=hourly(
                "corridor_id", "corridor_id IS NOT DISTINCT FROM to_corridor_id"
            ),
        )


def waits(run: Run) -> Waits:
    """Works out the passages, the headways and the average wait.

    Args:
        run: The silver.

    Returns:
        The tables, sorted by route direction, stop and time, and the hourly
        one by its keys.
    """
    with _connect(run) as connection:
        _create_stop_passages(connection)
        _create_headways(connection)
        return Waits(
            stop_passages=connection.execute("""
                FROM stop_passages
                ORDER BY route_id, direction_id, stop_sequence, passed_at,
                    trip_id
            """).df(),
            headways=connection.execute("""
                FROM headways
                ORDER BY route_id, direction_id, stop_sequence, passed_at,
                    trip_id
            """).df(),
            route_wait_hourly=connection.execute(f"""
                SELECT
                    *,
                    headway_sq_sum / nullif(2 * headway_sum_secs, 0)
                        AS average_wait_secs,
                    scheduled_product_sum / nullif(2 * headway_sum_secs, 0)
                        AS scheduled_wait_secs,
                    bunched_count / headway_count AS bunched_share,
                    gap_count / headway_count AS gap_share
                FROM (
                    SELECT
                        route_id,
                        direction_id,
                        local_date,
                        hour,
                        count(*) AS headway_count,
                        sum(headway_secs) AS headway_sum_secs,
                        sum(headway_secs * headway_secs) AS headway_sq_sum,
                        sum(headway_secs * scheduled_headway_secs)
                            AS scheduled_product_sum,
                        count(*) FILTER (
                            headway_secs
                            < {BUNCHED_SHARE} * scheduled_headway_secs
                        ) AS bunched_count,
                        count(*) FILTER (
                            headway_secs > {GAP_SHARE} * scheduled_headway_secs
                        ) AS gap_count,
                        median(headway_secs) AS median_headway_secs
                    FROM headways
                    WHERE NOT is_out_of_service AND NOT is_near_terminal
                    GROUP BY route_id, direction_id, local_date, hour
                )
                ORDER BY route_id, direction_id, local_date, hour
            """).df(),
        )


def speed_kmh(rows: pd.DataFrame) -> float:
    """Returns the speed of some rows of a speed table, taken together."""
    return rows["distance_m"].sum() / rows["duration_secs"].sum() * 3.6


def average_wait_secs(rows: pd.DataFrame) -> float:
    """Returns the average wait of some rows of ``route_wait_hourly``."""
    return rows["headway_sq_sum"].sum() / rows["headway_sum_secs"].sum() / 2


def scheduled_wait_secs(rows: pd.DataFrame) -> float:
    """Returns the scheduled wait of some rows of ``route_wait_hourly``."""
    return (
        rows["scheduled_product_sum"].sum() / rows["headway_sum_secs"].sum() / 2
    )


def _connect(run: Run) -> duckdb.DuckDBPyConnection:
    """Opens a database with the tables of the run and ``movements``."""
    connection = duckdb.connect()
    connection.execute(f"SET timezone = '{TIMEZONE}'")
    for field in dataclasses.fields(run):
        connection.register(field.name, getattr(run, field.name))
    # Each reading with the one before it in the trip. `reached_m` is the
    # farthest the trip had gone by then.
    connection.execute("""
        CREATE TABLE movements AS
        SELECT
            *,
            to_at::DATE AS local_date,
            hour(to_at) AS hour,
            epoch(to_at - from_at) AS secs
        FROM (
            SELECT
                trip_id,
                vehicle_id,
                route_id,
                direction_id,
                lag(captured_at) OVER trip AS from_at,
                captured_at AS to_at,
                lag(distance_along_m) OVER trip AS from_m,
                distance_along_m AS to_m,
                lag(corridor_id) OVER trip AS corridor_id,
                corridor_id AS to_corridor_id,
                max(distance_along_m) OVER (
                    trip ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                ) AS reached_m
            FROM readings
            WINDOW trip AS (PARTITION BY trip_id ORDER BY captured_at)
        )
        WHERE from_at IS NOT NULL
    """)
    return connection


def _create_stop_passages(connection: duckdb.DuckDBPyConnection) -> None:
    """Finds when each trip first reaches each stop.

    A stop at or before the first reading of the trip has no passage: nothing
    tells when the bus got there.
    """
    connection.execute(f"""
        CREATE TABLE stop_passages AS
        SELECT
            *,
            coalesce(
                passed_at - lag(passed_at) OVER (
                    PARTITION BY route_id, direction_id, stop_sequence,
                        vehicle_id
                    ORDER BY passed_at, trip_id
                ) < to_seconds({REPEATED_PASSAGE_S}),
                false
            ) AS is_repeated
        FROM (
            SELECT
                m.trip_id,
                m.vehicle_id,
                m.route_id,
                m.direction_id,
                s.stop_sequence,
                s.stop_id,
                m.from_at + to_microseconds(round(
                    1e6 * m.secs * (s.distance_along_m - m.from_m)
                    / (m.to_m - m.from_m)
                )::BIGINT) AS passed_at
            FROM movements AS m
            JOIN stops AS s
                ON s.route_id = m.route_id
                AND s.direction_id = m.direction_id
                AND s.distance_along_m > m.reached_m
                AND s.distance_along_m <= m.to_m
        )
    """)


def _create_headways(connection: duckdb.DuckDBPyConnection) -> None:
    """Measures the time between passages and finds the scheduled one."""
    # The GTFS has only direction 0 of the routes that the silver split.
    connection.execute("""
        CREATE TABLE scheduled AS
        SELECT
            d.route_id,
            d.direction_id,
            h.start_secs // 3600 AS hour,
            h.headway_secs
        FROM route_directions AS d
        JOIN scheduled_headways AS h
            ON h.route_id = d.route_id
            AND (
                h.direction_id = d.direction_id
                OR d.route_id IN (SELECT route_id FROM split_points)
            )
    """)
    # The last reading of a trip is often short of the last stops, so their
    # passages go missing and leave false headways of hours.
    connection.execute(f"""
        CREATE TABLE near_terminal AS
        SELECT
            route_id,
            direction_id,
            stop_sequence,
            least(distance_along_m, length_m - distance_along_m)
                < least({TERMINAL_CUT_M}, {TERMINAL_CUT_SHARE} * length_m)
                AS is_near_terminal
        FROM stops JOIN route_directions USING (route_id, direction_id)
    """)
    connection.execute("""
        CREATE TABLE headways AS
        WITH measured AS (
            SELECT
                * EXCLUDE (is_repeated),
                lag(passed_at) OVER (
                    PARTITION BY route_id, direction_id, stop_sequence
                    ORDER BY passed_at, trip_id
                ) AS previous_passed_at
            FROM stop_passages
            WHERE NOT is_repeated
        ),
        -- Every clock hour the headway touches, with both ends. If one of
        -- them has no scheduled headway, the route was not running.
        touched AS (
            SELECT
                trip_id,
                stop_sequence,
                unnest(generate_series(
                    date_trunc('hour', previous_passed_at),
                    date_trunc('hour', passed_at),
                    INTERVAL 1 HOUR
                )) AS touched_at,
                route_id,
                direction_id
            FROM measured
            WHERE previous_passed_at IS NOT NULL
        ),
        out_of_service AS (
            SELECT DISTINCT trip_id, stop_sequence
            FROM touched AS t
            ANTI JOIN scheduled AS s
                ON s.route_id = t.route_id
                AND s.direction_id = t.direction_id
                AND s.hour = hour(t.touched_at)
        )
        SELECT
            m.*,
            m.passed_at::DATE AS local_date,
            hour(m.passed_at) AS hour,
            epoch(m.passed_at - m.previous_passed_at) AS headway_secs,
            s.headway_secs AS scheduled_headway_secs,
            o.trip_id IS NOT NULL AS is_out_of_service,
            n.is_near_terminal
        FROM measured AS m
        LEFT JOIN scheduled AS s
            ON s.route_id = m.route_id
            AND s.direction_id = m.direction_id
            AND s.hour = hour(m.passed_at)
        LEFT JOIN out_of_service AS o
            ON o.trip_id = m.trip_id AND o.stop_sequence = m.stop_sequence
        JOIN near_terminal AS n
            ON n.route_id = m.route_id
            AND n.direction_id = m.direction_id
            AND n.stop_sequence = m.stop_sequence
        WHERE m.previous_passed_at IS NOT NULL
    """)
