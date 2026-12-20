with sums as (
    select
        to_corridor_id as corridor_id,
        local_date,
        hour,
        sum(if(is_too_fast, 0, distance_m)) as distance_m,
        sum(if(is_too_fast, 0, duration_secs)) as duration_secs,
        countif(not is_too_fast) as movement_count,
        countif(is_too_fast) as too_fast_count
    from {{ ref("speed_movements") }}
    -- Both in the same corridor, or both outside every one (two nulls).
    where from_corridor_id is not distinct from to_corridor_id
    group by corridor_id, local_date, hour
)

select
    sums.corridor_id,
    corridors.name as corridor_name,
    sums.* except (corridor_id),
    3.6 * safe_divide(sums.distance_m, sums.duration_secs) as speed_kmh
from sums
left join {{ source("silver", "src_corridors") }} as corridors
    on sums.corridor_id = corridors.corridor_id
