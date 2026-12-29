#!/bin/bash
set -euo pipefail
[[ -f /etc/aibox-guest && -b /dev/vda && "$(id -un)" == superpair ]] || exit 64
# Ubuntu's default .bashrc returns early for remote commands.
hook='source /usr/local/lib/aibox/bashrc.sh'
if ! grep -Fxq "$hook" "$HOME/.bashrc"; then
    rc=$(mktemp "$HOME/.bashrc.XXXXXX")
    printf '%s\n' "$hook" >"$rc"
    cat "$HOME/.bashrc" >>"$rc"
    mv "$rc" "$HOME/.bashrc"
fi
