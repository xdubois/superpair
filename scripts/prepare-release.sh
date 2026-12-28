#!/usr/bin/env bash
# Build a signed set of assets from the current checkout in an empty directory.
set -euo pipefail
cd "$(dirname "$0")/.."
tag=${1:?Usage: scripts/prepare-release.sh TAG}
version=$(awk '/^Version: / {print $2}' packaging/control)
[[ $tag =~ ^v[0-9]+\.[0-9]+\.[0-9]+(-rc[0-9]+)?$ && $tag == "v${version/\~/-}" ]] ||
    { echo "Tag $tag does not match package $version" >&2; exit 1; }
: "${GNUPGHOME:?Use an isolated GnuPG directory with the release signing key}"
export GNUPGHOME
out="dist/$tag"
mkdir -p dist
mkdir "$out"
./scripts/build-deb.sh "$out"
install -m 755 install.sh "$out/install.sh"
cd "$out"
deb="ai-workspace_${tag#v}_amd64.deb"
built="ai-workspace_${version}_amd64.deb"
if [[ $built != "$deb" ]]; then mv "$built" "$deb"; fi
cp "$deb" ai-workspace-amd64.deb
sha256sum "$deb" ai-workspace-amd64.deb install.sh > SHA256SUMS
printf '%s\n' "${SIGNING_PASSPHRASE:-}" |
    gpg --batch --pinentry-mode loopback --passphrase-fd 0 --armor --detach-sign SHA256SUMS
# Fail before uploading if the signer does not match the installer.
sha256sum --check --strict SHA256SUMS
./install.sh --verify
