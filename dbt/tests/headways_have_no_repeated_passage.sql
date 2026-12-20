-- Both ends of every headway are passages at that stop that are not repeated.
with valid_passages as (
    select *
    from {{ ref("stop_passages") }}
    where not is_repeated
)

select
    headways.trip_key,
    headways.stop_sequence,
    headways.previous_passed_at,
    headways.passed_at
from {{ ref("headways") }} as headways
left join valid_passages as ends
    on headways.trip_key = ends.trip_key
    and headways.stop_sequence = ends.stop_sequence
    and headways.passed_at = ends.passed_at
left join valid_passages as starts
    on headways.route_id = starts.route_id
    and headways.direction_id = starts.direction_id
    and headways.stop_sequence = starts.stop_sequence
    and headways.previous_passed_at = starts.passed_at
where ends.trip_key is null or starts.trip_key is null
