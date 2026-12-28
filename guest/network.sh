#!/bin/bash
# Ubuntu Desktop may install /usr/lib/netplan/00-network-manager-all.yaml
# even without NetworkManager. Keep cloud-init's static address on networkd.
set -euo pipefail
[[ -f /etc/aibox-guest && "$EUID" == 0 && -b /dev/vda ]] || exit 64
test -f /etc/netplan/50-cloud-init.yaml
install -o root -g root -m 0600 /dev/null /etc/netplan/99-aibox.yaml
cat > /etc/netplan/99-aibox.yaml <<'NETPLAN'
network:
  version: 2
  renderer: networkd
NETPLAN
systemctl enable systemd-networkd.service
netplan generate
grep -q '^Address=192\.168\.' /run/systemd/network/10-netplan-uplink.network
