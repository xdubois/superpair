#!/usr/bin/env bash
# Local build and signature only. Never supply a passphrase on the command line.
set -euo pipefail
cd "$(dirname "$0")/.."
tag=${1:?Usage: scripts/prepare-release.sh TAG}
version=$(awk '/^Version: / {print $2}' packaging/control)
[[ $tag =~ ^v[0-9]+\.[0-9]+\.[0-9]+(-rc[0-9]+)?$ && $tag == "v${version/\~/-}" ]] ||
    { echo "Tag $tag does not match package $version" >&2; exit 1; }
export GNUPGHOME="$HOME/.local/share/superpair/release-gnupg"
[[ -d $GNUPGHOME && -s docs/superpair.asc ]] ||
    { echo "Set up or restore the local signing key first." >&2; exit 1; }
if [[ -t 0 ]]; then GPG_TTY=$(tty); export GPG_TTY; fi
cmp install.sh docs/install.sh
key=$(gpg --dearmor < docs/superpair.asc | base64 -w0)
[[ -n $key ]] && grep -Fxq "release_key=$key" install.sh ||
    { echo "Installer and public key do not match." >&2; exit 1; }
fingerprint=$(gpg --batch --with-colons --show-keys docs/superpair.asc |
    awk -F: '$1=="pub" {want=1} $1=="fpr" && want {print $10; want=0}')
[[ $fingerprint =~ ^[A-F0-9]{40}$ ]] || { echo "Expected one release key." >&2; exit 1; }
out="dist/$tag"
mkdir -p dist
mkdir "$out"
./scripts/build-deb.sh "$out"
install -m 755 install.sh "$out/install.sh"
install -m 644 docs/superpair.asc "$out/superpair.asc"
cd "$out"
deb="superpair_${tag#v}_amd64.deb"
built="superpair_${version}_amd64.deb"
if [[ $built != "$deb" ]]; then mv "$built" "$deb"; fi
cp "$deb" superpair-amd64.deb
sha256sum "$deb" superpair-amd64.deb install.sh superpair.asc > SHA256SUMS
gpg --local-user "$fingerprint!" --armor --detach-sign SHA256SUMS
sha256sum --check --strict SHA256SUMS
./install.sh --verify
