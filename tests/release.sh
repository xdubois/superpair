#!/usr/bin/env bash
# Run the actual release step commands with local Git history, fake OIDC and fake GitHub.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
mkdir "$tmp"/{bin,repo,home}
export HOME="$tmp/home" PATH="$tmp/bin:/usr/bin:/bin" GIT_CONFIG_NOSYSTEM=1
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_CONFIG_GLOBAL
unset GH_TOKEN GITHUB_TOKEN ACTIONS_ID_TOKEN_REQUEST_URL ACTIONS_ID_TOKEN_REQUEST_TOKEN
cp -r LICENSE README.md GUIDE.md ai assets guest locale packaging scripts src templates docs "$tmp/repo/"
/usr/bin/python3 - "$tmp" <<'PY'
from pathlib import Path
import sys
import yaml

destination = Path(sys.argv[1])
workflow = yaml.safe_load(Path('.github/workflows/ci.yml').read_text())
build = workflow['jobs']['offline-tests-and-package']
release = workflow['jobs']['draft-release']
version = next(step for step in build['steps'] if step.get('id') == 'version')
events = workflow.get('on', workflow.get(True))  # YAML 1.1 parses "on" as true.
assert events['workflow_dispatch']['inputs']['version']['required'] is True
assert version['env']['REQUESTED_VERSION'] == '${{ inputs.version }}'
assert workflow['permissions'] == {'contents': 'read'}
assert release['needs'] == ['offline-tests-and-package', 'host-compatibility']
assert release['permissions'] == {'id-token': 'write', 'contents': 'write'}
for step in [version, release]:
    for guard in ("(github.event_name == 'push' || github.event_name == 'workflow_dispatch')",
                  "github.ref == 'refs/heads/main'",
                  "github.repository == 'xdubois/superpair'", "github.event.repository.private == false"):
        assert guard in step['if'], guard
(destination / 'version').write_text(version['run'])
for step in release['steps']:
    if 'run' in step:
        (destination / step['id']).write_text(step['run'])
PY
cat > "$tmp/bin/gh" <<'STUB'
#!/usr/bin/env bash
set -eu
case "$1 $2" in
    "api repos/$GITHUB_REPOSITORY") echo "${VISIBILITY:-public}" ;;
    "api repos/$GITHUB_REPOSITORY/commits/main") echo "${MAIN_SHA:-$GITHUB_SHA}" ;;
    "api repos/$GITHUB_REPOSITORY/git/matching-refs/tags/$TAG") echo "${TAG_REF:-}" ;;
    "api --paginate") echo "${EXISTING_DRAFT:-}" ;;
    "release create")
        [[ $3 == "$TAG" && $4 == --repo && $5 == "$GITHUB_REPOSITORY" &&
           $6 == --target && $7 == "$GITHUB_SHA" && $8 == --draft ]]
        shift 8
        if [[ $TAG == v1.0.0 ]]; then
            [[ $1 == --notes && $2 == *SuperPair* ]]
            shift 2
        else
            [[ $1 == --generate-notes ]]
            shift
        fi
        [[ $# == 5 ]]
        for asset; do [[ -s $asset ]]; done
        echo "$TAG" >> "$HOME/drafts"
        ;;
    *) exit 1 ;;
esac
STUB
cat > "$tmp/bin/cosign" <<'STUB'
#!/usr/bin/env bash
set -eu
case "$1" in
    sign-blob)
        [[ "$*" == 'sign-blob --yes --bundle SHA256SUMS.sigstore.json SHA256SUMS' ]]
        sha256sum SHA256SUMS > SHA256SUMS.sigstore.json ;;
    verify-blob) sha256sum --check --strict SHA256SUMS.sigstore.json ;;
    *) exit 1 ;;
esac
STUB
chmod +x "$tmp/bin/"*
step() { bash -eo pipefail "$tmp/$1"; }
expect_failure() {
    if "$@"; then echo "Unexpected success: $*" >&2; exit 1; fi
}

expect_conflict() {
    # Assert the real workflow error without sending a false annotation to Actions.
    expect_failure step preflight > "$tmp/conflict"
    grep -Fxq "::error::$TAG already has a tag, release or draft." "$tmp/conflict"
}

cd "$tmp/repo"
git init -q -b main
sed -i 's/^Version:.*/Version: 0.9.0/' packaging/control
git add packaging/control
git -c user.name=Fixture -c user.email=test@example.invalid commit -qm 'Previous version'
BEFORE=$(git rev-parse HEAD)
export BEFORE GITHUB_OUTPUT="$tmp/outputs" GITHUB_REPOSITORY=xdubois/superpair GITHUB_EVENT_NAME=push
step version
test ! -s "$GITHUB_OUTPUT"
sed -i 's/^Version:.*/Version: 0.8.0/' packaging/control
expect_failure step version
sed -i 's/^Version:.*/Version: 1.0.0-test/' packaging/control
expect_failure ./scripts/prepare-release.sh
TAG=v1.0.0-test expect_failure step preflight
for version in '1.0.0' '1.1.0'; do
    sed -i "s/^Version:.*/Version: $version/" packaging/control
    export TAG="v$version"
    : > "$GITHUB_OUTPUT"
    step version
    grep -Fxq "tag=$TAG" "$GITHUB_OUTPUT"
    git add packaging/control
    git -c user.name=Fixture -c user.email=test@example.invalid commit -qm "$TAG"
    GITHUB_SHA=$(git rev-parse HEAD)
    export GITHUB_SHA
    if [[ $version == 1.0.0 ]]; then
        # The initial version already landed on private main. A manual run has
        # no previous SHA and may only request the version already in the tree.
        export GITHUB_EVENT_NAME=workflow_dispatch
        unset BEFORE
        : > "$GITHUB_OUTPUT"
        for bad in '' v1.0.0 1.0.1; do
            REQUESTED_VERSION=$bad expect_failure step version > "$tmp/mismatch"
            grep -Fq 'Enter the exact Version' "$tmp/mismatch"
            test ! -s "$GITHUB_OUTPUT"
        done
        REQUESTED_VERSION="$version" step version
        grep -Fxq "tag=$TAG" "$GITHUB_OUTPUT"
        MAIN_SHA=other expect_failure step preflight > "$tmp/stale"
        grep -Fq 'main changed' "$tmp/stale"
    fi
    VISIBILITY=private expect_failure step preflight
    TAG_REF="refs/tags/$TAG" expect_conflict
    EXISTING_DRAFT="$TAG" expect_conflict
    step preflight
    ./scripts/build-deb.sh
    ./scripts/prepare-release.sh
    mv dist/release "$tmp/$TAG"
    (
        cd "$tmp/$TAG"
        cmp install.sh "$tmp/repo/docs/install.sh"
        cmp superpair-amd64.deb "superpair_${TAG#v}_amd64.deb"
        step sign
        step draft
        echo tamper >> install.sh
        expect_failure step sign
    )
    export BEFORE=$GITHUB_SHA GITHUB_EVENT_NAME=push
done
test "$(cat "$HOME/drafts")" = $'v1.0.0\nv1.1.0'
echo 'Release checks passed.'
