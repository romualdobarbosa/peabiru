#!/usr/bin/env bash
# Brings a collection run from the bucket to the local machine: downloads
# the dump made by infra/finish.sh, restores it into the local Mongo,
# checks the counts against the manifest and exports the run.
#
#   infra/restore.sh <run_id>
#
# Run it after `finish.sh` printed "destroy released"; the VM may already
# be destroyed, the bucket not. The restore has no --drop: the local runs
# stay, and a document whose _id is already here is skipped.
set -euo pipefail

[[ $# -eq 1 ]] || {
  echo "usage: $0 <run_id>" >&2
  exit 2
}
run_id=$1

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$repo"
# shellcheck source=infra/lib.sh
source infra/lib.sh
check_run_id "$run_id"

load_bucket_and_project
src=gs://$bucket_name/$run_id
dir=data/dump/$run_id
archive=$dir/$run_id.archive.gz
manifest=$dir/$run_id.manifest.json

# 1. Download. A rerun keeps an archive already here whose md5 matches.
echo "1/5 Downloading $src/ to $dir/"
mkdir -p "$dir"
gcloud storage cp --project="$project" "$src/$run_id.manifest.json" "$dir/"
want_bytes=$(jq -r '.archive.bytes' "$manifest")
want_md5=$(jq -r '.archive.md5' "$manifest")
if [[ -f $archive ]] && [[ $(md5sum "$archive" | cut -d' ' -f1) == "$want_md5" ]]; then
  echo "  $archive already here with the right md5; keeping it"
else
  gcloud storage cp --project="$project" "$src/$run_id.archive.gz" "$dir/"
fi
got_bytes=$(stat -c %s "$archive")
got_md5=$(md5sum "$archive" | cut -d' ' -f1)
[[ $got_bytes == "$want_bytes" && $got_md5 == "$want_md5" ]] ||
  die "$archive has $got_bytes bytes, md5 $got_md5; the manifest says $want_bytes, $want_md5"
echo "  $got_bytes bytes, md5 matches the manifest"

# 2. Local Mongo.
echo "2/5 Starting the local Mongo"
docker compose up -d --wait mongo

# 3. Restore. Only the peabiru database; without --drop, documents already
# here (same _id) are reported as failed and skipped.
echo "3/5 Restoring into the local database peabiru"
docker compose exec -T mongo mongorestore --gzip --archive --nsInclude 'peabiru.*' <"$archive"

# 4. Counts of the run against the manifest.
echo "4/5 Checking the counts of $run_id"
counts=$(docker compose exec -T mongo mongosh --quiet peabiru --eval "$(count_run_js "$run_id")" | tail -n 1)
jq -e 'type == "object"' <<<"$counts" >/dev/null 2>&1 || die "unexpected answer from mongosh: $counts"
forced=$(jq -r '.collector_state != "exited"' "$manifest")
bad=0
for name in $(jq -r '.counts | keys[]' "$manifest"); do
  want=$(jq -r --arg n "$name" '.counts[$n]' "$manifest")
  got=$(jq -r --arg n "$name" '.[$n] // 0' <<<"$counts")
  if [[ $got -eq $want ]]; then
    echo "  $name: $got"
  elif [[ $forced == true && $got -gt $want ]]; then
    # finish.sh --force counted while the collector still wrote.
    echo "  $name: $got, manifest $want (dumped with --force; more is expected)"
  else
    echo "  $name: $got, manifest $want" >&2
    bad=1
  fi
done
[[ $bad -eq 0 ]] || die "the local Mongo does not have the documents of the manifest"

# 5. Export, as the VM used to do.
echo "5/5 Exporting $run_id to data/export/$run_id"
uv run peabiru export "$run_id" data/export
