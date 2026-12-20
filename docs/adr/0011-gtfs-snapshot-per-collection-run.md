# Keep the GTFS of the day of each collection run

SPTrans updates its GTFS feed over time, and map matching must use the shapes and stops that were valid on the collection day. The GTFS zip of the collection day is stored in the raw layer, named by date (`data/raw/gtfs/<date>.zip`). Route `lt-tl` from the API equals `route_id` in the GTFS; the mapping from API direction `sl` 1/2 to GTFS `direction_id` 0/1 is inferred from terminal names and must be validated on real data before it is relied on.

Amended 2026-12-17: the SPTrans developer site only serves the GTFS to a logged-in user, so the collector does not download it. The zip is downloaded by hand right before the run and copied to `data/raw/gtfs/<date>.zip`. When a collection run starts, the collector checks that the file of the day exists; if it is missing, it logs a warning and keeps collecting, since positions cannot be fetched again later but the GTFS can. Automating the login on the portal was rejected: it is brittle and may break the site's terms of use.

Amended 2026-12-20: the mapping from `sl` to `direction_id` holds for routes as a whole, but the API sometimes reports the wrong direction for a single vehicle. Silver corrects those stretches and keeps the reported value (ADR 0018).
