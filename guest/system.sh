#!/bin/bash
# Runs ONLY in the Ubuntu guest, as ops via sudo.
set -euo pipefail
[[ -f /etc/aibox-guest && "$EUID" == 0 && -b /dev/vda ]] || exit 64
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l
apt() { apt-get -o Acquire::Retries=3 -o DPkg::Lock::Timeout=180 -o APT::Update::Error-Mode=any "$@"; }
apt update
apt -y --with-new-pkgs --no-install-recommends upgrade
apt install -y --no-install-recommends \
  unattended-upgrades dbus-user-session \
  fonts-noto-color-emoji fonts-liberation fonts-dejavu-core xdg-utils xauth \
  git gh openssh-client openssh-server tmux curl wget ca-certificates gnupg \
  build-essential python3-venv python3-pip nodejs npm jq ripgrep unzip zip \
  uidmap slirp4netns fuse-overlayfs iptables libnss3 libnspr4 libatk-bridge2.0-0t64 \
  libxkbcommon0 libasound2t64 libgbm1 libxcomposite1 libxdamage1 libxrandr2 libxfixes3
cat >/etc/ssh/sshd_config.d/00-ai-workspace.conf <<'SSHD'
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
AllowAgentForwarding no
X11Forwarding no
AllowUsers dev ops
SSHD
sshd -t
systemctl reload ssh
install -d -o dev -g dev -m 700 /home/dev/projects
loginctl enable-linger dev
cat >/etc/apt/apt.conf.d/51aibox-security <<'SECURITY'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
Unattended-Upgrade::Automatic-Reboot "false";
SECURITY
systemctl enable --now apt-daily.timer apt-daily-upgrade.timer
apt clean
