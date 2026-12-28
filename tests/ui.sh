#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/.."
export XDG_RUNTIME_DIR
XDG_RUNTIME_DIR=$(mktemp -d)
export GDK_BACKEND=broadway BROADWAY_DISPLAY=:16 GSK_RENDERER=cairo GSETTINGS_BACKEND=memory GTK_A11Y=none
gtk4-broadwayd --unixsocket="$XDG_RUNTIME_DIR/http" :16 &
server=$!
trap 'kill "$server" 2>/dev/null || true; rm -rf -- "$XDG_RUNTIME_DIR"' EXIT
sleep 0.4
export XDG_CONFIG_HOME="$XDG_RUNTIME_DIR/config" HOME="$XDG_RUNTIME_DIR" GIO_USE_VFS=local DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/no-bus"
export LC_ALL=C.UTF-8 XDG_CACHE_HOME="$XDG_RUNTIME_DIR/cache"
LANGUAGE=en /usr/bin/python3 tests/ui_smoke.py
LANGUAGE=fr_CH:fr AI_UI_CAPTURE="${AI_UI_CAPTURE_FR:-}" /usr/bin/python3 tests/ui_smoke.py
