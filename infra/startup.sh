#!/usr/bin/env bash
# Startup script of the collection VM. Compute Engine runs it as root on every
# boot, so each step checks before acting. It prepares the machine only: the
# first start of the collection is done by infra/deploy.sh, which copies the
# files to /opt/peabiru and writes run.env.
set -euo pipefail

APP_DIR=/opt/peabiru
UNIT=/etc/systemd/system/peabiru-collect.service

# Docker Engine and the Compose plugin from Docker's own Debian repository;
# Debian's docker.io package has no `docker compose` v2 plugin.
if ! command -v docker >/dev/null 2>&1 || ! docker compose version >/dev/null 2>&1; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update
  apt-get install -y ca-certificates curl
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  # shellcheck disable=SC1091 # only exists on the VM
  codename=$(. /etc/os-release && echo "$VERSION_CODENAME")
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian ${codename} stable" \
    >/etc/apt/sources.list.d/docker.list
  apt-get update
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
systemctl enable --now docker

# The e2-micro has 1 GB of memory; 2 GB of swap keeps MongoDB, Redis, the
# OTel Collector and the collector from being OOM-killed (ADR 0019).
if [ ! -f /swapfile ]; then
  fallocate -l 2G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile
fi
if ! grep -q '^/swapfile ' /etc/fstab; then
  echo '/swapfile none swap sw 0 0' >>/etc/fstab
fi
if ! grep -qx /swapfile < <(swapon --show=NAME --noheadings); then
  swapon /swapfile
fi

mkdir -p "$APP_DIR"

# Brings the collection back after a reboot. --resume in the collector keeps
# the same run and counts the duration from its first snapshot. Without
# run.env (before deploy.sh) the unit is skipped, so a fresh VM starts nothing.
cat >"$UNIT" <<'UNIT_EOF'
[Unit]
Description=Peabiru collection (docker compose, profile collect)
After=docker.service network-online.target
Requires=docker.service
Wants=network-online.target
ConditionPathExists=/opt/peabiru/run.env

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory=/opt/peabiru
EnvironmentFile=/opt/peabiru/run.env
ExecStart=/usr/bin/docker compose -f compose.yaml -f compose.vm.yaml --profile collect up -d --no-build

[Install]
WantedBy=multi-user.target
UNIT_EOF

systemctl daemon-reload
systemctl enable peabiru-collect.service
