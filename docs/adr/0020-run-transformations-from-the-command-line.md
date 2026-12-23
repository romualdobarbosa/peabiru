# Run the transformations from the command line, without Airflow or Beam

Export, silver, BigQuery load, dbt and the exports for the site are commands run by hand, in order, on the author's machine. This replaces the Airflow and Dataflow parts of ADR 0008, which were planned and never built. The local machine and the rejection of Cloud Composer from ADR 0008 still hold.

## Considered options

- Airflow in Docker Compose: it earns its place in a pipeline that runs on a schedule. This one runs once per collection, and there has been one 24-hour collection so far. The author already used Airflow in another project, so adding it here would show nothing new.
- Apache Beam on Dataflow: silver processes the 16.5 million positions of the 24-hour collection in 8 min 55 s with 2.3 GB of memory on one machine (`docs/evidencias/pipeline-24h-2026-12-22.md`). Distributing that work would add code and cost for the same result.

## Consequences

- Nothing retries a failed step or keeps a history of the runs. Each command exits with an error, and whoever runs it decides what to do next.
- If collections become recurring, orchestration is worth another look. Beam would be, if the volume outgrew one machine or the indicators had to be computed live.
