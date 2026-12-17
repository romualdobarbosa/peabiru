# Collect predictions for about ten corridor lines only

Comparing predicted against actual arrival needs `/Previsao`, which is per line or per stop; covering the whole network every cycle would mean thousands of extra calls per minute against an API with no published limit. Predictions are collected every 60 s for a fixed sample of about ten routes that run along corridors, and actual arrival comes from map matching.

## Consequences

- Prediction accuracy results are valid for those routes only, and the README says so.
