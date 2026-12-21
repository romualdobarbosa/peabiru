# Own network instead of `default`, whose rules open SSH, RDP and ICMP to the
# whole internet.
resource "google_compute_network" "collect" {
  name                    = "peabiru-coleta-net"
  auto_create_subnetworks = false
}

resource "google_compute_subnetwork" "collect" {
  name          = "peabiru-coleta-subnet"
  region        = var.region
  network       = google_compute_network.collect.id
  ip_cidr_range = "10.10.0.0/24"
}

# SSH only from Identity-Aware Proxy, which is free. No port is open to the
# internet; `gcloud compute ssh --tunnel-through-iap` goes through this range.
resource "google_compute_firewall" "iap_ssh" {
  name          = "peabiru-coleta-allow-iap-ssh"
  network       = google_compute_network.collect.id
  direction     = "INGRESS"
  source_ranges = ["35.235.240.0/20"]
  target_tags   = ["peabiru-coleta"]

  allow {
    protocol = "tcp"
    ports    = ["22"]
  }
}

resource "google_service_account" "vm" {
  account_id   = "peabiru-coleta-vm"
  display_name = "Peabiru collection VM"
}

resource "google_compute_instance" "collect" {
  name         = "peabiru-coleta-vm"
  machine_type = "e2-micro" # free tier: one e2-micro per month in us-central1
  zone         = var.zone
  tags         = ["peabiru-coleta"]

  boot_disk {
    initialize_params {
      image = "debian-cloud/debian-12"
      type  = "pd-standard" # free tier covers 30 GB of standard disk, not balanced/SSD
      size  = 30
    }
  }

  network_interface {
    subnetwork = google_compute_subnetwork.collect.id

    # Ephemeral external IP: the only paid resource (US$ 0.005/h), needed to
    # reach the SPTrans API. Cloud NAT would cost more. Gone on destroy.
    access_config {}
  }

  service_account {
    email = google_service_account.vm.email
    # Broad scope, narrow IAM: what the VM can do is set by the bucket
    # bindings below, not by the scope.
    scopes = ["cloud-platform"]
  }

  # Runs on every boot and is idempotent. Secrets never go in metadata: the
  # .env is copied over IAP SSH by infra/deploy.sh.
  metadata_startup_script = file("${path.module}/startup.sh")

  shielded_instance_config {
    enable_secure_boot = true
  }

  # Lets `terraform apply` change the machine without a manual stop.
  allow_stopping_for_update = true
}

# Holds the exported run until it is downloaded. Standard in us-central1 is in
# the 5 GB free tier.
resource "google_storage_bucket" "collect" {
  name                        = "${var.project}-dados"
  location                    = upper(var.region)
  storage_class               = "STANDARD"
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  # The bucket outlives `terraform destroy` until its data is downloaded.
  force_destroy = false
}

# Bucket-scoped roles only, nothing at the project level. objectCreator writes
# the export; objectViewer lets `gcloud storage` list and read back object
# sizes to check the copy.
resource "google_storage_bucket_iam_member" "vm_creator" {
  bucket = google_storage_bucket.collect.name
  role   = "roles/storage.objectCreator"
  member = "serviceAccount:${google_service_account.vm.email}"
}

resource "google_storage_bucket_iam_member" "vm_viewer" {
  bucket = google_storage_bucket.collect.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.vm.email}"
}
