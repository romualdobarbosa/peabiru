with passages as (
    select
        movements.trip_key,
        movements.vehicle_id,
        movements.route_id,
        movements.direction_id,
        stops.stop_sequence,
        stops.stop_id,
        timestamp_add(
            movements.from_at,
            interval cast(round(
                1e6 * movements.duration_secs
                * (stops.distance_along_m - movements.from_distance_m)
                / (movements.to_distance_m - movements.from_distance_m)
            ) as int64) microsecond
        ) as passed_at
    from {{ ref("movements") }} as movements
    inner join {{ source("silver", "src_stops") }} as stops
        on movements.route_id = stops.route_id
        and movements.direction_id = stops.direction_id
        -- Only beyond the furthest point so far: a step back passes nothing,
        -- and neither does covering the same stretch again.
        and stops.distance_along_m > movements.furthest_before_m
        and stops.distance_along_m <= movements.to_distance_m
)

select
    *,
    -- The first passage of a vehicle at a stop has none before it.
    ifnull(
        timestamp_diff(
            passed_at, lag(passed_at) over same_vehicle_and_stop, microsecond
        ) < 1000000 * {{ var("repeated_passage_s") }},
        false
    ) as is_repeated
from passages
window same_vehicle_and_stop as (
    partition by vehicle_id, route_id, direction_id, stop_sequence
    order by passed_at, trip_key
)
