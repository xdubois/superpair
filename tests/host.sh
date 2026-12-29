#!/usr/bin/env bash
# Only inside a disposable Debian-family container, after installing the package.
set -euo pipefail
cd "$(dirname "$0")/.."
export HOME
HOME=$(mktemp -d)
trap 'rm -rf -- "$HOME"' EXIT
export LC_ALL=C.UTF-8 XDG_CONFIG_HOME="$HOME/config"
echo "Host CPU vendor $(awk '/^vendor_id/ {print $3; exit}' /proc/cpuinfo)"
test "$(dpkg --print-architecture)" = amd64
test "$(dpkg-query -W -f='${Architecture}' superpair)" = amd64
spair --version
test "$(spair --version)" = "$(superpair --version)"
spair -m studio init --agents none --no-3d
LANGUAGE=en spair -m studio config validate | grep -Fx 'Valid configuration'
LANGUAGE=fr spair -m studio config validate | grep -Fx 'Configuration valide'
test -r /usr/lib/superpair/packaging/ubuntu-cloudimage-keyring.gpg
command -v x-terminal-emulator
test -x /usr/lib/qemu/virtiofsd || test -x /usr/libexec/virtiofsd
qemu-system-x86_64 -display help | grep -w egl-headless
# Some versions exit with 1 after printing the supported SPICE options.
spice=$(qemu-system-x86_64 -spice help 2>&1 || true)
grep -w port <<< "$spice"
PYTHONPATH=/usr/lib/superpair/src /usr/bin/python3 -B - <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory
from ai_workspace import config, provision
from ai_workspace.diagnostics import TOOLS
from shutil import which
missing = [item for item in TOOLS if not which(item)]
assert not missing, missing
with TemporaryDirectory() as tmp:
    for node in (None, "/dev/dri/renderD128"):
        provision.templates(Path(tmp), config.from_template(), node)
PY
./tests/ui.sh
