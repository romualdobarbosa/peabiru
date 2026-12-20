with errors as (
    select
        *,
        -- Only exists as a window function. It leaves the nulls out.
        percentile_cont(error_secs, 0.5) over band as median_error_secs,
        percentile_cont(abs(error_secs), 0.5) over band
            as median_abs_error_secs
    from {{ ref("prediction_errors") }}
    window band as (partition by route_id, lead_from_min)
)

select
    route_id,
    lead_from_min,
    -- The same in every row of the group.
    any_value(lead_to_min) as lead_to_min,
    count(*) as prediction_count,
    countif(passed_at is not null) as with_passage_count,
    countif(passed_at is null) as without_passage_count,
    any_value(median_error_secs) as median_error_secs,
    any_value(median_abs_error_secs) as median_abs_error_secs
from errors
group by route_id, lead_from_min
