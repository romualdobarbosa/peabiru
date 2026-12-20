{% set bands = var("prediction_lead_bands_min") %}

with predictions as (
    select
        -- Identical predictions are the same in every way, so the order of the
        -- ties does not change the result.
        row_number() over (
            order by
                vehicle_id, route_id, direction_id, stop_id, queried_at,
                arrival_at
        ) as prediction_key,
        *,
        timestamp_diff(arrival_at, queried_at, microsecond) / 1e6 as lead_secs
    from {{ source("silver", "src_predictions") }}
),

-- The last reading. A prediction due after it cannot be judged.
collection_end as (
    select max(captured_at) as ended_at
    from {{ source("silver", "src_readings") }}
),

visits as (
    select route_id, direction_id, stop_id, count(*) as visit_count
    from {{ source("silver", "src_stops") }}
    group by route_id, direction_id, stop_id
),

arrivals as (
    select
        predictions.prediction_key,
        passages.trip_key,
        passages.stop_sequence,
        passages.passed_at
    from predictions
    inner join visits using (route_id, direction_id, stop_id)
    inner join {{ ref("stop_passages") }} as passages
        on predictions.vehicle_id = passages.vehicle_id
        and predictions.route_id = passages.route_id
        and predictions.direction_id = passages.direction_id
        and predictions.stop_id = passages.stop_id
        and passages.passed_at >= predictions.queried_at
    -- A repeated passage comes from a wrong position: the real one is before.
    where visits.visit_count = 1 and not passages.is_repeated
    qualify row_number() over (
        partition by predictions.prediction_key
        order by passages.passed_at, passages.trip_key
    ) = 1
)

select
    predictions.prediction_key,
    predictions.vehicle_id,
    predictions.route_id,
    predictions.direction_id,
    predictions.stop_id,
    predictions.queried_at,
    predictions.arrival_at,
    predictions.lead_secs,
    -- Each band includes its upper end.
    case
        {% for upper in bands %}
        when predictions.lead_secs <= {{ upper * 60 }}
            then {{ 0 if loop.first else bands[loop.index0 - 1] }}
        {% endfor %}
        else {{ bands[-1] }}
    end as lead_from_min,
    case
        {% for upper in bands %}
        when predictions.lead_secs <= {{ upper * 60 }} then {{ upper }}
        {% endfor %}
    end as lead_to_min,
    arrivals.trip_key,
    arrivals.stop_sequence,
    arrivals.passed_at,
    timestamp_diff(arrivals.passed_at, predictions.arrival_at, microsecond)
    / 1e6 as error_secs,
    -- The first reason that holds wins.
    case
        when predictions.stop_id is null then "stop_not_found"
        when visits.visit_count > 1 then "stop_visited_twice"
        when arrivals.passed_at is not null then null
        when predictions.arrival_at > collection_end.ended_at
            then "after_collection_end"
        else "vehicle_did_not_pass"
    end as missing_reason
from predictions
cross join collection_end
left join visits using (route_id, direction_id, stop_id)
left join arrivals using (prediction_key)
