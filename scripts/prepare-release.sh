#!/usr/bin/env bash
# Stage the exact package tested by CI. Only the release job can sign and upload.
set -euo pipefail
cd "$(dirname "$0")/.."
version=$(awk '/^Version: / {print $2}' packaging/control)
tag="v${version/\~/-}"
[[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+(~rc[0-9]+)?$ ]] ||
    { echo "Invalid version in packaging/control" >&2; exit 1; }
deb="dist/superpair_${version}_amd64.deb"
[[ -f $deb && ! -L $deb && $(dpkg-deb -f "$deb" Package) == superpair &&
   $(dpkg-deb -f "$deb" Version) == "$version" && $(dpkg-deb -f "$deb" Architecture) == amd64 ]] ||
    { echo "Expected the tested SuperPair $version amd64 package" >&2; exit 1; }
mkdir dist/release
install -m 755 docs/install.sh dist/release/install.sh
install -m 644 "$deb" dist/release/superpair-amd64.deb
cd dist/release
cp superpair-amd64.deb "superpair_${tag#v}_amd64.deb"
sha256sum "superpair_${tag#v}_amd64.deb" superpair-amd64.deb install.sh > SHA256SUMS
