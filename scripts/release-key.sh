#!/usr/bin/env bash
# Run interactively on the maintainer's workstation. Only public data enters Git.
set -euo pipefail
umask 077
fail() { echo "$*" >&2; exit 1; }
if [[ $# -gt 1 || ${1:-} == --help ]]; then
    echo "Usage: scripts/release-key.sh [EXISTING_ENCRYPTED_BACKUP_DIRECTORY]"
    exit 0
fi
destination=${1:-}
if [[ -z $destination ]]; then
    read -r -p 'Path to a mounted, encrypted backup directory outside Git: ' destination
fi
[[ -d $destination && -w $destination ]] || fail "Mount a writable backup directory first."
destination=$(realpath -- "$destination")
cd "$(dirname "$0")/.."
export GNUPGHOME="$HOME/.local/share/superpair/release-gnupg"
for dir in "$destination" "$(realpath -m "$GNUPGHOME")"; do
    [[ "$dir/" != "$PWD/"* ]] || fail "Keep private keys outside the checkout."
    parent=$dir
    while [[ ! -d $parent ]]; do parent=$(dirname "$parent"); done
    if git -C "$parent" rev-parse --git-dir >/dev/null 2>&1; then
        fail "Keep private keys outside Git repositories."
    fi
done
[[ "$destination/" != "$GNUPGHOME/"* ]] || fail "Use separate storage for the backup."
if [[ -t 0 ]]; then GPG_TTY=$(tty); export GPG_TTY; fi

if [[ ! -d $GNUPGHOME ]]; then
    [[ ! -e docs/superpair.asc ]] || fail "A release key exists. Restore it from backup first."
    mkdir -p -m 700 "$GNUPGHOME"
    printf '%s\n' enforce-passphrase-constraints 'min-passphrase-len 14' > "$GNUPGHOME/gpg-agent.conf"
fi
[[ ! -L $GNUPGHOME && -O $GNUPGHOME && $(stat -c %a "$GNUPGHOME") == 700 ]] ||
    fail "Check the ownership and permissions of $GNUPGHOME."
keys=$(gpg --batch --with-colons --list-secret-keys)
if [[ -z $keys ]]; then
    [[ ! -e docs/superpair.asc ]] || fail "Restore the existing release key first."
    grep -Fxq 'enforce-passphrase-constraints' "$GNUPGHOME/gpg-agent.conf" ||
        fail "Use a new, dedicated signing directory with passphrase protection."
    echo "Create a strong, unique passphrase in the GPG prompt and store it separately."
    gpg --batch --quick-generate-key 'SuperPair Release Signing' ed25519 sign 0
fi
fingerprint=$(gpg --batch --with-colons --list-secret-keys |
    awk -F: '$1=="sec" {want=1} $1=="fpr" && want {print $10; want=0}')
[[ $fingerprint =~ ^[A-F0-9]{40}$ ]] || fail "Expected exactly one local signing key."
echo "SuperPair signing fingerprint: $fingerprint"
revocation="$GNUPGHOME/openpgp-revocs.d/$fingerprint.rev"
[[ -s $revocation ]] || fail "Restore the revocation certificate from your backup."
check=$(mktemp -d /tmp/superpair-restore.XXXXXXXX)
trap 'GNUPGHOME="$check" gpgconf --kill gpg-agent || true; rm -rf -- "$check"' EXIT
gpg --armor --export "$fingerprint" > "$check/superpair.asc"
gpg --dearmor -o "$check/trusted.gpg" "$check/superpair.asc"
if [[ -e docs/superpair.asc ]]; then
    cmp -s "$check/superpair.asc" docs/superpair.asc || fail "Refusing to replace a different release key."
fi
backup=$(mktemp -d "$destination/superpair-$fingerprint.XXXXXXXX")
echo "Writing backup to $backup"
gpg --armor --output "$backup/private.asc" --export-secret-keys "$fingerprint"
cp "$revocation" "$backup/$fingerprint.rev"
cp "$check/superpair.asc" "$backup/superpair.asc"
# Exercise the exported secret in a clean keyring, including a fresh passphrase prompt.
gpg --homedir "$check" --batch --import "$backup/private.asc"
gpg --homedir "$check" --local-user "$fingerprint!" --detach-sign "$check/superpair.asc"
gpgv --keyring "$check/trusted.gpg" "$check/superpair.asc.sig" "$check/superpair.asc"
cmp "$revocation" "$backup/$fingerprint.rev"
cmp "$check/superpair.asc" "$backup/superpair.asc"

# Serve an identical installer from Pages and the signed GitHub release.
key=$(base64 -w0 "$check/trusted.gpg")
[[ -n $key ]] || fail "Empty public key."
sed -i "s|^release_key=.*|release_key=$key|" install.sh
grep -Fxq "release_key=$key" install.sh || fail "Installer key field missing."
install -Dm644 "$check/superpair.asc" docs/superpair.asc
install -m 755 install.sh docs/install.sh
echo "Backup verified. Safely eject the backup drive. Review install.sh, docs/install.sh and docs/superpair.asc."
