#!/bin/bash
# Always run as dev. Registry downloads and installer hooks never need sudo.
set -euo pipefail
[[ -f /etc/aibox-guest && -b /dev/vda && "$(id -un)" == dev && "$EUID" != 0 ]] || exit 64
source /usr/local/lib/aibox/agent-list.sh
parse_agents "$1"
mode=$2
[[ "$mode" == install || "$mode" == update ]] || exit 64
export PATH="/usr/bin:/bin:$HOME/.local/bin"
export NPM_CONFIG_USERCONFIG=/dev/null
cd "$HOME"
apps="$HOME/.local/share/applications"
mkdir -p "$apps" "$HOME/.local/bin"
cache=$(mktemp -d)
trap 'rm -rf -- "$cache"' EXIT
declare -A packages=([codex]=@openai/codex [claude]=@anthropic-ai/claude-code [opencode]=@opencode/cli)

# Check the public registry first. Reinstalling all four native binaries at
# every timer tick would consume hundreds of MiB even when nothing changed.
latest_version() {
    local url version
    if [[ "$1" == vibe ]]; then
        url=https://pypi.org/pypi/mistral-vibe/json
    else
        url="https://registry.npmjs.org/${packages[$1]}/latest"
    fi
    version=$(curl -qfsSL --proto '=https' --retry 2 --max-time 30 "$url" |
        jq -er '.version // .info.version') || return 1
    [[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || return 1
    printf '%s\n' "$version"
}

for name in codex claude vibe opencode; do
    shortcut="$apps/ai-$name.desktop"
    if [[ ! -v "AGENTS[$name]" ]]; then
        # Deselecting an agent does not remove user tools, sessions or credentials.
        if [[ "$mode" == install && -f "$shortcut" ]] &&
            grep -Fxq "Exec=$HOME/.local/bin/$name" "$shortcut"; then
            rm -f -- "$shortcut"
        fi
        continue
    fi
    wanted=${AGENTS[$name]}
    current=$(agent_version "$name" || true)
    if [[ "$wanted" == latest && ( "$mode" == update || -z "$current" ) ]]; then
        wanted=$(latest_version "$name") || { aibox_message "Could not retrieve the published version of $name." "Version publiée de $name indisponible." >&2; exit 1; }
    fi
    if [[ "$wanted" != latest && "$current" != "$wanted" ]]; then
        aibox_message "Installing $name ($wanted)" "Installation de $name ($wanted)"
        if [[ "$name" == vibe ]]; then
            "$HOME/.local/bin/uv" --no-config --no-cache tool install --force \
                --default-index https://pypi.org/simple --python /usr/bin/python3 "mistral-vibe==$wanted"
        else
            npm install --global --prefix "$HOME/.local" --cache "$cache" --registry https://registry.npmjs.org/ \
                --no-audit --no-fund "${packages[$name]}@$wanted"
        fi
    fi
    actual=$(agent_version "$name") || { aibox_message "Could not determine the version of $name." "Version de $name indisponible." >&2; exit 1; }
    [[ "$wanted" == latest || "$actual" == "$wanted" ]] || {
        aibox_message "Unexpected version of $name ($actual, expected $wanted)." "Version inattendue de $name ($actual, version souhaitée $wanted)." >&2
        exit 1
    }
    echo "$name $actual"
    if [[ "$mode" == install ]]; then
        cat > "$shortcut" <<DESKTOP
[Desktop Entry]
Type=Application
Name=$name
Exec=$HOME/.local/bin/$name
Icon=utilities-terminal
Path=$HOME/projects
Terminal=true
Categories=Development;
DESKTOP
    fi
done
