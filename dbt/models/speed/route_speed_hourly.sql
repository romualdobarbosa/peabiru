with sums as (
    select
        route_id,
        direction_id,
        local_date,
        hour,
        sum(if(is_too_fast, 0, distance_m)) as distance_m,
        sum(if(is_too_fast, 0, duration_secs)) as duration_secs,
        countif(not is_too_fast) as movement_count,
        countif(is_too_fast) as too_fast_count
    from {{ ref("speed_movements") }}
    group by route_id, direction_id, local_date, hour
)

select
    *,
    3.6 * safe_divide(distance_m, duration_secs) as speed_kmh
from sums
