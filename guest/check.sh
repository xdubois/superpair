#!/bin/bash
set -euo pipefail
[[ "$(hostname -s)" == ai-workspace && "$(id -un)" == dev ]]
[[ -z "${SSH_AUTH_SOCK:-}" && -d ~/projects ]]
if sudo -n true 2>/dev/null; then echo "dev dispose de sudo sans mot de passe" >&2; exit 1; fi
# SSH often becomes reachable several seconds before the user daemon.
for attempt in {1..45}; do
    if systemctl is-active --quiet lightdm && systemctl --user is-active --quiet docker &&
            docker info >/dev/null 2>&1; then break; fi
    sleep 1
done
systemctl is-active --quiet lightdm
systemctl --user is-active --quiet docker
docker info --format '{{json .SecurityOptions}}' | grep -q rootless
echo 'LightDM, session dev et Docker rootless OK'
for cmd in git gh python3 uv node npm pnpm tmux docker firefox code codex claude vibe opencode playwright; do
    printf '%-14s' "$cmd"
    if [[ $cmd == tmux ]]; then tmux -V; else timeout 30 "$cmd" --version | sed -n '1p'; fi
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
NODE_PATH="$(npm root -g)" node <<'JS'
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
