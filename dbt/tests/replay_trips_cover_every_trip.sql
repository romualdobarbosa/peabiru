-- Every trip has a trajectory: a trip with no reading would leave a hole.
select trips.trip_key
from {{ source("silver", "src_trips") }} as trips
left join {{ ref("replay_trips") }} as replay using (trip_key)
where replay.trip_key is null
