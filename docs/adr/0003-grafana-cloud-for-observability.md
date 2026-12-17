# Send telemetry to Grafana Cloud over OTLP

The OpenTelemetry Collector on the VM exports metrics, logs and traces over OTLP to the Grafana Cloud free tier. A self-hosted Prometheus and Grafana on the same VM would be destroyed with it, and one at home would need a tunnel or an open port; Grafana Cloud keeps the dashboards after the VM is gone with the same Prometheus, Loki, Tempo and PromQL underneath.

## Consequences

- Dashboard screenshots and the dashboard JSON export are saved to `docs/evidencias/` as the record of each collection run.
