#!/bin/bash
set -euo pipefail
[[ "$(hostname -s)" == ai-workspace && "$EUID" == 0 && -e /dev/vda ]] || exit 64
# Mirror the workstation's Swiss French keyboard at the greeter and in Xfce.
sed -i -e 's/^XKBLAYOUT=.*/XKBLAYOUT="ch"/' -e 's/^XKBVARIANT=.*/XKBVARIANT="fr"/' /etc/default/keyboard
install -d /etc/X11/xorg.conf.d
cat >/etc/X11/xorg.conf.d/80-workspace-keyboard.conf <<'XKB'
Section "InputClass"
    Identifier "Swiss French"
    MatchIsKeyboard "on"
    Option "XkbLayout" "ch"
    Option "XkbVariant" "fr"
EndSection
XKB
# Default locale and language packs also apply to the LightDM greeter after reboot.
DEBIAN_FRONTEND=noninteractive apt-get -y -o DPkg::Lock::Timeout=180 --no-install-recommends install language-pack-fr language-pack-gnome-fr
locale-gen fr_CH.UTF-8
update-locale LANG=fr_CH.UTF-8
