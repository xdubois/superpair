#!/bin/bash
# Shared, side-effect-free validation. No command or package name from configuration.
default_agents=codex,claude,vibe,opencode,gemini
IFS=, read -ra agent_names <<< "$default_agents"

aibox_message() {
    if [[ ${AIBOX_LANG:-en} == fr ]]; then printf '%s\n' "$2"; else printf '%s\n' "$1"; fi
}

parse_agents() {
    local csv="$1" entry name
    local -a entries
    declare -gA AGENTS=()
    [[ "$csv" == none ]] && return 0
    [[ -n "$csv" && "$csv" != *, && "${#csv}" -le 240 ]] || return 64
    IFS=, read -ra entries <<< "$csv"
    [[ "$csv" != *$'\n'* ]] || return 64
    for entry in "${entries[@]}"; do
        [[ "$entry" =~ ^([a-z]+)(=(latest|[0-9]+\.[0-9]+\.[0-9]+))?$ ]] || return 64
        name="${BASH_REMATCH[1]}"
        [[ ",$default_agents," == *",$name,"* ]] || return 64
        [[ -z "${AGENTS[$name]:-}" ]] || return 64
        AGENTS[$name]="${BASH_REMATCH[3]:-latest}"
    done
}

agent_command() {
    if [[ "$1" == gemini ]]; then echo agy; else echo "$1"; fi
}

agent_version() {
    local bin text
    bin="${2:-$HOME/.local/bin}/$(agent_command "$1")"
    [[ -x "$bin" && "$EUID" != 0 ]] || return 2
    text=$(timeout 25 "$bin" --version </dev/null 2>/dev/null) || return 1
    if [[ "$text" =~ ([0-9]+\.[0-9]+\.[0-9]+) ]]; then
        printf '%s\n' "${BASH_REMATCH[1]}"
    else
        return 1
    fi
}

desktop_version() {
    local package="$1" launcher version
    case "$package" in
        chatgpt|antigravity-app) launcher=$package.desktop ;;
        claude-desktop) launcher=com.anthropic.Claude.desktop ;;
        *) return 1 ;;
    esac
    [[ -x "/usr/bin/$package" && -s "/usr/share/applications/$launcher" ]] || return 2
    version=$(dpkg-query -W -f='${db:Status-Status} ${Version}' "$package" 2>/dev/null) || return 1
    [[ "$version" =~ ^installed\ ([0-9][a-zA-Z0-9.+:~-]*)$ ]] || return 1
    printf '%s\n' "${BASH_REMATCH[1]}"
}

if [[ "${BASH_SOURCE[0]:-$0}" == "$0" ]]; then
    set -euo pipefail
    [[ -f /etc/aibox-guest && -b /dev/vda && "$(id -un)" == superpair ]] || exit 64
    export PATH="/usr/bin:/bin:$HOME/.local/bin"
    sep=
    printf '{'
    for agent in "${agent_names[@]}" chatgpt claude-desktop antigravity-app; do
        [[ $# == 0 || "${1:-}" == "$agent" ]] || continue
        printf '%s"%s":' "$sep" "$agent"
        probe=desktop_version
        if [[ ",$default_agents," == *",$agent,"* ]]; then probe=agent_version; fi
        if version=$("$probe" "$agent"); then
            printf '"%s"' "$version"
        elif [[ $? == 2 ]]; then
            printf 'null'
        else
            # A present binary can time out or use an unfamiliar version format.
            printf 'false'
        fi
        sep=,
    done
    printf '}\n'
fi
