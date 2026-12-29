#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/.."
export XDG_RUNTIME_DIR
XDG_RUNTIME_DIR=$(mktemp -d)
export GSK_RENDERER=cairo GSETTINGS_BACKEND=memory GTK_A11Y=none
if command -v gtk4-broadwayd >/dev/null; then
    export GDK_BACKEND=broadway BROADWAY_DISPLAY=:16
    gtk4-broadwayd --unixsocket="$XDG_RUNTIME_DIR/http" :16 &
    server=$!
    trap 'kill "$server" 2>/dev/null || true; rm -rf -- "$XDG_RUNTIME_DIR"' EXIT
    sleep 0.4
else
    # Some builds of GTK 4.6 ship without Broadway.
    export GDK_BACKEND=x11
    trap 'rm -rf -- "$XDG_RUNTIME_DIR"' EXIT
    runner=(xvfb-run -a)
fi
export XDG_CONFIG_HOME="$XDG_RUNTIME_DIR/config" HOME="$XDG_RUNTIME_DIR" GIO_USE_VFS=local DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/no-bus"
export LC_ALL=C.UTF-8 XDG_CACHE_HOME="$XDG_RUNTIME_DIR/cache"
LANGUAGE=en "${runner[@]}" /usr/bin/python3 tests/ui_smoke.py
LANGUAGE=fr_CH:fr AI_UI_CAPTURE="${AI_UI_CAPTURE_FR:-}" "${runner[@]}" /usr/bin/python3 tests/ui_smoke.py
