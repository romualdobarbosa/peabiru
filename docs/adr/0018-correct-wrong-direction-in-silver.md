# Correct the direction when the API reports the wrong one

The API sometimes reports a vehicle in one direction while it drives the other. Its positions come already snapped to the shape of the reported direction, so the vehicle seems to move backwards, silver opens false trips, speed drops and false gaps appear in the wait. On the 2-hour sample this hit 0.8% of the readings, 361 vehicles and 217 routes. It is almost never a whole day: the error covers a stretch and usually ends at a terminal, when the API switches direction too early or too late (`docs/evidencias/sentido-errado-2026-12-20.md`).

Silver moves a stretch of readings to the other direction of the same route when, on the other shape, the vehicle moves forward at least `DIRECTION_FIX_MIN_ADVANCE_M` (1,500 m), over at least 4 readings, at a possible speed, and that path explains the readings much better than the reported direction. The choice is made over the whole stretch by a least-cost search, as in the 2026-12-19 amendment to ADR 0012. Distance along the route of a corrected reading is projected again on the right shape, not mirrored. A corrected reading more than `OFF_ROUTE_M` from the right shape is quarantined as `off_route`: the API snapped it to a street the bus was not on.

## Considered options

- Wait for the 24-hour collection before any rule. Rejected: on the sample the error halves the speed of one of the ten comparison routes and inflates its wait by a third, and every indicator built on top would carry it.
- Swap the whole vehicle, or whole chains of trips opened by backward moves. Simpler, but the part where the bus was right starts going backwards: 459 and 572 corrected movements still move back, against 39 with the chosen rule.
- A minimum advance of 1,000 m. It corrects more, but 2 of 8 stretches checked by hand between 1,000 and 1,500 m were not wrong directions, against 19 of 19 above 1,500 m. Leaving an API error uncorrected keeps a known error; a wrong correction would be ours.

## Consequences

- `direction_id` in silver is the corrected direction, and `reported_direction_id` keeps what the API said, in readings and quarantine. Trips say whether they were corrected, and the quality report counts the corrections. The gold uses the corrected direction with no change to its models.
- What the rule does not fix: early switches less than 1.5 km from the terminal, short back-and-forth noise, vehicles that alternate between two routes and frozen positions. They are measured again on the 24-hour collection, and the minimum advance is reviewed there.
- ADR 0011 still holds: the mapping from `sl` to `direction_id` is right for the route as a whole. This rule fixes single vehicles where the API is wrong.
