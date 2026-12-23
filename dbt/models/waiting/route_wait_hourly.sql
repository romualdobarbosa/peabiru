with in_service as (
    select
        *,
        -- Interpolates the two in the middle. Only exists as a window function.
        percentile_cont(headway_secs, 0.5) over (
            partition by route_id, direction_id, local_date, hour
        ) as median_headway_secs
    from {{ ref("headways") }}
    where not is_out_of_service and not is_near_terminal
),

sums as (
    select
        route_id,
        direction_id,
        local_date,
        hour,
        count(*) as headway_count,
        sum(headway_secs) as headway_sum_secs,
        sum(headway_secs * headway_secs) as headway_sq_sum,
        sum(headway_secs * scheduled_headway_secs) as scheduled_product_sum,
        countif(
            headway_secs < {{ var("bunched_share") }} * scheduled_headway_secs
        ) as bunched_count,
        countif(
            headway_secs > {{ var("gap_share") }} * scheduled_headway_secs
        ) as gap_count,
        -- The same in every row of the group.
        any_value(median_headway_secs) as median_headway_secs
    from in_service
    group by route_id, direction_id, local_date, hour
)

select
    *,
    headway_sq_sum / (2 * headway_sum_secs) as average_wait_secs,
    scheduled_product_sum / (2 * headway_sum_secs) as scheduled_wait_secs,
    bunched_count / headway_count as bunched_share,
    gap_count / headway_count as gap_share
from sums
