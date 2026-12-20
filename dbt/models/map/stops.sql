-- The stops for the map. Where a stop is along the route comes from
-- distance_along_m, never from the geography.
select
    route_id,
    direction_id,
    stop_sequence,
    stop_id,
    stop_name,
    distance_along_m,
    geography
from {{ source("silver", "src_stops") }}
