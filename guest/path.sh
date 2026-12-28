#!/bin/bash
set -euo pipefail
[[ -f /etc/aibox-guest && -b /dev/vda && "$(id -un)" == dev ]] || exit 64
# Login shells read .profile. SSH commands instead stop early in .bashrc.
if ! grep -Fq '# AI Workspace CLI' ~/.bashrc; then
    rc=$(mktemp "$HOME/.bashrc.XXXXXX")
    cat >"$rc" <<'BASHRC'
# AI Workspace CLI
case ":$PATH:" in
    *":$HOME/.local/bin:"*) ;;
    *) export PATH="$HOME/.local/bin:$PATH" ;;
esac
BASHRC
    cat ~/.bashrc >> "$rc"
    mv "$rc" ~/.bashrc
fi
