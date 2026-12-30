#!/bin/bash
# Runs ONLY in the Ubuntu guest, as ops via sudo.
set -euo pipefail
[[ -f /etc/aibox-guest && "$EUID" == 0 && -b /dev/vda ]] || exit 64
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l
# Bootstrap from Ubuntu even if a previously installed vendor key has expired.
python3 -I /usr/local/lib/aibox/sources.py system
cat >/etc/ssh/sshd_config.d/00-ai-workspace.conf <<'SSHD'
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
AllowAgentForwarding no
X11Forwarding no
AllowUsers superpair ops
SSHD
sshd -t
systemctl reload ssh
if [[ ! -e /home/superpair/projects && ! -L /home/superpair/projects ]]; then
    runuser -u superpair -- mkdir -m 700 /home/superpair/projects
fi
loginctl enable-linger superpair
cat >/etc/apt/apt.conf.d/51aibox-security <<'SECURITY'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
Unattended-Upgrade::Automatic-Reboot "false";
SECURITY
systemctl enable --now apt-daily.timer apt-daily-upgrade.timer
apt-get clean
