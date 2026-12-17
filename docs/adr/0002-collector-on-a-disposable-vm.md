# Run the collector on a disposable Compute Engine VM

The 24 h collection runs on a single Compute Engine VM with Docker Compose (collector, MongoDB, Redis, OpenTelemetry Collector), which is destroyed when the collection ends. Cloud Run was rejected because MongoDB and Redis hold state for the whole run and a request-scoped, autoscaled service would lose it or need managed databases that cost money while idle.

## Consequences

- Before `terraform destroy`, the raw and bronze layers are exported to Cloud Storage. Nothing lives only on the VM.
- Nothing is collected outside a collection run. Public text says "ran for N hours on a GCP VM", never "in production".
