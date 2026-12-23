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
),

steps as (
    select
        *,
        abs(distance_m) < {{ var("stand_step_m") }} as is_still,
        countif(abs(distance_m) >= {{ var("stand_step_m") }}) over (
            partition by trip_key order by to_at
        ) as steps_before
    from {{ ref("movements") }}
),

-- A stand is a row of short steps, found over the whole trip.
stands as (
    select
        * except (is_still, steps_before),
        is_still
        and sum(if(is_still, duration_secs, 0)) over (
            partition by trip_key, steps_before
        ) >= {{ var("stand_min_s") }} as is_standing
    from steps
)

select
    movements.* except (is_standing),
    -- km/h without dividing: metres * 3.6 against km/h * seconds.
    abs(movements.distance_m) * 3.6
        > {{ var("max_speed_kmh") }} * movements.duration_secs as is_too_fast
from stands as movements
inner join cuts
    on movements.route_id = cuts.route_id
    and movements.direction_id = cuts.direction_id
where least(movements.from_distance_m, movements.to_distance_m) >= cuts.cut_m
    and greatest(movements.from_distance_m, movements.to_distance_m)
        <= cuts.length_m - cuts.cut_m
    and not movements.is_standing
