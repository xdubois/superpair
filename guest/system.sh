#!/bin/bash
# Runs ONLY in the Ubuntu guest, as ops via sudo.
set -euo pipefail
[[ "$(hostname -s)" == ai-workspace && "$EUID" == 0 && -e /dev/vda ]] || exit 64
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a
apt() { apt-get -o Acquire::Retries=3 -o DPkg::Lock::Timeout=180 -o APT::Update::Error-Mode=any "$@"; }
apt update
apt -y --with-new-pkgs --no-install-recommends upgrade
apt install -y --no-install-recommends \
  xubuntu-desktop-minimal xfce4-terminal xfce4-notifyd dbus-x11 dbus-user-session \
  lightdm-gtk-greeter spice-vdagent policykit-1-gnome gnome-keyring libpam-gnome-keyring \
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
install -d /etc/lightdm/lightdm.conf.d
cat >/etc/lightdm/lightdm.conf.d/90-ai-workspace.conf <<'LIGHTDM'
[Seat:*]
user-session=xubuntu
allow-guest=false
LIGHTDM
test -e /usr/share/xsessions/xubuntu.desktop
install -d -o dev -g dev -m 700 /home/dev/projects
loginctl enable-linger dev
systemctl set-default graphical.target
systemctl enable --now lightdm
apt clean
