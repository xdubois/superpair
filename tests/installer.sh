#!/usr/bin/env bash
# Exercise real packages and checksums, with offline stubs for external operations.
set -euo pipefail
cd "$(dirname "$0")/.."
testdir=$(mktemp -d)
export HOME=$testdir/home
trap 'rm -rf -- "$testdir"' EXIT
mkdir -m 700 "$HOME" "$testdir/bin" "$testdir/docs"
cp -r LICENSE README.md GUIDE.md ai assets guest locale packaging scripts src templates install.sh "$testdir/"
cp -r docs/install.sh docs/assets "$testdir/docs/"
cd "$testdir"
sed -i 's|/usr/bin/spair doctor|test-spair doctor|' docs/install.sh
./scripts/build-deb.sh
./scripts/prepare-release.sh
export ASSETS="$testdir/dist/release"
installer=$ASSETS/install.sh
# The Ubuntu desktop APT service rejects local packages without a numeric size.
[[ $(dpkg-deb --field "$ASSETS/superpair-amd64.deb" Installed-Size) =~ ^[1-9][0-9]*$ ]]
# Minimal Ubuntu containers can exclude /usr/share/doc during installation.
# Check every README target in the actual release archive.
dpkg-deb --extract "$ASSETS/superpair-amd64.deb" extracted
for file in GUIDE.md docs/assets/social.png docs/install.sh packaging/control \
            guest/packages.yml assets/launcher.png assets/new-machine.png LICENSE; do
    test -r "extracted/usr/share/doc/superpair/$file"
done
# Require the exact issuer, workflow and branch. A digest stands in for the test bundle.
sha256sum "$ASSETS/SHA256SUMS" | cut -d' ' -f1 > "$ASSETS/SHA256SUMS.sigstore.json"
cat > bin/cosign <<'STUB'
#!/bin/bash
set -eu
[[ $# == 8 && $1 == verify-blob && $2 == --bundle && $3 == SHA256SUMS.sigstore.json &&
   $4 == --certificate-identity &&
   $5 == https://github.com/xdubois/superpair/.github/workflows/ci.yml@refs/heads/main &&
   $6 == --certificate-oidc-issuer && $7 == https://token.actions.githubusercontent.com &&
   $8 == SHA256SUMS ]] || exit 1
[[ $(sha256sum "$8" | cut -d' ' -f1) == "$(cat "$3")" ]]
STUB
cat > bin/apt-cache <<'STUB'
#!/bin/bash
echo "  Candidate: ${CANDIDATE-3.1.7}"
STUB
cat > bin/sudo <<'STUB'
#!/bin/bash
[[ $1 == apt-get && $2 == --no-remove && $3 == install ]] || exit 1
if [[ $4 == cosign ]]; then
    echo cosign >> "$HOME/actions"
    cp "$HOME/../cosign-fixture" "$HOME/../bin/cosign"
    exit 0
fi
[[ -f $4 && ${4##*/} == superpair-amd64.deb ]] || exit 1
[[ $(dpkg-deb -f "$4" Architecture) == amd64 ]] || exit 1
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
cat > bin/dpkg <<'STUB'
#!/bin/bash
if [[ $1 == --print-architecture && -n ${TEST_ARCH:-} ]]; then
    echo "$TEST_ARCH"
else
    exec /usr/bin/dpkg "$@"
fi
STUB
cat > bin/curl <<'STUB'
#!/bin/bash
echo "$*" >> "$HOME/downloads"
if [[ $* == *sigstore/cosign/releases/download/* ]]; then
    echo invalid > "${!#}"
    exit
fi
if [[ $1 == -fsSL && $2 == https://superpair.dev/install.sh ]]; then
    cat "$ASSETS/install.sh"
    exit
fi
while [[ $# -gt 0 && $1 != https://* ]]; do shift; done
[[ $1 == https://github.com/xdubois/superpair/releases/latest/download/* && $2 == -o ]] || exit 1
cp "$ASSETS/${1##*/}" "$3"
STUB
chmod +x bin/*
export PATH="$testdir/bin:/usr/bin:/bin"
# Host architecture only matters for installation. Reject unsupported systems
# before contacting GitHub, installing Cosign or running the package builder.
TEST_ARCH=arm64 "$installer" --verify
for arch in arm64 i386; do
    for mode in '' --local --from-source; do
        if TEST_ARCH=$arch "$installer" ${mode:+"$mode"} 2>"$testdir/result"; then exit 1; fi
        grep -Fq "Unsupported Debian architecture '$arch'" "$testdir/result"
    done
done
test ! -e "$HOME/downloads"
test ! -e "$HOME/actions"
# Even a matching test manifest must not send a mislabeled binary to APT.
mkdir wrong
cp "$installer" wrong/
dpkg-deb -e "$ASSETS/superpair-amd64.deb" extracted/DEBIAN
sed -i 's/^Architecture: amd64$/Architecture: arm64/' extracted/DEBIAN/control
dpkg-deb --build --root-owner-group extracted wrong/superpair-amd64.deb
(
    cd wrong
    sha256sum superpair-amd64.deb > SHA256SUMS
    sha256sum SHA256SUMS | cut -d' ' -f1 > SHA256SUMS.sigstore.json
    if ./install.sh --local 2>error; then exit 1; fi
    grep -Fq 'Unexpected package or architecture.' error
)
test ! -e "$HOME/actions"
mv "$ASSETS/SHA256SUMS.sigstore.json" bundle
if "$installer" --local; then exit 1; fi
echo invalid > "$ASSETS/SHA256SUMS.sigstore.json"
if "$installer" --local; then exit 1; fi
mv bundle "$ASSETS/SHA256SUMS.sigstore.json"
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
# The documented pipe installs a missing Cosign, but --verify never uses sudo.
mv bin/cosign cosign-fixture
mkdir limited
for tool in apt-get bash dirname realpath mktemp rm cp chmod dpkg dpkg-deb sha256sum grep cat cut awk tar; do
    ln -s "/usr/bin/$tool" "limited/$tool"
done
if PATH="$testdir/bin:$testdir/limited" "$installer" --verify; then exit 1; fi
if CANDIDATE= "$installer" --local 2>"$testdir/result"; then exit 1; fi
grep -Fq "Cosign checksum mismatch" "$testdir/result"
url=$(awk '/^curl -fsSL .* [|] bash$/ {print $3}' README.md)
curl -fsSL "$url" | TEST_ARCH=amd64 PATH="$testdir/bin:$testdir/limited" bash > "$testdir/result"
grep -Fq '(amd64, 64-bit Intel/AMD)' "$testdir/result"
grep -Fq 'https://github.com/xdubois/superpair/releases/latest/download/superpair-amd64.deb' "$HOME/downloads"
test "$(cat "$HOME/actions")" = $'apt\ndoctor\ncosign\napt\ndoctor'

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
