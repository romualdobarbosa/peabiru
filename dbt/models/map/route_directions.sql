-- The shapes for the map. BigQuery may add or drop vertices, or turn a shape
-- into a multi-line, when it loads it: lengths come from length_m,
-- and the exact vertices from the shape_ arrays.
select
    route_id,
    direction_id,
    length_m,
    is_split,
    headsign,
    shape_lons,
    shape_lats,
    shape_distances_m,
    geography
from {{ source("silver", "src_route_directions") }}
