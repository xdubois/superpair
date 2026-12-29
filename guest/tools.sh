#!/bin/bash
# Run as the development user. Neither npm nor Python installers run as root.
set -euo pipefail
[[ -f /etc/aibox-guest && -b /dev/vda && "$(id -un)" == superpair ]] || exit 64
export PATH="$HOME/.local/bin:$PATH"
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications"
if ! systemctl --user is-active --quiet docker; then
    dockerd-rootless-setuptool.sh install
fi
docker info --format '{{json .SecurityOptions}}' | grep -q rootless
catalog=/usr/local/lib/aibox/packages.json
npm_registry=$(jq -er '.registries.npm' "$catalog")
pypi=$(jq -er '.registries.pypi' "$catalog")
pnpm_spec=$(jq -er '.tools.pnpm | .package + "@" + .version' "$catalog")
playwright_spec=$(jq -er '.tools.playwright | .package + "@" + .version' "$catalog")
uv_spec=$(jq -er '.tools.uv | .package + "==" + .version' "$catalog")
browser=$(jq -er '.tools.playwright.browser' "$catalog")
npm config set prefix "$HOME/.local"
npm install --global --no-fund --no-audit --registry "$npm_registry/" \
    --userconfig /dev/null --prefix "$HOME/.local" "$pnpm_spec" "$playwright_spec"
python3 -m venv "$HOME/.local/share/uv-bootstrap"
"$HOME/.local/share/uv-bootstrap/bin/pip" --isolated install --disable-pip-version-check \
    --index-url "$pypi/simple" "$uv_spec"
ln -sfn "$HOME/.local/share/uv-bootstrap/bin/uv" "$HOME/.local/bin/uv"
ln -sfn "$HOME/.local/share/uv-bootstrap/bin/uvx" "$HOME/.local/bin/uvx"
playwright install "$browser"
/usr/bin/python3 -I /usr/local/lib/aibox/sources.py glab
/usr/bin/python3 -I /usr/local/lib/aibox/sources.py rust
/usr/bin/python3 -I /usr/local/lib/aibox/sources.py fnm
df -h /
