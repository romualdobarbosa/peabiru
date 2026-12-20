-- Every passage is inside a movement of its trip, in time and in distance. On
-- the instant of a reading it touches two movements, and one is enough.
select
    passages.trip_key,
    passages.stop_sequence,
    passages.passed_at
from {{ ref("stop_passages") }} as passages
inner join {{ source("silver", "src_stops") }} as stops
    using (route_id, direction_id, stop_sequence)
left join {{ ref("movements") }} as movements
    on passages.trip_key = movements.trip_key
    and passages.passed_at between movements.from_at and movements.to_at
    and stops.distance_along_m > movements.from_distance_m
    and stops.distance_along_m <= movements.to_distance_m
group by passages.trip_key, passages.stop_sequence, passages.passed_at
having count(movements.trip_key) = 0
