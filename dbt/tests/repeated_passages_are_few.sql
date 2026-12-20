-- Repeated passages come from wrong positions in the API. Too many of them mean
-- that something else is wrong, and the headways cannot be trusted.
select
    countif(is_repeated) as repeated_count,
    count(*) as passage_count
from {{ ref("stop_passages") }}
having countif(is_repeated) > {{ var("max_repeated_share") }} * count(*)
