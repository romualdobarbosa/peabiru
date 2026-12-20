-- Within each trajectory, every instant comes after the one before it.
select
    trip_key,
    position,
    instant
from {{ ref("replay_trips") }},
    unnest(instants) as instant with offset as position
qualify instant <= lag(instant) over (partition by trip_key order by position)
