#!/bin/bash
# Run as the development user. Neither npm nor Python installers run as root.
set -euo pipefail
[[ "$(hostname -s)" == ai-workspace && "$(id -un)" == dev ]] || exit 64
export PATH="$HOME/.local/bin:$PATH"
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications"
if ! systemctl --user is-active --quiet docker; then
    dockerd-rootless-setuptool.sh install
fi
docker info --format '{{json .SecurityOptions}}' | grep -q rootless
npm config set prefix "$HOME/.local"
npm install --global --no-fund --no-audit @openai/codex@0.180.0 @anthropic-ai/claude-code@2.1.358 \
  @opencode/cli@2.6.7 pnpm@12.31.0 @playwright/test@1.66.1
python3 -m venv "$HOME/.local/share/uv-bootstrap"
"$HOME/.local/share/uv-bootstrap/bin/pip" install --disable-pip-version-check uv==0.14.0
ln -sfn "$HOME/.local/share/uv-bootstrap/bin/uv" "$HOME/.local/bin/uv"
ln -sfn "$HOME/.local/share/uv-bootstrap/bin/uvx" "$HOME/.local/bin/uvx"
uv tool install --force --python /usr/bin/python3 mistral-vibe==3.2.9
playwright install chromium
for agent in codex claude vibe opencode; do
    cat > "$HOME/.local/share/applications/ai-$agent.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=$agent
Exec=$HOME/.local/bin/$agent
Icon=utilities-terminal
Path=$HOME/projects
Terminal=true
Categories=Development;
DESKTOP
done
df -h /
