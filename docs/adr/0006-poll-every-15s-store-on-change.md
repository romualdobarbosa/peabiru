# Poll every 15 seconds and store a snapshot only when it changes

SPTrans publishes neither a rate limit nor a refresh cadence, and community reports range from about 36 s to 85 s. The collector polls `/Posicao` every 15 s with backoff on errors and stores a snapshot only when its `hr` differs from the previous one. Every call, including unchanged ones, is still recorded as a metric, which is how the real cadence is measured.

## Consequences

- If the sample collections show SPTrans refreshes at 60 s or slower, the polling interval goes up and this ADR is updated with the measured number.
