terraform {
  required_version = ">= 1.5"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
}

provider "google" {
  project = var.project
  region  = var.region
  zone    = var.zone

  # The local ADC carries peabiru-sampa as its quota project. Bill API quota
  # to the collection project instead, so nothing here touches peabiru-sampa.
  billing_project       = var.project
  user_project_override = true
}
