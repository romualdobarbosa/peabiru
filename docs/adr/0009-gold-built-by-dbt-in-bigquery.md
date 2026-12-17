# Build the gold layer with dbt in BigQuery; DuckDB stays local

Silver GeoParquet is loaded from Cloud Storage into BigQuery with `GEOGRAPHY` columns and dbt-bigquery builds every gold model there. DuckDB with the `spatial` extension is used only for local exploration and silver data quality checks. The two engines have different spatial functions, so one dbt project cannot target both; putting gold in BigQuery makes it do real work instead of acting as a dump, and 24 h of data fits in the free query tier.
