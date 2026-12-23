# Peabiru

For 24 hours I recorded the positions São Paulo's city buses report, and built a map that plays the day back. On the way there, the data goes through a pipeline that measures how fast the buses ran and how long people waited at the stops.

**See it running at [peabiru.pages.dev](https://peabiru.pages.dev/).** The map is in Portuguese, and the [explanation of how it works](https://peabiru.pages.dev/como-funciona/?lang=en) is also in English.

It is a data engineering portfolio project. The recording ran on a Google Cloud VM from 17:05 on December 21 to 17:05 on December 22, 2026. That is Christmas week, so the numbers describe that day and shouldn't be read as a normal São Paulo weekday.

The positions come from Olho Vivo, the public API of SPTrans, the company that manages the city's buses. This project has no affiliation with SPTrans.

## In numbers

| What | Value | Source |
|---|---|---|
| Responses stored from the API | 8,212 | [collection log](docs/evidencias/plantao-coleta-2026-12-21.md) |
| Bus positions | 16,546,212 | [collection log](docs/evidencias/plantao-coleta-2026-12-21.md) |
| Time with no data in the 24 hours | 5 min 54 s | [collection log](docs/evidencias/plantao-coleta-2026-12-21.md) |
| Positions quarantined by the quality rules | 36,709 (0.22%) | [pipeline run](docs/evidencias/pipeline-24h-2026-12-22.md) |
| Cost of the virtual machine, rehearsals included | R$ 5.31 | [billing](docs/evidencias/custo-coleta-2026-12-23.md) |
| Average speed | 15.8 km/h | [pipeline run](docs/evidencias/pipeline-24h-2026-12-22.md) |
| Average wait at a stop | 14.5 min, against 11.0 planned | [pipeline run](docs/evidencias/pipeline-24h-2026-12-22.md) |
| Most buses running at once | 10,278, at 8:27 | [statistics](docs/evidencias/estatisticas-2026-12-23.md) |

The average wait assumes people reach the stop without checking the timetable.

## How it works

```mermaid
flowchart LR
  api[Olho Vivo API] --> collector
  subgraph vm[Google Cloud VM, 24 h]
    collector[Python collector] --> mongo[(MongoDB)]
    collector --> redis[(Redis)]
  end
  collector -.metrics.-> grafana[Grafana Cloud]
  mongo --> silver[Silver, GeoParquet]
  geo[GTFS and GeoSampa] --> silver
  silver --> gold[Gold, dbt on BigQuery]
  gold --> site[Static site]
```

1. The collector asks the API for the whole fleet every 10 seconds. It keeps each response as it arrived and also writes one document per bus position, which can be rebuilt from the original responses. Redis holds only the latest position of each bus.
2. The silver step runs on my machine. It places each position along the route of its line, splits the day into trips, marks what is inside a bus corridor and quarantines positions that can't be right, like a jump of kilometers in seconds. If too many fail the same rule, the pipeline stops.
3. dbt builds the gold tables in BigQuery, with speed by line and hour, the time each bus passed each stop, and the wait.
4. The site is made of static files. It draws the buses with deck.gl over MapLibre and never calls BigQuery or the API.

Terraform creates the VM and the bucket. The reasons behind each choice are in the [decision records](docs/adr/), in English. The specs, plans and evidence files are in Portuguese.

## What the data taught me

The API sometimes says a bus is going one way while it drives the other. The bus then seems to move backwards, which creates false trips and longer waits. The silver step finds these stretches and corrects the direction ([ADR 0018](docs/adr/0018-correct-wrong-direction-in-silver.md)).

Some buses sit in the middle of a route for hours with the line still on the sign. At 2 a.m. they were 43.5% of the measured time and pulled the average speed down from 22.9 to 12.9 km/h. Stops of 30 minutes or more no longer count towards speed ([measurements](docs/evidencias/estatisticas-2026-12-23.md)).

The VM also ran short of memory two hours in. No container went down, but the collector fell from 15 responses in five minutes to 8. An alert on that rate caught it, and I moved the collection to a larger machine, which cost 3 min 51 s of data ([collection log](docs/evidencias/plantao-coleta-2026-12-21.md)).

## Limits

- One day of data can't show what is typical. I plan to record an ordinary weekday in January.
- 68 lines are missing from the results. The timetable data describes their round trip as a single direction, and I couldn't split it reliably.
- Some lines have gaps of hours in the middle of the day. The data doesn't tell whether the buses stopped running or the tracking failed, and these gaps raise the average wait.
- This recording has no arrival predictions, because the setting that turns them on was missing. The comparison between predicted and actual arrival has only run on a 10-minute test.
- A parked bus whose GPS jumps more than 20 m still counts as slow.

## Running it

You need [uv](https://docs.astral.sh/uv/), Docker, Node 22, a free SPTrans developer token and a Google Cloud project with BigQuery (the sandbox is enough). Copy `.env.example` to `.env` and fill in `SPTRANS_TOKEN` and `GCP_PROJECT`. SPTrans only gives the GTFS file, with routes and timetables, to logged-in users, so download it by hand and save it as `data/raw/gtfs/<date>.zip`.

This records two hours and takes them all the way to the site.

```
uv sync
docker compose up -d mongo redis otel-collector
uv run peabiru collect --duration 2h --run-id my-run
uv run peabiru export my-run data/export

uv run peabiru reference gtfs data/raw/gtfs/<date>.zip
uv run peabiru reference geosampa
uv run peabiru silver data/export/my-run
uv run --env-file .env peabiru load data/silver/my-run
GOLD_DATASET=peabiru_my_run uv run --env-file .env dbt build --project-dir dbt
uv run --env-file .env peabiru export-gold my-run
uv run peabiru export-replay my-run
```

Then set `RUN_ID` in `site/src/run.ts` to `my-run` and start the site.

```
cd site
npm ci --ignore-scripts
npm run dev
```

The tests run with `uv run pytest` at the root and `npm test` in `site/`.

## Credits

Bus positions, routes and timetables come from SPTrans. Bus corridors, subprefectures and districts come from [GeoSampa](https://geosampa.prefeitura.sp.gov.br/), the city's map portal, under CC BY-SA 4.0. The base map is from [OpenFreeMap](https://openfreemap.org/), © [OpenMapTiles](https://www.openmaptiles.org/), with data from [OpenStreetMap](https://www.openstreetmap.org/copyright).

## License

The code is under the [MIT license](LICENSE). **It does not cover the data.**

- Positions, routes and timetables belong to SPTrans. They are free, but its access conditions forbid renting, sublicensing or selling them. That includes the replay files made from them.
- The bus corridors, subprefectures and districts from GeoSampa stay under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
- The map style and the Inter typeface keep their own licenses, in [`site/public/licenses/`](site/public/licenses/).
