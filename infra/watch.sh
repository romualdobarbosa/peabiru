#!/usr/bin/env bash
# Watches a running collection on the VM without spending AI tokens.
#
#   systemd-inhibit --what=idle:sleep --why="peabiru watch" infra/watch.sh <run_id>
#
# Every WATCH_INTERVAL_S (180) it checks the VM over SSH through IAP and
# appends one line to data/watch/<run_id>.log. It exits, and so wakes the
# Claude session that started it in the background, only when there is
# something to do:
#   exit 0  the run ended normally (duration reached)
#   exit 1  the same problem in WATCH_FAILURES (2) checks in a row
# The last line printed starts with WAKE: and says why.
# Runbook of the on-call session: docs/planos/plantao-coleta.md.
set -euo pipefail

run_id=${1:?usage: infra/watch.sh <run_id>}
interval=${WATCH_INTERVAL_S:-180}
max_failures=${WATCH_FAILURES:-2}
# In 5 min. One every 30 s still catches every position: the API moves each
# bus about every 45 s. On the e2-small it stores one every 15 to 18 s.
min_snapshots=${WATCH_MIN_SNAPSHOTS:-10}
max_disk_pct=${WATCH_MAX_DISK_PCT:-85}

repo=$(cd "$(dirname "$0")/.." && pwd)
cd "$repo"
# shellcheck source=infra/lib.sh
source infra/lib.sh
load_terraform_outputs

log_dir=data/watch
mkdir -p "$log_dir"
log=$log_dir/$run_id.log

# One SSH call per check; prints key=value lines. Never prints the .env.
# Single quotes on purpose: this runs on the VM, not here.
# shellcheck disable=SC2016
remote_check='
cd /opt/peabiru
c="sudo docker compose -f compose.yaml -f compose.vm.yaml"
echo "snapshots=$($c logs --no-log-prefix --since 5m collector 2>/dev/null | grep -c "stored hr")"
echo "ended=$($c logs --no-log-prefix collector 2>/dev/null | grep -c "collection run '"$run_id"' ended after")"
echo "collector=$(sudo docker inspect -f "{{.State.Status}}" peabiru-collector-1 2>/dev/null || echo missing)"
for s in mongo redis otel-collector; do
  echo "$s=$(sudo docker inspect -f "{{.State.Status}}" peabiru-$s-1 2>/dev/null || echo missing)"
done
echo "disk_pct=$(df --output=pcent / | tail -1 | tr -dc 0-9)"
echo "errors=$($c logs --no-log-prefix --since 5m collector 2>/dev/null | grep -c ERROR)"
'

failures=0
last_problem=""
while true; do
  now=$(date '+%Y-%m-%d %H:%M:%S')
  problem=""
  if out=$(timeout 90 gcloud compute ssh "$vm_name" --project="$project" \
    --zone="$zone" --tunnel-through-iap --command="$remote_check" 2>/dev/null); then
    declare -A v=()
    while IFS='=' read -r k val; do [[ -n $k ]] && v[$k]=$val; done <<<"$out"
    summary="snapshots=${v[snapshots]:-?} collector=${v[collector]:-?} mongo=${v[mongo]:-?} redis=${v[redis]:-?} otel=${v[otel-collector]:-?} disk=${v[disk_pct]:-?}% errors=${v[errors]:-?}"
    if [[ ${v[ended]:-0} -gt 0 && ${v[collector]:-} == exited ]]; then
      echo "$now ended $summary" >>"$log"
      echo "WAKE: run $run_id ended normally. $summary"
      exit 0
    fi
    for s in mongo redis otel-collector; do
      [[ ${v[$s]:-missing} == running ]] || problem+="$s is ${v[$s]:-missing}; "
    done
    [[ ${v[collector]:-missing} == running ]] || problem+="collector is ${v[collector]:-missing}; "
    [[ ${v[snapshots]:-0} -ge $min_snapshots ]] ||
      problem+="only ${v[snapshots]:-0} snapshots in 5 min (min $min_snapshots); "
    [[ ${v[disk_pct]:-100} -le $max_disk_pct ]] || problem+="disk at ${v[disk_pct]}%; "
    unset v
  else
    summary="ssh failed"
    problem="ssh to the VM failed; "
  fi

  if [[ -z $problem ]]; then
    failures=0
    echo "$now ok $summary" >>"$log"
  else
    failures=$((failures + 1))
    last_problem=$problem
    echo "$now problem($failures/$max_failures) $problem| $summary" >>"$log"
    if [[ $failures -ge $max_failures ]]; then
      echo "WAKE: run $run_id needs attention: $last_problem| $summary"
      exit 1
    fi
  fi
  sleep "$interval"
done
