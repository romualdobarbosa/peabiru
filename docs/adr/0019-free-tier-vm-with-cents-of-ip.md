# Run the collection on a free-tier e2-micro and pay only for its IP

The trial credits that ADR 0001 counted on were already used by this account, so the collection VM needs a billing account. It runs on the Compute Engine free tier: one e2-micro in `us-central1` with a 30 GB standard disk, both free. The only paid resource is the external IPv4 address the VM needs to reach the SPTrans API, at US$ 0.005 per hour while the VM exists. A 24-hour collection with its rehearsal costs about US$ 0.15, under the US$ 1 cap set by the owner on 2026-12-21.

The collection gets its own project, `peabiru-coleta`, with the billing account. `peabiru-sampa` keeps no billing account, so BigQuery stays in the sandbox and cannot charge.

## Considered options

- Trial credits on a new project: not available, the account already used its trial.
- The local machine: free, but public text could not say the collection ran on a GCP VM, and the VM and Terraform are part of what the project shows.
- A VM with no external IP behind Cloud NAT: NAT is billed per hour and per GB, so it costs more than the IP.
- Artifact Registry for the collector image, as the capability map planned: the image is built locally and copied to the VM over SSH instead. One collection does not need a registry, and the copy is inbound traffic, which is free.

## Consequences

- The e2-micro has 1 GB of memory. MongoDB's cache is capped at 256 MB and the VM gets a 2 GB swap file; the rehearsal measures memory before the real run.
- SSH only through IAP, which is free; no port is open to the internet.
- `terraform destroy` removes the VM, its disk and the IP when the collection ends. The bucket with the exported data stays in the free 5 GB until the data is downloaded, then it is deleted too.
- A budget of R$ 2 with e-mail alerts watches the project. It does not stop spending; the destroy does.
- The real cost is read from the billing report the day after and recorded in `docs/evidencias/`. Public text cites that number, not this estimate.
- Workload Identity Federation and the GitHub Actions deploy from the capability map are left out of this collection.
