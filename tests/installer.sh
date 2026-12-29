#!/usr/bin/env bash
# Real package and disposable test signature, simulated downloads, APT and doctor.
set -euo pipefail
cd "$(dirname "$0")/.."
testdir=$(mktemp -d)
export HOME=$testdir/home
export GNUPGHOME="$HOME/.local/share/superpair/release-gnupg"
trap 'gpgconf --kill gpg-agent || true; rm -rf -- "$testdir"' EXIT
mkdir -pm 700 "$GNUPGHOME" "$testdir/bin" "$testdir/docs"
cp -r LICENSE README.md ai assets guest locale packaging scripts src templates install.sh "$testdir/"
cd "$testdir"
gpg --batch --pinentry-mode loopback --passphrase '' \
    --quick-generate-key 'SuperPair fixture' ed25519 sign 0
key=$(gpg --export | base64 -w0)
sed -i "s|^release_key=.*|release_key=$key|; s|/usr/bin/spair doctor|test-spair doctor|" install.sh
cp install.sh docs/install.sh
gpg --armor --export > docs/superpair.asc
tag="v$(awk '/^Version: / {sub(/~/, "-"); print $2}' packaging/control)"
if ./scripts/prepare-release.sh v0.0.0-invalid; then exit 1; fi
./scripts/prepare-release.sh "$tag"
export ASSETS="$testdir/dist/$tag"
installer=$ASSETS/install.sh
cat > bin/sudo <<'STUB'
#!/bin/bash
[[ $1 == apt-get && $2 == --no-remove && $3 == install && -f $4 ]] || exit 1
echo apt >> "$HOME/actions"
exit "${APT_RESULT:-0}"
STUB
cat > bin/test-spair <<'STUB'
#!/bin/bash
[[ $1 == doctor ]] || exit 1
echo doctor >> "$HOME/actions"
exit 1
STUB
cat > bin/dpkg-query <<'STUB'
#!/bin/bash
echo "${CURRENT:-}"
STUB
cat > bin/curl <<'STUB'
#!/bin/bash
if [[ $1 == -fsSL && $2 == https://superpair.dev/install.sh ]]; then
    cat "$ASSETS/install.sh"
    exit
fi
while [[ $# -gt 0 && $1 != https://* ]]; do shift; done
[[ $1 == https://github.com/xdubois/ai-workspace/releases/latest/download/* && $2 == -o ]] || exit 1
cp "$ASSETS/${1##*/}" "$3"
STUB
chmod +x bin/*
export PATH="$testdir/bin:/usr/bin:/bin"
"$installer" --verify
test ! -e "$HOME/actions"
printf 'corrupt\n' >> "$ASSETS/superpair-amd64.deb"
if "$installer" --local; then exit 1; fi
cp "$ASSETS"/superpair_*_amd64.deb "$ASSETS/superpair-amd64.deb"
cp "$ASSETS/SHA256SUMS" original
printf 'forged\n' >> "$ASSETS/SHA256SUMS"
if "$installer" --local; then exit 1; fi
mv original "$ASSETS/SHA256SUMS"
if CURRENT="installed 99.0" "$installer" --local; then exit 1; fi
test ! -e "$HOME/actions"
./install.sh --from-source
# Exercise the documented pipe, including the missing script path on stdin.
url=$(awk '/^curl -fsSL .* [|] bash$/ {print $3}' README.md)
curl -fsSL "$url" | bash
test "$(cat "$HOME/actions")" = $'apt\ndoctor\napt\ndoctor'

mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications"
link=$HOME/.local/bin/aibox
entry=$HOME/.local/share/applications/ch.local.AIWorkspace.desktop
ln -s "$testdir/ai" "$link"
printf 'Exec="%s/ai" gui\n' "$testdir" > "$entry"
"$installer" --local
if APT_RESULT=1 "$installer" --local --migrate; then exit 1; fi
test -L "$link" && test -f "$entry" || exit 1
"$installer" --local --migrate
test ! -L "$link" && test ! -e "$entry" || exit 1
test -L "$HOME"/.local/share/ai-workspace-shortcuts.*/aibox
test -f "$HOME"/.local/share/ai-workspace-shortcuts.*/ch.local.AIWorkspace.desktop
echo unrelated > "$link"
"$installer" --local --migrate
grep -Fxq unrelated "$link"
entry=$HOME/.local/share/applications/dev.superpair.SuperPair.desktop
printf 'Exec="%s/ai" gui\n' "$testdir" > "$entry"
for name in spair superpair; do ln -s "$testdir/ai" "$HOME/.local/bin/$name"; done
"$installer" --local
test -L "$HOME/.local/bin/spair" && test -L "$HOME/.local/bin/superpair" || exit 1
"$installer" --local --migrate
test ! -L "$HOME/.local/bin/spair" && test ! -L "$HOME/.local/bin/superpair" || exit 1
test -L "$HOME"/.local/share/ai-workspace-shortcuts.*/superpair
test -L "$HOME"/.local/share/ai-workspace-shortcuts.*/spair
echo "Installer checks passed."
