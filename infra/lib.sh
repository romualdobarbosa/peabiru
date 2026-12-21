# shellcheck shell=bash
# Shared by the scripts in infra/; sourced, not run.

die() {
  echo "error: $*" >&2
  exit 1
}

# shellcheck disable=SC2034  # used by the scripts that source this file
# Sets bucket_name and project from the terraform outputs. Enough for
# restore.sh, which runs after the VM is destroyed. PEABIRU_GCP_PROJECT wins
# over the output `project`. Never peabiru-sampa, which has no billing
# account (ADR 0019).
load_bucket_and_project() {
  local tf=(terraform -chdir=infra output -raw)
  bucket_name=$("${tf[@]}" bucket_name) || die "no terraform output bucket_name; run terraform apply first"
  project=${PEABIRU_GCP_PROJECT:-$("${tf[@]}" project 2>/dev/null || true)}
  [[ -n $project ]] || die "set PEABIRU_GCP_PROJECT or add a terraform output project"
  [[ $project != peabiru-sampa ]] || die "peabiru-sampa is the BigQuery sandbox; the VM lives in peabiru-coleta"
}

# shellcheck disable=SC2034  # used by the scripts that source this file
# Sets vm_name, zone, bucket_name and project from the terraform outputs.
load_terraform_outputs() {
  local tf=(terraform -chdir=infra output -raw)
  vm_name=$("${tf[@]}" vm_name) || die "no terraform output vm_name; run terraform apply first"
  zone=$("${tf[@]}" zone) || die "no terraform output zone"
  load_bucket_and_project
}

vm_ssh() {
  gcloud compute ssh "$vm_name" --project="$project" --zone="$zone" \
    --tunnel-through-iap --quiet --command="$1"
}

vm_scp() {
  gcloud compute scp --project="$project" --zone="$zone" \
    --tunnel-through-iap --quiet "$@"
}

# Cloud Storage reports md5_hash in base64; md5sum prints hex.
b64_to_hex() {
  base64 -d | od -An -v -tx1 | tr -d ' \n'
}

# Prints a mongosh script that counts the documents of one collection run
# in the four collections of the collector, as one line of JSON. The field
# names are the ones of src/peabiru/collector/export.py. The run_id has
# been checked by the caller (letters, digits, '.', '_', '-').
count_run_js() {
  local id=$1
  printf '%s' "const id = \"$id\"; print(JSON.stringify({" \
    "raw_snapshots: db.raw_snapshots.countDocuments({collection_run_id: id}), " \
    "raw_predictions: db.raw_predictions.countDocuments({collection_run_id: id}), " \
    "readings: db.readings.countDocuments({\"lineage.collection_run_id\": id}), " \
    "predictions: db.predictions.countDocuments({\"lineage.collection_run_id\": id})}));"
}

check_run_id() {
  [[ $1 =~ ^[A-Za-z0-9._-]+$ ]] || {
    echo "run_id may only have letters, digits, '.', '_' and '-'" >&2
    exit 2
  }
}
