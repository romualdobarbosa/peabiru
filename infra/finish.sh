#!/usr/bin/env bash
# Ends a collection run on the VM: dumps its MongoDB to the bucket and
# checks the copy before the VM may be destroyed. The export runs on the
# local machine afterwards (infra/restore.sh): on the VM it took 13 min for
# 20 min of collection, mongodump took 43 s.
#
#   infra/finish.sh [--force] <run_id>
#
# Stops with an error if the collector has not exited; --force dumps anyway.
# Prints "destroy released" only when the archive and its manifest are in
# the bucket with the size and md5 of the files on the VM.
set -euo pipefail

usage() {
  echo "usage: $0 [--force] <run_id>" >&2
  exit 2
}

force=
if [[ ${1:-} == --force ]]; then
  force=1
  shift
fi
[[ $# -eq 1 ]] || usage
run_id=$1

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$repo"
# shellcheck source=infra/lib.sh
source infra/lib.sh
check_run_id "$run_id"

load_terraform_outputs
dest=gs://$bucket_name/$run_id
archive=$run_id.archive.gz
manifest=$run_id.manifest.json
dump_dir=/opt/peabiru/data/dump

compose='sudo docker compose -f compose.yaml -f compose.vm.yaml --profile collect'

# 1. The collector must have exited, or the counts and the dump disagree.
echo "Checking the collector"
state=$(vm_ssh "cd /opt/peabiru && $compose ps -a --format '{{.State}}' collector")
if [[ $state != exited ]]; then
  if [[ -z $force ]]; then
    die "the collector container is '${state:-missing}', not exited. Wait for the end of the run, or use --force to dump what is in Mongo now"
  fi
  echo "warning: the collector container is '${state:-missing}'; --force, dumping anyway." >&2
fi

# 2. Documents of this run in each collection.
echo "Counting the documents of $run_id in the VM's Mongo"
counts=$(vm_ssh "cd /opt/peabiru && $compose exec -T mongo mongosh --quiet peabiru --eval '$(count_run_js "$run_id")'" | tail -n 1)
jq -e 'type == "object"' <<<"$counts" >/dev/null 2>&1 || die "unexpected answer from mongosh: $counts"
jq -r 'to_entries[] | "  \(.key) \(.value)"' <<<"$counts"
[[ $(jq '.raw_snapshots' <<<"$counts") -gt 0 ]] || die "no raw_snapshots of $run_id in the VM's Mongo"

# 3. Dump of the whole peabiru database. It also has the test runs made on
# this VM; the manifest says which counts are of this run. Written to
# .partial first, so a rerun keeps only a dump that finished.
echo "Dumping the peabiru database to $dump_dir/$archive"
vm_ssh "set -euo pipefail
cd /opt/peabiru
sudo mkdir -p $dump_dir
if sudo test -f $dump_dir/$archive; then
  echo '$archive already exists; keeping it'
else
  $compose exec -T mongo mongodump --db=peabiru --gzip --archive |
    sudo tee $dump_dir/$archive.partial >/dev/null
  sudo mv $dump_dir/$archive.partial $dump_dir/$archive
fi"
read -r bytes md5 < <(vm_ssh "sudo stat -c %s $dump_dir/$archive && sudo md5sum $dump_dir/$archive | cut -d' ' -f1" | paste -sd' ') || true
[[ $bytes =~ ^[0-9]+$ && $md5 =~ ^[0-9a-f]{32}$ ]] || die "could not read the size and md5 of the archive on the VM"
echo "Archive: $bytes bytes, md5 $md5"

# 4. Manifest, built here (the VM has no jq) and written next to the archive.
manifest_json=$(jq -n \
  --arg run_id "$run_id" \
  --arg created_at "$(date -u +%FT%TZ)" \
  --arg collector_state "${state:-missing}" \
  --arg archive "$archive" \
  --argjson bytes "$bytes" \
  --arg md5 "$md5" \
  --argjson counts "$counts" \
  '{collection_run_id: $run_id, created_at: $created_at,
    collector_state: $collector_state,
    archive: {file: $archive, bytes: $bytes, md5: $md5, database: "peabiru",
      note: "mongodump of the whole database; it may hold other runs"},
    counts: $counts}')
# The JSON has no single quotes: the run_id cannot have them.
vm_ssh "printf '%s\n' '$manifest_json' | sudo tee $dump_dir/$manifest >/dev/null"

# 5. Copy to the bucket from the VM. No parallel composite upload: a
# composite object has no md5 to check against.
echo "Copying to $dest/"
vm_ssh "cd $dump_dir && CLOUDSDK_STORAGE_PARALLEL_COMPOSITE_UPLOAD_ENABLED=False \
  gcloud storage cp $archive $manifest $dest/"

# 6. Size and md5 of each object against the file on the VM. The bucket is
# read from here, with the user's credentials: the VM's service account
# only writes.
echo "Checking the bucket"
for file in "$archive" "$manifest"; do
  read -r vm_bytes vm_md5 < <(vm_ssh "sudo stat -c %s $dump_dir/$file && sudo md5sum $dump_dir/$file | cut -d' ' -f1" | paste -sd' ') || true
  read -r gs_bytes gs_md5_b64 < <(gcloud storage objects describe "$dest/$file" \
    --project="$project" --format='value(size,md5_hash)' | tr '\t' ' ') ||
    die "$dest/$file not found in the bucket; do not destroy"
  gs_md5=$(b64_to_hex <<<"${gs_md5_b64:-}")
  echo "  $file: VM $vm_bytes bytes $vm_md5, bucket $gs_bytes bytes $gs_md5"
  if [[ -z $vm_md5 || $vm_bytes != "$gs_bytes" || $vm_md5 != "$gs_md5" ]]; then
    die "$file in the bucket does not match the VM; do not destroy"
  fi
done

cat <<EOF

Archive and manifest in $dest match the VM.
destroy released. First the VM, its disk and IP (what costs money):
  terraform -chdir=infra destroy -var project=$project -target=google_compute_instance.collect
Download, restore into the local Mongo and export:
  infra/restore.sh $run_id
Then empty the bucket and destroy the rest:
  gcloud storage rm -r --project=$project "gs://$bucket_name/**"
  terraform -chdir=infra destroy -var project=$project
EOF
