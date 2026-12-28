#!/bin/bash
# Run as the development user. Neither npm nor Python installers run as root.
set -euo pipefail
[[ -f /etc/aibox-guest && -b /dev/vda && "$(id -un)" == dev ]] || exit 64
export PATH="$HOME/.local/bin:$PATH"
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications"
if ! systemctl --user is-active --quiet docker; then
    dockerd-rootless-setuptool.sh install
fi
docker info --format '{{json .SecurityOptions}}' | grep -q rootless
npm config set prefix "$HOME/.local"
npm install --global --no-fund --no-audit pnpm@12.31.0 @playwright/test@1.66.1
python3 -m venv "$HOME/.local/share/uv-bootstrap"
"$HOME/.local/share/uv-bootstrap/bin/pip" install --disable-pip-version-check uv==0.14.0
ln -sfn "$HOME/.local/share/uv-bootstrap/bin/uv" "$HOME/.local/bin/uv"
ln -sfn "$HOME/.local/share/uv-bootstrap/bin/uvx" "$HOME/.local/bin/uvx"
playwright install chromium
df -h /
