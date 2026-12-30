#!/bin/bash
# Always run as superpair. Registry downloads and installer hooks never need sudo.
set -euo pipefail
[[ -f /etc/aibox-guest && -b /dev/vda && "$(id -un)" == superpair && "$EUID" != 0 ]] || exit 64
source /usr/local/lib/aibox/agent-list.sh
parse_agents "$1"
catalog=/usr/local/lib/aibox/packages.json
mode=$2
[[ "$mode" == install || "$mode" == update ]] || exit 64
export PATH="/usr/bin:/bin:$HOME/.local/bin"
export NPM_CONFIG_USERCONFIG=/dev/null
cd "$HOME"
apps="$HOME/.local/share/applications"
mkdir -p "$apps" "$HOME/.local/bin"
# Stage on the destination filesystem so the final binary replacement is atomic.
cache=$(mktemp -d "$HOME/.local/.agents.XXXXXXXX")
trap 'rm -rf -- "$cache"' EXIT
npm_registry=$(jq -er '.registries.npm' "$catalog")
pypi=$(jq -er '.registries.pypi' "$catalog")
manifest=$(jq -er '.registries.antigravity.manifest' "$catalog")
downloads=$(jq -er '.registries.antigravity.downloads' "$catalog")

# Use the Linux x64 release manifest from https://antigravity.google/cli/install.sh.
# Only download the payload if the selected version changes.
agy_manifest() {
    if [[ ! -f "$cache/agy.json" ]]; then
        curl -qfsS --proto '=https' --retry 2 --max-time 30 -o "$cache/agy.json" \
            "$manifest" || return 1
    fi
    jq -er '.version' "$cache/agy.json"
}

install_agy() {
    local version="$1" package="$2" url checksum build
    [[ "$(agy_manifest)" == "$version" ]] || return 1
    url=$(jq -er '.url' "$cache/agy.json") || return 1
    checksum=$(jq -er '.sha512' "$cache/agy.json") || return 1
    build=${url#"$downloads/$version-"}
    build=${build%%/*}
    [[ "$build" =~ ^[0-9]+$ && "$url" == "$downloads/$version-$build/linux-x64/cli_linux_x64.tar.gz" &&
       "$checksum" =~ ^[0-9a-f]{128}$ ]] || return 1
    curl -qgfsS --proto '=https' --retry 2 --max-time 600 -o "$cache/agy.tar.gz" "$url" || return 1
    printf '%s  %s\n' "$checksum" "$cache/agy.tar.gz" | sha512sum -c --quiet || return 1
    tar -xOzf "$cache/agy.tar.gz" "$package" > "$cache/agy" || return 1
    chmod 0755 "$cache/agy" || return 1
    [[ "$(agent_version gemini "$cache")" == "$version" ]] || return 1
    mv -fT "$cache/agy" "$HOME/.local/bin/agy"
}

# Check the public registry first to avoid large redundant downloads.
latest_version() {
    local registry="$1" package="$2" url version
    if [[ "$registry" == antigravity ]]; then
        version=$(agy_manifest) || return 1
    else
        if [[ "$registry" == pypi ]]; then
            url="$pypi/pypi/$package/json"
        else
            url="$npm_registry/$package/latest"
        fi
        version=$(curl -qfsS --proto '=https' --retry 2 --max-time 30 "$url" |
            jq -er --arg pkg "$package" '(.info // .) | select(.name == $pkg) | .version') || return 1
    fi
    [[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || return 1
    printf '%s\n' "$version"
}

for name in "${agent_names[@]}"; do
    command_path="$HOME/.local/bin/$(agent_command "$name")"
    shortcut="$apps/ai-$name.desktop"
    if [[ ! -v "AGENTS[$name]" ]]; then
        # Deselecting an agent does not remove user tools, sessions or credentials.
        if [[ "$mode" == install && -f "$shortcut" ]] &&
            grep -Fxq "Exec=$command_path" "$shortcut"; then
            rm -f -- "$shortcut"
        fi
        continue
    fi
    if [[ "$mode" == install ]]; then printf '::superpair-agent::%s\n' "$name"; fi
    registry=$(jq -er --arg id "$name" '.agents[$id].source' "$catalog")
    package=$(jq -er --arg id "$name" '.agents[$id].package' "$catalog")
    wanted=${AGENTS[$name]}
    current=$(agent_version "$name" || true)
    if [[ "$wanted" == latest && ( "$mode" == update || -z "$current" ) ]]; then
        wanted=$(latest_version "$registry" "$package") || { aibox_message "Could not retrieve the published version of $name." "Version publiée de $name indisponible." >&2; exit 1; }
    fi
    if [[ "$wanted" != latest && "$current" != "$wanted" ]]; then
        aibox_message "Installing $name ($wanted)" "Installation de $name ($wanted)"
        if [[ "$registry" == antigravity ]]; then
            install_agy "$wanted" "$package" || {
                aibox_message "Could not install or verify Antigravity CLI ($wanted)." \
                    "Échec de l’installation ou de la vérification d’Antigravity CLI ($wanted)." >&2
                exit 1
            }
        elif [[ "$registry" == pypi ]]; then
            "$HOME/.local/bin/uv" --no-config --no-cache tool install --force \
                --default-index "$pypi/simple" --python /usr/bin/python3 "$package==$wanted"
        else
            npm install --global --prefix "$HOME/.local" --cache "$cache" --registry "$npm_registry/" \
                --no-audit --no-fund "$package@$wanted"
        fi
    fi
    actual=$(agent_version "$name") || { aibox_message "Could not determine the version of $name." "Version de $name indisponible." >&2; exit 1; }
    [[ "$wanted" == latest || "$actual" == "$wanted" ]] || {
        aibox_message "Unexpected version of $name ($actual, expected $wanted)." "Version inattendue de $name ($actual, version souhaitée $wanted)." >&2
        exit 1
    }
    echo "$name $actual"
    if [[ "$mode" == install ]]; then
        label=$name
        case "$name" in
            codex) label="Codex CLI" ;;
            claude) label="Claude Code CLI" ;;
            gemini) label="Google Antigravity CLI" ;;
        esac
        cat > "$shortcut" <<DESKTOP
[Desktop Entry]
Type=Application
Name=$label
Exec=$command_path
Icon=utilities-terminal
Path=$HOME/projects
Terminal=true
Categories=Development;
DESKTOP
    fi
done
