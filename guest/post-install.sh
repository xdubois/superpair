#!/bin/bash
# Root-owned entry point deployed by the host. The allowlist and schedule live
# outside the user's home. Run package-manager hooks for CLI tools only as superpair.
set -euo pipefail
[[ -f /etc/aibox-guest && -b /dev/vda && "$EUID" == 0 ]] || exit 64
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
lib=/usr/local/lib/aibox
for path in "$lib" "$lib"/{post-install,agent-list,agents}.sh "$lib/sources.py" "$lib/packages.json"; do
    [[ ! -L "$path" && "$(stat -c %u "$path")" == 0 && $(stat -c %a "$path") != *[2367]? &&
       $(stat -c %a "$path") != *[2367] ]] || {
        if [[ ${AIBOX_LANG:-en} == fr ]]; then
            echo "Permissions dangereuses sur $path" >&2
        else
            echo "Unsafe permissions on $path" >&2
        fi
        exit 1
    }
done
source "$lib/agent-list.sh"
exec 9>/run/aibox-update.lock
flock -w 240 9
csv=${1-$default_agents}
frequency=${2-weekly}
mode=${3-install}
if [[ "$mode" == scheduled ]]; then
    csv=$(cat /etc/aibox-agents)
fi
parse_agents "$csv"
[[ "$frequency" == off || "$frequency" == daily || "$frequency" == weekly ]] || exit 64
[[ "$mode" == install || "$mode" == update || "$mode" == scheduled ]] || exit 64

as_dev() {
    runuser -u superpair -- /usr/bin/env -i HOME=/home/superpair USER=superpair LOGNAME=superpair LANG=C.UTF-8 \
        AIBOX_LANG="${AIBOX_LANG:-en}" PATH=/usr/bin:/bin "$@" 9>&-
}

status=0
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l
if [[ "$mode" == scheduled ]]; then
    apt() { apt-get -o Acquire::Retries=3 -o DPkg::Lock::Timeout=300 -o APT::Update::Error-Mode=any "$@"; }
    apt update
    apt -y --no-remove --with-new-pkgs --no-install-recommends \
        -o Dpkg::Options::=--force-confold upgrade
    apt clean
    as_dev /usr/bin/python3 -I "$lib/sources.py" update-glab || status=$?
    as_dev /usr/bin/python3 -I "$lib/sources.py" update-rust || status=$?
    mode=update
else
    # Scheduled APT upgrades already cover the desktop apps. Only explicit
    # selections can enable a new publisher or install a missing application.
    if [[ "$mode" == install || $# -gt 3 ]]; then
        /usr/bin/python3 -I "$lib/sources.py" "$mode-desktop-apps" "${@:4}"
    fi
fi

if [[ "$mode" == install || "$csv" != none ]]; then
    as_dev /usr/bin/bash "$lib/agents.sh" "$csv" "$mode"
fi
if [[ "$mode" == update ]]; then exit "$status"; fi

# Applying a new selection is distinct from a manual, one-off agent upgrade.
printf '%s\n' "$csv" > /etc/aibox-agents
cat > /etc/systemd/system/aibox-update.service <<'SERVICE'
[Unit]
Description=SuperPair automatic updates
Wants=network-online.target
After=network-online.target apt-daily-upgrade.service
ConditionPathExists=/etc/aibox-guest

[Service]
Type=oneshot
ExecStart=/usr/bin/bash /usr/local/lib/aibox/post-install.sh none off scheduled
Nice=10
IOSchedulingClass=idle
SERVICE

# Always leave Ubuntu's security update mechanism independent of the app timer.
if [[ "$frequency" == off ]]; then
    if [[ -e /etc/systemd/system/aibox-update.timer ]]; then
        systemctl disable --now aibox-update.timer
    fi
    systemctl daemon-reload
else
    cat > /etc/systemd/system/aibox-update.timer <<TIMER
[Unit]
Description=SuperPair automatic updates

[Timer]
OnCalendar=$frequency
Persistent=true
RandomizedDelaySec=30min

[Install]
WantedBy=timers.target
TIMER
    systemctl daemon-reload
    systemctl enable aibox-update.timer
    systemctl restart aibox-update.timer
fi
case $frequency in
    off)    aibox_message "Automatic updates disabled" "Mises à jour automatiques désactivées" ;;
    daily)  aibox_message "Daily updates enabled" "Mises à jour quotidiennes activées" ;;
    weekly) aibox_message "Weekly updates enabled" "Mises à jour hebdomadaires activées" ;;
esac
