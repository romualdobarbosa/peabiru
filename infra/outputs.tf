output "vm_name" {
  value = google_compute_instance.collect.name
}

output "zone" {
  value = google_compute_instance.collect.zone
}

output "bucket_name" {
  value = google_storage_bucket.collect.name
}

output "project" {
  value = var.project
}
