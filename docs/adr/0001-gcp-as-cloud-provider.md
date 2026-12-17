# Use GCP as the cloud provider

Peabiru runs on Google Cloud (Compute Engine, Artifact Registry, Cloud Storage, BigQuery), provisioned with Terraform and deployed by GitHub Actions through Workload Identity Federation, so no service account key is stored anywhere. AWS was the obvious alternative and is already covered by the author's earlier projects; a second provider adds more than going deeper into the first one, and the target job openings ask for GCP specifically.

## Consequences

- Costs are paid from the new account trial credits. The BigQuery sandbox is not used because it expires tables.
- A budget alert in Cloud Billing is part of the Terraform code, not a manual step.
