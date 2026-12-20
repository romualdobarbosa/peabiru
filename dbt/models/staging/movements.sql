with readings as (
    select
        trip_key,
        lag(captured_at) over trip as from_at,
        captured_at as to_at,
        lag(distance_along_m) over trip as from_distance_m,
        distance_along_m as to_distance_m,
        max(distance_along_m) over (
            trip rows between unbounded preceding and 1 preceding
        ) as furthest_before_m,
        lag(corridor_id) over trip as from_corridor_id,
        corridor_id as to_corridor_id
    from {{ source("silver", "src_readings") }}
    window trip as (partition by trip_key order by captured_at)
)

select
    trip_key,
    trips.vehicle_id,
    trips.route_id,
    trips.direction_id,
    readings.from_at,
    readings.to_at,
    readings.from_distance_m,
    readings.to_distance_m,
    readings.furthest_before_m,
    readings.from_corridor_id,
    readings.to_corridor_id,
    readings.to_distance_m - readings.from_distance_m as distance_m,
    timestamp_diff(readings.to_at, readings.from_at, millisecond) / 1000
        as duration_secs,
    date(readings.to_at, "{{ var('timezone') }}") as local_date,
    extract(hour from readings.to_at at time zone "{{ var('timezone') }}")
        as hour
from readings
inner join {{ source("silver", "src_trips") }} as trips using (trip_key)
-- The first reading of a trip has none before it.
where readings.from_at is not null
