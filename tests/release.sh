#!/usr/bin/env bash
# Real protected throwaway key, export, recovery, package and signature. No network.
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ -f docs/superpair.asc || -f docs/install.sh ]] || grep -q '^release_key=.' install.sh; then
    cmp install.sh docs/install.sh
    key=$(gpg --dearmor < docs/superpair.asc | base64 -w0)
    [[ -n $key ]]
    grep -Fxq "release_key=$key" install.sh
fi
tmp=$(mktemp -d)
export HOME=$tmp/home GNUPGHOME=$tmp/home/.local/share/superpair/release-gnupg
trap 'gpgconf --kill gpg-agent || true; rm -rf -- "$tmp"' EXIT
mkdir "$tmp"/{backup,repo,home,bin}
cp -r .gitignore LICENSE README.md ai assets guest locale packaging scripts src templates install.sh "$tmp/repo/"
cd "$tmp/repo"
export PATH="$tmp/bin:/usr/bin:/bin" GIT_CONFIG_NOSYSTEM=1
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_CONFIG_GLOBAL
git init -q -b main
git config user.email fixture@example.invalid
git config user.name 'SuperPair test'
# Simulate a new unconfigured checkout even after the production key is pinned.
sed -i 's/^release_key=.*/release_key=/' install.sh
sed -i 's/^Version:.*/Version: 1.2.3/' packaging/control
expect_failure() {
    if "$@"; then echo "Unexpected success: $*" >&2; exit 1; fi
}
# Avoid a graphical pinentry in CI. Only the two temporary keyrings see this helper.
cat > "$tmp/bin/pinentry" <<'STUB'
#!/usr/bin/env bash
echo OK
while read -r command rest; do
    case "$command" in
        GETPIN) echo prompted >> "$HOME/pin-requests"; echo 'D Fixture-Only-Passphrase-4129!' ;;
        BYE) break ;;
    esac
    echo OK
done
STUB
cat > "$tmp/bin/gpg" <<'STUB'
#!/usr/bin/env bash
set -eu
ring=$GNUPGHOME
if [[ $1 == --homedir ]]; then ring=$2; fi
case "$ring" in "$HOME"/*|/tmp/superpair-restore.*) ;; *) exit 1 ;; esac
if ! grep -qs '^pinentry-program' "$ring/gpg-agent.conf"; then
    echo "pinentry-program $HOME/../bin/pinentry" >> "$ring/gpg-agent.conf"
fi
exec /usr/bin/gpg "$@"
STUB
cat > "$tmp/bin/gh" <<'STUB'
#!/usr/bin/env bash
set -eu
case "$1 $2" in
    'api repos/xdubois/ai-workspace/commits/main') echo "${REMOTE_HEAD:-$HEAD_SHA}" ;;
    'api repos/xdubois/ai-workspace/actions/workflows/ci.yml/runs?'*)
        [[ $2 == *"branch=main&event=push&head_sha=$HEAD_SHA&per_page=1" ]]
        echo "$HEAD_SHA completed ${CI_RESULT:-success}" ;;
    'api repos/xdubois/ai-workspace/immutable-releases') echo "${IMMUTABLE:-true}" ;;
    'api repos/xdubois/ai-workspace/git/matching-refs/tags/'*) echo "${TAG_REF:-}" ;;
    'api --paginate')
        [[ $3 == 'repos/xdubois/ai-workspace/releases?per_page=100' ]]
        echo "${EXISTING_DRAFT:-v1.0.0-rc9}" ;;
    'release create')
        [[ $3 == v1.2.3 && $4 == --repo && $5 == xdubois/ai-workspace && $6 == --target && $7 == "$HEAD_SHA" ]]
        [[ $8 == --draft && $9 == --generate-notes && $# == 15 ]]
        shift 9
        for asset; do [[ -s $asset ]]; done
        printf '%s\n' "$@" > "$HOME/upload"
        ;;
    *) echo "Unexpected gh call: $*" >&2; exit 1 ;;
esac
STUB
chmod +x "$tmp/bin/"*
expect_failure ./scripts/release-key.sh .
test ! -e "$GNUPGHOME"
expect_failure bash install.sh --verify
./scripts/release-key.sh "$tmp/backup"
test "$(wc -l < "$HOME/pin-requests")" -ge 2
cmp install.sh docs/install.sh
test -s "$tmp"/backup/*/private.asc
test -s "$tmp"/backup/*/*.rev
test "$(stat -c %a "$tmp"/backup/*/private.asc)" = 600
if grep -r 'BEGIN PGP PRIVATE' docs install.sh; then exit 1; fi
cp install.sh original
sed -i 's/^release_key=.*/release_key=wrong/' install.sh
expect_failure ./scripts/prepare-release.sh v1.2.3
mv original install.sh
git add .
git commit -qm 'Release fixture'
HEAD_SHA=$(git rev-parse HEAD)
export HEAD_SHA
REMOTE_HEAD=old expect_failure ./scripts/release.sh
CI_RESULT=failure expect_failure ./scripts/release.sh
IMMUTABLE=false expect_failure ./scripts/release.sh
TAG_REF=refs/tags/v1.2.3 expect_failure ./scripts/release.sh
EXISTING_DRAFT=v1.2.3 expect_failure ./scripts/release.sh
./scripts/release.sh --dry-run
test ! -e "$HOME/upload"
./scripts/release.sh
test "$(wc -l < "$HOME/upload")" = 6
dir=$(dirname "$(head -n 1 "$HOME/upload")")
cd "$dir"
gpg --dearmor -o "$tmp/trusted.gpg" superpair.asc
gpgv --keyring "$tmp/trusted.gpg" SHA256SUMS.asc SHA256SUMS
sha256sum --check --strict SHA256SUMS
mkdir "$tmp/download"
cp install.sh SHA256SUMS SHA256SUMS.asc superpair-amd64.deb superpair.asc "$tmp/download/"
(
    cd "$tmp/download"
    gpg --show-keys --fingerprint superpair.asc
    gpg --dearmor --output superpair.gpg superpair.asc
    gpgv --keyring "$PWD/superpair.gpg" SHA256SUMS.asc SHA256SUMS
    sha256sum --check --strict --ignore-missing SHA256SUMS
    bash install.sh --verify
)
echo 'modified' >> install.sh
expect_failure sha256sum --check --strict SHA256SUMS
echo 'Release checks passed.'
