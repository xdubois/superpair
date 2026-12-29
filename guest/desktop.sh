#!/bin/bash
# Ubuntu GNOME on Wayland.
set -euo pipefail
[[ -f /etc/aibox-guest && "$EUID" == 0 && -b /dev/vda ]] || exit 64
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l
echo 'gdm3 shared/default-x-display-manager select gdm3' | debconf-set-selections
# Select the desktop recommendations explicitly. The Ubuntu Firefox transitional
# package would pull a second browser alongside the Mozilla Debian package.
python3 -I /usr/local/lib/aibox/sources.py desktop
test -e /usr/share/wayland-sessions/ubuntu.desktop
# The virtio port already existed when APT installed the udev activation rule.
# Provide the socket before the first GNOME session starts its per-user agent.
systemctl start spice-vdagentd.socket
# SSH and lingering started the user manager before the keyring was installed.
# Let PAM unlock the login keyring on the very first graphical sign-in.
systemctl --user --machine=superpair@.host daemon-reload
systemctl --user --machine=superpair@.host start gnome-keyring-daemon.socket
editor=com.microsoft.VSCode.desktop
if [[ ! -s /usr/share/applications/$editor ]]; then editor=code.desktop; fi
test -s "/usr/share/applications/$editor"
# The development account needs the unprivileged render node for SSH/EGL tests.
# Access to the primary DRM node is granted by logind to the active local session.
usermod -aG render superpair
locale-gen fr_CH.UTF-8
update-locale LANG=fr_CH.UTF-8
sed -i -e 's/^XKBLAYOUT=.*/XKBLAYOUT="ch"/' -e 's/^XKBVARIANT=.*/XKBVARIANT="fr"/' /etc/default/keyboard
# Session defaults (not locks). Retain any explicit user override.
install -d /etc/dconf/db/aibox.d /etc/dconf/profile
if [[ ! -f /etc/dconf/profile/user ]]; then
    echo 'user-db:user' > /etc/dconf/profile/user
fi
grep -qxF 'system-db:aibox' /etc/dconf/profile/user || echo 'system-db:aibox' >> /etc/dconf/profile/user
cat > /etc/dconf/db/aibox.d/00-keyboard <<KEYBOARD
[org/gnome/desktop/input-sources]
sources=[('xkb', 'ch+fr')]

[org/gnome/shell]
favorite-apps=['firefox.desktop', 'org.gnome.Nautilus.desktop', 'org.gnome.Ptyxis.desktop', '$editor', 'org.gnome.Settings.desktop']
KEYBOARD
dconf update
user_path="/org/freedesktop/Accounts/User$(id -u superpair)"
busctl call org.freedesktop.Accounts /org/freedesktop/Accounts org.freedesktop.Accounts FindUserByName s superpair >/dev/null
busctl call org.freedesktop.Accounts "$user_path" org.freedesktop.Accounts.User SetSession s ubuntu
busctl call org.freedesktop.Accounts "$user_path" org.freedesktop.Accounts.User SetSessionType s wayland
echo /usr/sbin/gdm3 >/etc/X11/default-display-manager
systemctl enable --force gdm.service
systemctl set-default graphical.target
systemctl start gdm.service
systemctl is-active gdm.service
apt-get clean
