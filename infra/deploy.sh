#!/usr/bin/env bash
# Starts a collection run on the VM created by `terraform -chdir=infra apply`.
#
#   infra/deploy.sh <run_id> [duration]     # duration defaults to 24h
#
# Builds the collector image locally, copies it and the run files to
# /opt/peabiru over SSH through IAP, and starts peabiru-collect.service.
# The GCP project comes from PEABIRU_GCP_PROJECT or the terraform output
# `project`. The .env is only checked for a non-empty PREDICTION_ROUTES
# and sent by scp; secrets are never read or printed here.
set -euo pipefail

usage() {
  echo "usage: $0 <run_id> [duration]" >&2
  exit 2
}

[[ $# -ge 1 && $# -le 2 ]] || usage
run_id=$1
duration=${2:-24h}
[[ $run_id =~ ^[A-Za-z0-9._-]+$ ]] || {
  echo "run_id may only have letters, digits, '.', '_' and '-'" >&2
  exit 2
}
[[ $duration =~ ^([0-9]+[hms])+$ ]] || {
  echo "duration must look like 24h, 90m or 1h30m" >&2
  exit 2
}

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$repo"
# shellcheck source=infra/lib.sh
source infra/lib.sh

# Rejects a missing or empty PREDICTION_ROUTES so a collection never runs
# with arrival predictions silently disabled (ADR 0007).
has_prediction_routes() {
  local line val=""
  while IFS= read -r line || [[ -n $line ]]; do
    line=${line%$'\r'}
    if [[ $line =~ ^[[:space:]]*(export[[:space:]]+)?PREDICTION_ROUTES[[:space:]]*=(.*)$ ]]; then
      val=${BASH_REMATCH[2]}
      val=${val%%#*}
      val=${val//\"/}
      val=${val//\'/}
      val=${val//[[:space:],]/}
    fi
  done <"$1"
  [[ -n $val ]]
}

[[ -f .env ]] || die ".env not found in $repo"
has_prediction_routes .env ||
  die "PREDICTION_ROUTES is missing or empty in .env (see .env.example and ADR 0007)"
gtfs_day=$(TZ=America/Sao_Paulo date +%F)
gtfs_zip=data/raw/gtfs/$gtfs_day.zip
[[ -f $gtfs_zip ]] || die "$gtfs_zip not found; download today's GTFS first"

load_terraform_outputs

# Build and save the image. The tag the VM's compose expects is
# peabiru-collector (compose.yaml).
echo "Building the collector image"
docker compose build collector
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
echo "Saving the image"
docker save peabiru-collector | gzip -1 >"$work/peabiru-collector.tar.gz"
echo "Image archive: $(du -h "$work/peabiru-collector.tar.gz" | cut -f1)"

# Wait for the startup script: Docker, Compose and the systemd unit.
echo "Waiting for the VM to finish its startup script"
ready=
for _ in $(seq 60); do
  if vm_ssh 'docker compose version >/dev/null 2>&1 &&
             systemctl cat peabiru-collect.service >/dev/null 2>&1' 2>/dev/null; then
    ready=1
    break
  fi
  sleep 10
done
[[ -n $ready ]] || die "the VM is not ready after 10 min (Docker or peabiru-collect.service missing)"

# Upload to a private directory in the SSH user's home, then install.
upload=peabiru-upload
vm_ssh "umask 077 && rm -rf ~/$upload && mkdir -p ~/$upload/docker"
echo "Copying the image and the run files"
vm_scp "$work/peabiru-collector.tar.gz" compose.yaml compose.vm.yaml \
  "$gtfs_zip" "$vm_name:~/$upload/"
vm_scp docker/otel-collector.vm.yaml "$vm_name:~/$upload/docker/"
vm_scp .env "$vm_name:~/$upload/env"

vm_ssh "set -euo pipefail
u=~/$upload
sudo mkdir -p /opt/peabiru/docker /opt/peabiru/data/raw/gtfs /opt/peabiru/data/export
sudo install -m 644 \"\$u/compose.yaml\" \"\$u/compose.vm.yaml\" /opt/peabiru/
sudo install -m 644 \"\$u/docker/otel-collector.vm.yaml\" /opt/peabiru/docker/
sudo install -m 644 \"\$u/$gtfs_day.zip\" /opt/peabiru/data/raw/gtfs/
sudo install -m 600 -o root -g root \"\$u/env\" /opt/peabiru/.env
# The image runs as uid 999; export writes here.
sudo chown 999:999 /opt/peabiru/data/export
echo 'Loading the image'
gunzip -c \"\$u/peabiru-collector.tar.gz\" | sudo docker load
rm -rf \"\$u\"
printf 'COLLECT_RUN_ID=%s\nCOLLECT_DURATION=%s\n' '$run_id' '$duration' |
  sudo tee /opt/peabiru/run.env >/dev/null
# restart, not start: the unit may already be active from the boot.
sudo systemctl restart peabiru-collect.service
sleep 5
cd /opt/peabiru
sudo docker compose -f compose.yaml -f compose.vm.yaml --profile collect ps
"

cat <<EOF

Collection run $run_id started for $duration on $vm_name.
Follow it:
  gcloud compute ssh $vm_name --project=$project --zone=$zone --tunnel-through-iap \\
    --command='cd /opt/peabiru && sudo docker compose -f compose.yaml -f compose.vm.yaml logs -f --tail 50 collector'
When it ends:
  infra/finish.sh $run_id
EOF
