with readings as (
    select
        trip_key,
        captured_at,
        lon,
        lat,
        distance_along_m,
        -- The first reading of a trip has none before it, and the last none
        -- after it, so both always stay.
        ifnull(
            lon = lag(lon) over trip and lat = lag(lat) over trip, false
        ) as is_same_as_previous,
        ifnull(
            lon = lead(lon) over trip and lat = lead(lat) over trip, false
        ) as is_same_as_next
    from {{ source("silver", "src_readings") }}
    window trip as (partition by trip_key order by captured_at)
),

kept as (
    select *
    from readings
    -- In the middle of a stand: the readings around it are where it is.
    where not (is_same_as_previous and is_same_as_next)
)

select
    trips.trip_key,
    trips.vehicle_id,
    trips.route_id,
    trips.direction_id,
    trips.started_at,
    trips.ended_at,
    -- The same rows in the same order, so the four arrays line up.
    array_agg(kept.captured_at order by kept.captured_at) as instants,
    array_agg(kept.lon order by kept.captured_at) as lons,
    array_agg(kept.lat order by kept.captured_at) as lats,
    array_agg(
        kept.distance_along_m order by kept.captured_at
    ) as distances_m
from kept
inner join {{ source("silver", "src_trips") }} as trips using (trip_key)
group by
    trips.trip_key,
    trips.vehicle_id,
    trips.route_id,
    trips.direction_id,
    trips.started_at,
    trips.ended_at
