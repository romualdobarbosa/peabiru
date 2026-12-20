{{ config(materialized="ephemeral") }}

with cuts as (
    select
        route_id,
        direction_id,
        length_m,
        least(
            {{ var("terminal_cut_m") }},
            {{ var("terminal_cut_share") }} * length_m
        ) as cut_m
    from {{ source("silver", "src_route_directions") }}
)

select
    movements.*,
    -- km/h without dividing: metres * 3.6 against km/h * seconds.
    abs(movements.distance_m) * 3.6
        > {{ var("max_speed_kmh") }} * movements.duration_secs as is_too_fast
from {{ ref("movements") }} as movements
inner join cuts
    on movements.route_id = cuts.route_id
    and movements.direction_id = cuts.direction_id
where least(movements.from_distance_m, movements.to_distance_m) >= cuts.cut_m
    and greatest(movements.from_distance_m, movements.to_distance_m)
        <= cuts.length_m - cuts.cut_m
