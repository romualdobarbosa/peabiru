{#
    Fails on every row whose geography is null, empty, of another type than the
    ones given, or not wholly inside a box around Greater São Paulo. BigQuery
    only stores valid geographies, so this is what is left to check. The box
    holds the 39 municipalities of the metropolitan region, with some margin.
    Types are as ST_GEOMETRYTYPE names them, such as ST_LineString.
#}
{% test geography_is_valid(
    model,
    column_name,
    types,
    min_lon=-47.25,
    max_lon=-45.65,
    min_lat=-24.10,
    max_lat=-23.15
) %}

with checked as (
    select
        {{ column_name }} as geography,
        st_boundingbox({{ column_name }}) as box
    from {{ model }}
)

select *
from checked
where geography is null
    or st_isempty(geography)
    or st_geometrytype(geography) not in (
        {%- for type in types %}'{{ type }}'{{ ", " if not loop.last }}{% endfor -%}
    )
    or box.xmin < {{ min_lon }}
    or box.xmax > {{ max_lon }}
    or box.ymin < {{ min_lat }}
    or box.ymax > {{ max_lat }}

{% endtest %}
