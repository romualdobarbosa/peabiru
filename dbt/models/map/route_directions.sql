-- The shapes for the map. BigQuery may add or drop vertices, or turn a shape
-- into a multi-line, when it loads it: lengths come from length_m.
select
    route_id,
    direction_id,
    length_m,
    is_split,
    geography
from {{ source("silver", "src_route_directions") }}
