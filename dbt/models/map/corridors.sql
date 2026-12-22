-- The corridors for the map, with every stretch of each one in one shape.
select
    corridor_id,
    name as corridor_name,
    geography
from {{ source("silver", "src_corridors") }}
