# shellcheck shell=bash
# Shared by infra/deploy.sh and infra/finish.sh; sourced, not run.

die() {
  echo "error: $*" >&2
  exit 1
}

# shellcheck disable=SC2034  # used by the scripts that source this file
# Sets vm_name, zone, bucket_name and project from the terraform outputs.
# PEABIRU_GCP_PROJECT wins over the output `project`. Never peabiru-sampa,
# which has no billing account (ADR 0019).
load_terraform_outputs() {
  local tf=(terraform -chdir=infra output -raw)
  vm_name=$("${tf[@]}" vm_name) || die "no terraform output vm_name; run terraform apply first"
  zone=$("${tf[@]}" zone) || die "no terraform output zone"
  bucket_name=$("${tf[@]}" bucket_name) || die "no terraform output bucket_name"
  project=${PEABIRU_GCP_PROJECT:-$("${tf[@]}" project 2>/dev/null || true)}
  [[ -n $project ]] || die "set PEABIRU_GCP_PROJECT or add a terraform output project"
  [[ $project != peabiru-sampa ]] || die "peabiru-sampa is the BigQuery sandbox; the VM lives in peabiru-coleta"
}

vm_ssh() {
  gcloud compute ssh "$vm_name" --project="$project" --zone="$zone" \
    --tunnel-through-iap --quiet --command="$1"
}

vm_scp() {
  gcloud compute scp --project="$project" --zone="$zone" \
    --tunnel-through-iap --quiet "$@"
}
