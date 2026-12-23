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

## Amendment 2026-12-21: e2-small for the collection

The rehearsal showed the e2-micro cannot keep up: storing each snapshot took 50 to 70 s instead of a few seconds, so the collector saved one snapshot a minute instead of one every 10 s (`docs/evidencias/ensaio-vm-2026-12-21.md`). The collection runs on an e2-small (US$ 0.01675 per hour), which stores a snapshot in 3 to 4 s. With the IP, a 24-hour run costs about US$ 0.52, still under the US$ 1 cap; the owner approved it and raised the budget alert to R$ 6. The machine type is a Terraform variable and stays `e2-micro` by default. The VM no longer exports: it dumps MongoDB to the bucket and the export runs on the local machine.

## Amendment 2026-12-23: the real cost

Compute Engine charged R$ 5.31 to the project, rehearsals included (`docs/evidencias/custo-coleta-2026-12-23.md`). The e2-small ran out of memory two hours in, and the owner had already authorized one move to an e2-medium (US$ 0.03351 per hour). The next 24-hour collection should start on that size, so it will cost about the same.
