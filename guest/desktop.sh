#!/bin/bash
# Ubuntu's GNOME session on Wayland, for both fresh cloud images and the Xfce pilot.
set -euo pipefail
[[ -f /etc/aibox-guest && "$EUID" == 0 && -b /dev/vda ]] || exit 64
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l
if systemctl is-active --quiet lightdm; then
    while read -r session _; do
        [[ -n "$session" ]] || continue
        if [[ $(loginctl show-session "$session" -p Class --value) == user* &&
              $(loginctl show-session "$session" -p Type --value) =~ ^(x11|wayland)$ ]]; then
            if [[ ${AIBOX_LANG:-en} == fr ]]; then
                echo 'Fermer la session graphique avant de remplacer LightDM par GDM.' >&2
            else
                echo 'Sign out of the desktop session before replacing LightDM with GDM.' >&2
            fi
            exit 1
        fi
    done < <(loginctl list-sessions --no-legend --no-pager)
fi
echo 'gdm3 shared/default-x-display-manager select gdm3' | debconf-set-selections
# Select the desktop recommendations explicitly. The Ubuntu Firefox transitional
# package would pull a second browser alongside the Mozilla Debian package.
apt-get -y -o Acquire::Retries=3 -o DPkg::Lock::Timeout=180 --no-install-recommends install \
    ubuntu-desktop-minimal gdm3 ubuntu-session gsettings-ubuntu-schemas gnome-shell-ubuntu-extensions \
    gnome-keyring libpam-gnome-keyring gnome-text-editor gnome-calculator gnome-disk-utility \
    yaru-theme-gnome-shell yaru-theme-gtk yaru-theme-icon yaru-theme-sound ubuntu-wallpapers \
    rtkit loupe papers gnome-logs file-roller gvfs-backends desktop-file-utils \
    gir1.2-dbusmenu-glib-0.4 libayatana-appindicator3-1 \
    ptyxis xwayland xdg-desktop-portal-gnome xdg-desktop-portal-gtk spice-vdagent \
    language-pack-fr language-pack-gnome-fr fonts-ubuntu fonts-noto-color-emoji \
    libgl1-mesa-dri libegl-mesa0 libgles2 libgbm1 mesa-utils mesa-vulkan-drivers
test -e /usr/share/wayland-sessions/ubuntu.desktop
# The development account needs the unprivileged render node for SSH/EGL tests.
# Access to the primary DRM node is granted by logind to the active local session.
usermod -aG render dev
locale-gen fr_CH.UTF-8
update-locale LANG=fr_CH.UTF-8
sed -i -e 's/^XKBLAYOUT=.*/XKBLAYOUT="ch"/' -e 's/^XKBVARIANT=.*/XKBVARIANT="fr"/' /etc/default/keyboard
# Session defaults (not locks). Retain any explicit user override.
install -d /etc/dconf/db/aibox.d /etc/dconf/profile
if [[ ! -f /etc/dconf/profile/user ]]; then
    echo 'user-db:user' > /etc/dconf/profile/user
fi
grep -qxF 'system-db:aibox' /etc/dconf/profile/user || echo 'system-db:aibox' >> /etc/dconf/profile/user
cat > /etc/dconf/db/aibox.d/00-keyboard <<'KEYBOARD'
[org/gnome/desktop/input-sources]
sources=[('xkb', 'ch+fr')]

[org/gnome/shell]
favorite-apps=['firefox.desktop', 'org.gnome.Nautilus.desktop', 'org.gnome.Ptyxis.desktop', 'code.desktop', 'org.gnome.Settings.desktop']
KEYBOARD
dconf update
# Clear the old session selection through AccountsService, preserving profiles
# and all files in /home/dev. Previous Xfce packages remain available for rollback.
if systemctl is-active --quiet lightdm; then
    systemctl stop lightdm.service
fi
if [[ -e /usr/lib/systemd/system/lightdm.service ]]; then
    systemctl disable lightdm.service
fi
user_path="/org/freedesktop/Accounts/User$(id -u dev)"
busctl call org.freedesktop.Accounts /org/freedesktop/Accounts org.freedesktop.Accounts FindUserByName s dev >/dev/null
busctl call org.freedesktop.Accounts "$user_path" org.freedesktop.Accounts.User SetSession s ubuntu
busctl call org.freedesktop.Accounts "$user_path" org.freedesktop.Accounts.User SetSessionType s wayland
echo /usr/sbin/gdm3 >/etc/X11/default-display-manager
systemctl enable --force gdm.service
systemctl set-default graphical.target
systemctl start gdm.service
systemctl is-active gdm.service
apt-get clean
