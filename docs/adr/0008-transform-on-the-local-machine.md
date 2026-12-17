# Run transformations on the local machine with Airflow in Docker

Export, silver, BigQuery load and dbt are orchestrated by Airflow in Docker Compose on the author's machine, reading and writing Cloud Storage and BigQuery. Cloud Composer was rejected because it bills for an always-on environment, which is out of proportion for a dataset that is processed a handful of times. Dataflow stays as an optional extra for a single step, outside V1.
