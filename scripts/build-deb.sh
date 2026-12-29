#!/usr/bin/env bash
# Rootless build for Debian-based amd64 systems. No maintainer scripts or VM state.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 022
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
stage="$tmp/package"
app="$stage/usr/lib/superpair"

install -Dm644 packaging/control "$stage/DEBIAN/control"
install -Dm644 packaging/control "$app/packaging/control"
install -Dm644 packaging/ubuntu-cloudimage-keyring.gpg "$app/packaging/ubuntu-cloudimage-keyring.gpg"
install -Dm644 README.md "$stage/usr/share/doc/superpair/README.md"
install -Dm644 GUIDE.md "$stage/usr/share/doc/superpair/GUIDE.md"
install -Dm644 docs/assets/desktop.png "$stage/usr/share/doc/superpair/docs/assets/desktop.png"
install -Dm644 docs/install.sh "$stage/usr/share/doc/superpair/docs/install.sh"
install -Dm644 packaging/control "$stage/usr/share/doc/superpair/packaging/control"
install -Dm644 LICENSE "$stage/usr/share/doc/superpair/copyright"
ln -s copyright "$stage/usr/share/doc/superpair/LICENSE"
install -Dm644 assets/launcher.png "$stage/usr/share/doc/superpair/assets/launcher.png"
install -Dm644 assets/new-machine.png "$stage/usr/share/doc/superpair/assets/new-machine.png"
install -Dm755 ai "$app/ai"
install -Dm755 scripts/image.sh "$app/scripts/image.sh"
# Keep this list explicit so local scripts, keys and build products stay out.
for module in __init__ activity cli config diagnostics graphics history history_store i18n install launcher login \
              machines packages provision remote removal ui_compat ui_common ui_diagnostics ui_preferences workspace; do
    install -Dm644 "src/ai_workspace/$module.py" "$app/src/ai_workspace/$module.py"
done
for file in templates/*.yaml guest/packages.yml guest/*.sh guest/*.py locale/fr/LC_MESSAGES/ai-workspace.mo; do
    [[ -f "$file" && ! -L "$file" ]] || { echo "Unexpected file: $file" >&2; exit 1; }
    install -Dm644 "$file" "$app/$file"
done
install -d "$stage/usr/bin" "$stage/usr/share/applications" "$stage/usr/share/doc/superpair/guest"
ln -sr "$app/guest/packages.yml" "$stage/usr/share/doc/superpair/guest/packages.yml"
ln -s ../lib/superpair/ai "$stage/usr/bin/spair"
ln -s spair "$stage/usr/bin/superpair"

# Reuse the same application ID and desktop actions as the local installer.
app_id=$(cd "$app" && /usr/bin/python3 -EsB - <<'PY'
from pathlib import Path
import sys
sys.path.insert(0, str(Path.cwd() / "src"))
from ai_workspace import install
install.ROOT = Path("/usr/lib/superpair")
entry = Path("../../share/applications") / (install.APP_ID + ".desktop")
entry.write_text(install.desktop_entry(), encoding="utf8")
print(install.APP_ID)
PY
)
desktop-file-validate "$stage/usr/share/applications/$app_id.desktop"
icon="$stage/usr/share/icons/hicolor/scalable/apps/$app_id.svg"
install -Dm644 assets/workspace.svg "$icon"
install -d "$app/assets"
ln -sr "$icon" "$app/assets/workspace.svg"
ln -sr "$icon" "$stage/usr/share/doc/superpair/assets/workspace.svg"

# Ubuntu's desktop installer requires Installed-Size. As in dpkg-gencontrol,
# round each file and symlink up to KiB and count one KiB per directory.
size=$(find "$stage" -printf '%y %s\n' |
    awk '{ total += ($1 == "d" ? 1 : int(($2 + 1023) / 1024)) } END { print total }')
printf 'Installed-Size: %s\n' "$size" >> "$stage/DEBIAN/control"

# Bound all file mtimes to the commit timestamp, including generated files.
export SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-$(git log -1 --format=%ct 2>/dev/null || echo 0)}"
output=${1:-dist}
mkdir -p "$output"
dpkg-deb --build --root-owner-group "$stage" "$output"
