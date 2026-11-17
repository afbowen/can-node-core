#!/usr/bin/env bash
set -euo pipefail
channel=${1:-can0}
sudo -n ip link set dev "$channel" down
sudo -n ip link set dev "$channel" type can bitrate 500000 restart-ms 0
sudo -n ip link set dev "$channel" up
ip -details -statistics link show dev "$channel"
