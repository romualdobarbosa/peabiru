with consecutive as (
    select
        * except (is_repeated),
        lag(passed_at) over (
            partition by route_id, direction_id, stop_sequence
            order by passed_at, trip_key
        ) as previous_passed_at
    from {{ ref("stop_passages") }}
    where not is_repeated
),

measured as (
    select
        *,
        date(passed_at, "{{ var('timezone') }}") as local_date,
        extract(hour from passed_at at time zone "{{ var('timezone') }}")
            as hour,
        timestamp_diff(passed_at, previous_passed_at, microsecond) / 1000000
            as headway_secs
    from consecutive
    -- The first passage at a stop has none before it.
    where previous_passed_at is not null
),

service_hours as (
    select
        route_id,
        direction_id,
        array_agg(hour) as hours
    from {{ source("silver", "src_scheduled_headways") }}
    group by route_id, direction_id
),

-- Trips often end before the last stops of the route, or start after the first
-- ones, so passages go missing there. The same cut as the speed.
stops as (
    select
        stops.route_id,
        stops.direction_id,
        stops.stop_sequence,
        least(
            stops.distance_along_m,
            directions.length_m - stops.distance_along_m
        ) < least(
            {{ var("terminal_cut_m") }},
            {{ var("terminal_cut_share") }} * directions.length_m
        ) as is_near_terminal
    from {{ source("silver", "src_stops") }} as stops
    inner join {{ source("silver", "src_route_directions") }} as directions
        on stops.route_id = directions.route_id
        and stops.direction_id = directions.direction_id
)

select
    measured.trip_key,
    measured.vehicle_id,
    measured.route_id,
    measured.direction_id,
    measured.stop_sequence,
    measured.stop_id,
    measured.previous_passed_at,
    measured.passed_at,
    measured.local_date,
    measured.hour,
    measured.headway_secs,
    scheduled.headway_secs as scheduled_headway_secs,
    -- Every hour from one passage to the other, the ones of both included.
    exists(
        select 1
        from unnest(generate_timestamp_array(
            timestamp_trunc(
                measured.previous_passed_at, hour, "{{ var('timezone') }}"
            ),
            measured.passed_at,
            interval 1 hour
        )) as hour_start
        where extract(hour from hour_start at time zone "{{ var('timezone') }}")
            not in unnest(ifnull(service_hours.hours, []))
    ) as is_out_of_service,
    stops.is_near_terminal
from measured
inner join stops
    on measured.route_id = stops.route_id
    and measured.direction_id = stops.direction_id
    and measured.stop_sequence = stops.stop_sequence
left join {{ source("silver", "src_scheduled_headways") }} as scheduled
    on measured.route_id = scheduled.route_id
    and measured.direction_id = scheduled.direction_id
    and measured.hour = scheduled.hour
left join service_hours
    on measured.route_id = service_hours.route_id
    and measured.direction_id = service_hours.direction_id
