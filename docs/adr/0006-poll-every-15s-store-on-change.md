# Poll every 10 seconds and store a snapshot only when it changes

SPTrans publishes neither a rate limit nor a refresh cadence, and community reports range from about 36 s to 85 s. The collector polls `/Posicao` every 15 s with backoff on errors and stores a snapshot only when its `hr` differs from the previous one. Every call, including unchanged ones, is still recorded as a metric, which is how the real cadence is measured.

Amended 2026-12-18: `hr` is only `HH:MM`, so it names a minute, not an update. On 2026-12-18 two `/Posicao` responses 21 s apart came with the same `hr` (11:42), and 4,864 of the 9,632 vehicles present in both already had a new `ta`, most of them about 45 s after the previous one. The second response would have been thrown away without reaching raw. A snapshot is now stored when its lines and vehicles (`l`) differ from the last snapshot stored in the run, compared by a hash kept in the raw document; a new `hr` alone stores nothing. The raw id is the reception time in UTC milliseconds, and the unique index on `hr` is gone. `hr` is still stored, as data. Raw predictions follow the same reasoning: their id is the reception time too, and every answer is stored.

Amended 2026-12-18 (interval): the collector now polls every 10 s instead of 15 s. Each vehicle sends a new position every 44 or 45 s in most cases, but some come at shorter intervals. Measured against a 30-minute run at 5 s, polling every 10 s misses about 4% of the readings and every 15 s about 7%, and 10 s takes half the raw storage of 5 s (`docs/evidencias/amostra-2026-12-18.md`).

## Consequences

- If the sample collections show SPTrans refreshes at 60 s or slower, the polling interval goes up and this ADR is updated with the measured number.
- Raw can grow up to about six times compared with one snapshot per minute, since at 10 s there are up to six different responses in a minute. A shorter interval raises that ceiling. Bronze grows only with new readings, because its key is (`vehicle_id`, `captured_at`).
