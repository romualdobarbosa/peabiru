# Download the GTFS on the day of each collection run

SPTrans updates its GTFS feed over time, and map matching must use the shapes and stops that were valid on the collection day. The collector downloads the GTFS zip when a collection run starts and stores it in the raw layer, named by date. Route `lt-tl` from the API equals `route_id` in the GTFS; the mapping from API direction `sl` 1/2 to GTFS `direction_id` 0/1 is inferred from terminal names and must be validated on real data before it is relied on.
