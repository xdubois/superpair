#!/usr/bin/env bash
# Fetch a signed, immutable local copy of the Ubuntu cloud disk.
set -euo pipefail
umask 077
keyring="$(dirname "$(realpath "$0")")/../packaging/ubuntu-cloudimage-keyring.gpg"
cache="${XDG_CACHE_HOME:-$HOME/.cache}/ai-workspace"
base=https://cloud-images.ubuntu.com/releases/26.04/release
image=ubuntu-26.04-server-cloudimg-amd64.img
mkdir -p "$cache"
cd "$cache"
tmp=$(mktemp -d .fetch-XXXXXXXX)
trap 'rm -rf -- "$tmp"' EXIT
fetch() {
    curl --fail --location --show-error --silent --proto '=https' --proto-redir '=https' \
        --connect-timeout 20 --retry 3 "$base/$1" -o "$tmp/$1"
}
fetch SHA256SUMS
fetch SHA256SUMS.gpg
gpgv --keyring "$keyring" "$tmp/SHA256SUMS.gpg" "$tmp/SHA256SUMS" >&2
sha=$(awk -v img="*$image" '$2 == img {print $1}' "$tmp/SHA256SUMS")
[[ "$sha" =~ ^[0-9a-f]{64}$ ]]
if [[ ! -e "$sha.img" ]]; then
    fetch "$image"
    printf '%s  %s\n' "$sha" "$tmp/$image" | sha256sum --check >&2
    mv "$tmp/$image" "$sha.img"
else
    printf '%s  %s\n' "$sha" "$sha.img" | sha256sum --check >&2
fi
printf '%s\n' "$cache/$sha.img"
