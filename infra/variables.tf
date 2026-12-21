variable "project" {
  description = "GCP project of the collection (peabiru-coleta). No default, so a run never lands on the wrong project."
  type        = string

  validation {
    condition     = var.project != "peabiru-sampa"
    error_message = "peabiru-sampa has no billing account and must stay out of this stack (ADR 0019)."
  }
}

# The Compute Engine free tier covers one e2-micro only in us-west1,
# us-central1 or us-east1.
variable "region" {
  description = "Region of the network, VM and bucket."
  type        = string
  default     = "us-central1"
}

variable "zone" {
  description = "Zone of the VM."
  type        = string
  default     = "us-central1-a"
}

# e2-micro is the free tier, but the rehearsal of 2026-12-21 took 50 to 70 s
# to store each snapshot on it (ADR 0019, amendment). A larger type is paid
# per hour, so it is chosen per run.
variable "machine_type" {
  description = "Machine type of the collection VM."
  type        = string
  default     = "e2-micro"
}
