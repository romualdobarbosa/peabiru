# Keep an immutable raw layer and an idempotent bronze layer in MongoDB

Amended 2026-12-31 by ADR 0021: `readings` has no `2dsphere` index anymore, only `_id`. The layers and their guarantees do not change.

Collecting again is the only expensive thing in this project, so every API response is kept exactly as received in a raw layer, and the typed data everything else reads lives in a bronze layer that can be rebuilt from raw at any time. Both live in MongoDB during a collection run: the collector writes raw and bronze at once because Redis and geospatial queries need bronze while the run is going, and a `2dsphere` index cannot index points nested inside a whole-fleet document.

| Layer | Collections | Contents | Guarantee |
|---|---|---|---|
| raw | `raw_snapshots`, `raw_predictions` | untouched API body, `hr`, received time, collection run id | immutable, insert only |
| bronze | `readings` (`2dsphere`), `predictions` | one typed document per natural key, with lineage metadata (collection run id, source snapshot id and `hr`, received time, schema version) | idempotent upserts, no duplicates, rebuildable from raw |

A vehicle that sends no new position shows up in several consecutive snapshots with the same `ta`. Raw keeps every copy; bronze keeps one reading per (`vehicle_id`, `captured_at`). The same key arriving with different content is a reading conflict, not a duplicate: it is counted in a metric and logged, never silently dropped.

## Consequences

- `peabiru rebuild-bronze <run_id>` rebuilds bronze from raw only. Rebuilding twice must give identical collections.
- The silver layer reads bronze. A parsing bug is fixed by rebuilding bronze, never by collecting again.
- Raw and bronze are both exported to Cloud Storage before the VM is destroyed.
