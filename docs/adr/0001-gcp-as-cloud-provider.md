# Use GCP as the cloud provider

Peabiru runs on Google Cloud (Compute Engine, Artifact Registry, Cloud Storage, BigQuery), provisioned with Terraform and deployed by GitHub Actions through Workload Identity Federation, so no service account key is stored anywhere. AWS was the obvious alternative and is already covered by the author's earlier projects; a second provider adds more than going deeper into the first one, and the target job openings ask for GCP specifically.

## Consequences

- Costs are paid from the new account trial credits. The BigQuery sandbox is not used because it expires tables.
- A budget alert in Cloud Billing is part of the Terraform code, not a manual step.

Amended 2026-12-20: the project must not cost anything, so BigQuery runs in the sandbox after all. The sandbox has no billing account and therefore cannot charge. Its limits are acceptable: tables expire after 60 days, but all of them can be rebuilt from the local silver files and the results are exported; storage is capped at 10 GiB over the life of the project, so loads are kept small; DML is not available, so dbt models are full rebuilds. The trial credits are left for what has no sandbox, such as the collection VM, and how to keep that at zero cost is decided in the `infra-gcp` spec.

Amended 2026-12-21: the trial credits were already used by this account. The collection VM runs on the free tier in a separate project with a billing account, paying only for its IP (ADR 0019).
