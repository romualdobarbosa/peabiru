# Keep only the `_id` index on `readings`

During the 24-hour collection, storing a snapshot on the e2-small went from 3 s to more than 20 s, because the data and indexes of `readings` no longer fit in memory (`docs/evidencias/plantao-coleta-2026-12-21.md`). Three of its four indexes were not used by any code in the project, and every new reading had to update them all. The collector no longer creates them:

- (`vehicle_id`, `captured_at`), unique: `_id` is already the vehicle plus the capture time, so it rejects the same duplicates.
- `2dsphere` on `location`: the search for nearby vehicles runs on Redis (ADR 0005), and the spatial work of silver and gold happens outside MongoDB.
- `lineage.snapshot_id`: no query filters by it. Export and rebuild filter by collection run.

In a local simulation with 6.2 million real readings and little memory, 15 snapshots took 92 s with the four indexes and 22 s with `_id` alone. With memory to spare, 12 snapshots took 17 s and 9 s (`docs/evidencias/indices-readings-2026-12-31.md`). The three were removed together, so the cost of each one is not known.

## Considered options

- Only a larger machine: it solved the problem on 2026-12-21, but the indexes keep growing with the collection and would still be paid for on every write.
- Create the indexes after the collection: nothing reads them then either.
- A `hint` on the upsert, to replace the index filter set by hand during the collection: with a single index there is no other for MongoDB to choose, and the hint made no clear difference in the simulation.

## Consequences

- On the history in MongoDB, `$near` and `$geoNear` fail without the index, and other geospatial queries scan the whole collection. Whoever needs them creates the index after the collection. Only a test did.
- Databases that already have the old indexes keep them. The collector does not drop them.
- The index filter is no longer needed after a restart of MongoDB.
- The gain on the VM is still to be measured, in the next collection.
