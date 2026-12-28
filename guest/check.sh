#!/bin/bash
set -euo pipefail
[[ -f /etc/aibox-guest && -b /dev/vda && "$(id -un)" == dev ]]
[[ -z "${SSH_AUTH_SOCK:-}" && -d ~/projects ]]
check_message() {
    if [[ ${AIBOX_LANG:-en} == fr ]]; then printf '%s\n' "$2"; else printf '%s\n' "$1"; fi
}
access=standard
if sudo -kn /usr/bin/true 2>/dev/null; then access=sudo; fi
if [[ "$access" != "${2-standard}" ]]; then
    check_message "Unexpected sudo access for dev. Check the VM's administrator settings." \
        "Les droits sudo de dev diffèrent du réglage d’administration de la VM." >&2
    exit 1
fi
# SSH often becomes reachable several seconds before the user daemon.
for attempt in {1..45}; do
    if systemctl is-active --quiet gdm && systemctl --user is-active --quiet docker &&
            docker info >/dev/null 2>&1; then break; fi
    sleep 1
done
systemctl is-active --quiet gdm
systemctl --user is-active --quiet docker
docker info --format '{{json .SecurityOptions}}' | grep -q rootless
test -e /usr/share/wayland-sessions/ubuntu.desktop
test -e /run/systemd/network/10-netplan-uplink.network || {
    check_message 'Static IP missing in networkd. Run aibox setup before rebooting.' 'IP statique absente de networkd. Relancer aibox setup avant le prochain démarrage.' >&2
    exit 1
}
check_message 'GNOME, GDM, static IP and rootless Docker OK' 'GNOME, GDM, IP statique et Docker rootless OK'
source /usr/local/lib/aibox/agent-list.sh
parse_agents "${1-$default_agents}"
for name in "${!AGENTS[@]}"; do
    actual=$(agent_version "$name")
    [[ "${AGENTS[$name]}" == latest || "$actual" == "${AGENTS[$name]}" ]]
    echo "$name $actual"
done
for app in "${@:3}"; do
    if ! declare -F desktop_version >/dev/null || ! version=$(desktop_version "$app"); then
        check_message "Check $app and its launcher. Run aibox agents sync." \
            "Vérifiez $app et son lanceur. Exécutez aibox agents sync." >&2
        exit 1
    fi
    echo "$app $version"
done
for cmd in git gh glab python3 uv php composer rustc cargo fnm node npm pnpm tmux docker firefox code playwright; do
    if ! command -v "$cmd" >/dev/null; then
        check_message "$cmd is missing. Run aibox setup on the host." \
            "$cmd est introuvable. Exécutez aibox setup sur l’hôte." >&2
        exit 1
    fi
    printf '%-14s' "$cmd"
    case "$cmd" in
        tmux) tmux -V ;;
        composer) timeout 30 composer --no-plugins --no-scripts --version 2>&1 | sed -n '1p' ;;
        *) timeout 30 "$cmd" --version | sed -n '1p' ;;
    esac
done
docker compose version
profile=$(mktemp -d)
trap 'rm -rf -- "$profile"' EXIT
timeout 35 firefox --headless --no-remote --profile "$profile" --screenshot "$profile/page.png" \
    'data:text/html,<h1>AI%20Workspace</h1>' 2>"$profile/firefox.log" || { cat "$profile/firefox.log"; exit 1; }
test -s "$profile/page.png"
if grep -q 'CanCreateUserNamespace.*EPERM' "$profile/firefox.log"; then
    cat "$profile/firefox.log" >&2
    exit 1
fi
echo 'Firefox OK'
NODE_PATH="$HOME/.local/lib/node_modules" node <<'JS'
const { chromium } = require('@playwright/test');
(async () => {
    const browser = await chromium.launch();
    try {
        const page = await browser.newPage();
        await page.setContent('<button onclick="this.textContent=42">Test</button>');
        await page.click('button', {timeout: 3000});
        if (await page.textContent('button') !== '42') throw Error('DOM');
        console.log('Chromium + Playwright OK');
    } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exit(1); });
JS
df -h /
