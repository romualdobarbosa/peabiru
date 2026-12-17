# Use Redis for the current position of each bus, with real readers

During a collection run the collector writes every reading to a Redis geo set (GEOADD), keeping only the latest position per vehicle. It exists because something reads it: metrics for active buses and buses stopped for more than N minutes, shown in Grafana, and a `peabiru near <lat> <lon> <radius>` command built on GEOSEARCH. A Redis that nothing reads would be decoration.

## Consequences

- Redis is not a source for the silver layer. Its content is lost with the VM, on purpose.
