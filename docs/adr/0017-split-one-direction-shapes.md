# Split one-direction shapes into outbound and return halves in silver

For 212 routes seen in the sample, the GTFS describes a single direction whose shape covers the whole round trip, while the API reports directions 1 and 2. Direction 2 is the return along that same shape, often on the same streets, so one coordinate can match two distances along the route and a plain projection picks the wrong one. Silver cuts each of these shapes at a split point: direction 1 is projected only onto the part before it, direction 2 only onto the part after it. Each half is then an ordinary route direction.

On the 2-hour sample, with the split point estimated from half of the vehicles and checked on the other half, 99% of the readings fell within 20 m of the right half. The share of direction 2 movements going forward was 97%, the same as on routes with two shapes, against 71% on circular routes without the split (`docs/evidencias/sentido-unico-2026-12-18.md`).

## Considered options

- Treat the round trip as one loop and tell the halves apart by the vehicle's previous position. It stays closer to the GTFS and needs no estimate, but it ignores the direction the API already gives, and after a gap in the data a wrong guess carries over to the next readings. It was not tested.
- Drop direction 2 of these routes. It is the simplest option, but it loses 5.6% of the sample readings and leaves these routes without their return.

## Consequences

- The split point is our estimate, not SPTrans data. It is computed from the readings of the collection run and stored as a silver table, with the share of readings that fit. Bronze keeps the readings as reported and the reference layers keep only external data.
- A route with too few readings, or whose split fits badly, stays out of the indicators, with the reason recorded. In the sample, 54 of the 212 routes had too few readings to test and 8 of the other 158 fitted less than 95% of the readings. The limits are set in the silver spec.
- Stops are assigned to a half by their distance along the route. Both halves take the scheduled headway of the round trip, since every vehicle that goes out is expected to come back.
- An error in the split point sends readings near the turn to the wrong half.
