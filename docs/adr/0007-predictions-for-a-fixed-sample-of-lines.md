# Collect predictions for a fixed sample of ten lines

Comparing predicted against actual arrival needs `/Previsao`, which is per line or per stop; covering the whole network every cycle would mean thousands of extra calls per minute against an API with no published limit. Predictions are collected every 60 s for a fixed sample of about ten routes that run along corridors, and actual arrival comes from map matching.

Amended 2026-12-18: the sample is no longer corridor lines only, since that leaves nothing to compare corridors with. It is ten routes in five pairs, each pair contrasting one condition and keeping length and region as close as the data allows:

| Contrast | Routes |
|---|---|
| With and without a corridor | `6450-10`, `172R-10` |
| Center on a corridor, outskirts without one | `5105-10`, `2730-10` |
| Marginal Pinheiros and corridor, center to Santo Amaro | `6200-10`, `5300-10` |
| Slow and fast, Parque D. Pedro II to the far east | `3459-10`, `4313-10` |
| Outskirts with and without a corridor | `6000-10`, `576C-10` |

They were picked from the 2-hour sample of 2026-12-18 (average vehicles in service, speed), the GTFS of that day, the GeoSampa corridors and what `/Previsao/Linha` answers. The last one decided a lot: the API predicts only for some stops of each line, mostly on corridors and main avenues, and 20 of the 52 lines queried once that day had no predicted stop in either direction. `2202-10`, `8010-10`, `637A-10` and `917H-10`, first choices, gave way to lines with more predicted stops (`docs/evidencias/previsoes-2026-12-18.md`).

## Consequences

- Prediction accuracy results are valid for those routes, and only for the stops the API predicts. The README says so.
- The center and outskirts pair changes region and corridor at once, so it shows extremes and does not isolate a cause.
- The sample favors lines with many vehicles. The API has no passenger counts, so it says nothing about the most used lines.
- The slow and fast pair was measured between 13:14 and 15:14 and may not hold at rush hour.
