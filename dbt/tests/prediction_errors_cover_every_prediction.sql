-- One row per prediction: none left out, none counted twice.
select
    (select count(*) from {{ source("silver", "src_predictions") }})
        as prediction_count,
    (select count(*) from {{ ref("prediction_errors") }}) as error_count
from (select 1)
where
    (select count(*) from {{ source("silver", "src_predictions") }})
    != (select count(*) from {{ ref("prediction_errors") }})
