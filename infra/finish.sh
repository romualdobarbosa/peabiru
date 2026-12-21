#!/usr/bin/env bash
# Ends a collection run on the VM: exports it, copies the export to the
# bucket and checks the copy before the VM may be destroyed.
#
#   infra/finish.sh <run_id>
#
# Run it after the collector has stopped. Prints "destroy released" only
# when every exported file is in the bucket with the same size.
set -euo pipefail

[[ $# -eq 1 ]] || {
  echo "usage: $0 <run_id>" >&2
  exit 2
}
run_id=$1
[[ $run_id =~ ^[A-Za-z0-9._-]+$ ]] || {
  echo "run_id may only have letters, digits, '.', '_' and '-'" >&2
  exit 2
}

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$repo"
# shellcheck source=infra/lib.sh
source infra/lib.sh

load_terraform_outputs
dest=gs://$bucket_name/$run_id

compose='sudo docker compose -f compose.yaml -f compose.vm.yaml --profile collect'

# Collector state: exited is the normal end; anything else gets a warning.
state=$(vm_ssh "cd /opt/peabiru && $compose ps -a --format '{{.State}}' collector")
if [[ $state != exited ]]; then
  echo "warning: the collector container is '${state:-missing}', not exited." >&2
  echo "The export takes what is in Mongo now. Ctrl+C within 15 s to stop." >&2
  sleep 15
fi

# Export inside the image, against the Mongo of the VM. A rerun keeps an
# export already made.
echo "Exporting $run_id on the VM"
vm_ssh "set -euo pipefail
cd /opt/peabiru
if sudo test -d data/export/$run_id; then
  echo 'data/export/$run_id already exists; keeping it'
else
  $compose run --rm --no-deps collector export $run_id data/export
fi"

echo "Copying to $dest"
vm_ssh "cd /opt/peabiru/data/export && gcloud storage cp -r $run_id gs://$bucket_name/"

# Compare path and size of every file, VM against bucket. The bucket is
# listed from here, with the user's credentials: the VM's service account
# only writes.
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
vm_ssh "cd /opt/peabiru/data/export/$run_id && find . -type f -printf '%P %s\n' | LC_ALL=C sort" \
  >"$work/vm.txt"
# Lines are "<bytes> <time> gs://..."; the TOTAL line is left out.
gcloud storage ls --project="$project" -l "$dest/**" |
  awk -v prefix="$dest/" 'index($3, prefix) == 1 { print substr($3, length(prefix) + 1), $1 }' |
  LC_ALL=C sort >"$work/bucket.txt"

files=$(wc -l <"$work/vm.txt")
bytes=$(awk '{ s += $2 } END { print s + 0 }' "$work/vm.txt")
if [[ $files -eq 0 ]] || ! diff -u "$work/vm.txt" "$work/bucket.txt"; then
  die "the bucket does not match the export on the VM; do not destroy"
fi

cat <<EOF

$files files, $bytes bytes: the VM and $dest match.
destroy released. First the VM, its disk and IP (what costs money):
  terraform -chdir=infra destroy -var project=$project -target=google_compute_instance.collect
Download to the local machine:
  mkdir -p data/export && gcloud storage cp -r --project=$project $dest data/export/
Then empty the bucket and destroy the rest:
  gcloud storage rm -r --project=$project "gs://$bucket_name/**"
  terraform -chdir=infra destroy -var project=$project
EOF
