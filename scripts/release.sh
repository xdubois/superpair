#!/usr/bin/env bash
# One command after merge. Signing stays on the maintainer's computer.
set -euo pipefail
cd "$(dirname "$0")/.."
fail() { echo "$*" >&2; exit 1; }
case "$*" in
    "") draft=yes ;;
    --dry-run) draft=no ;;
    --help) echo "Usage: scripts/release.sh [--dry-run]"; exit 0 ;;
    *) fail "Usage: scripts/release.sh [--dry-run]" ;;
esac
repo=xdubois/ai-workspace
commit=$(git rev-parse --verify HEAD)
status=$(git status --porcelain)
[[ -z $status ]] || fail "Commit or set aside local changes before building."
tag="v$(awk '/^Version: / {sub(/~/, "-"); print $2}' packaging/control)"
[[ $tag =~ ^v[0-9]+\.[0-9]+\.[0-9]+(-rc[0-9]+)?$ ]] || fail "Invalid version in packaging/control."
[[ -s docs/superpair.asc ]] || fail "Run scripts/release-key.sh and commit the public files first."

check_remote() {
    local head run refs immutable releases
    head=$(gh api "repos/$repo/commits/main" --jq .sha)
    [[ $head == "$commit" ]] || fail "Check out the current GitHub main commit before releasing."
    run=$(gh api "repos/$repo/actions/workflows/ci.yml/runs?branch=main&event=push&head_sha=$commit&per_page=1" \
          --jq '.workflow_runs[0] | [.head_sha, .status, .conclusion] | join(" ")')
    [[ $run == "$commit completed success" ]] || fail "Wait for successful CI on main, then retry."
    immutable=$(gh api "repos/$repo/immutable-releases" --jq .enabled)
    [[ $immutable == true ]] || fail "Enable immutable releases before creating a draft."
    refs=$(gh api "repos/$repo/git/matching-refs/tags/$tag" --jq '.[].ref')
    if grep -Fxq "refs/tags/$tag" <<< "$refs"; then fail "$tag already exists. Check packaging/control."; fi
    releases=$(gh api --paginate "repos/$repo/releases?per_page=100" --jq '.[].tag_name')
    if grep -Fxq "$tag" <<< "$releases"; then fail "$tag already has a release or draft."; fi
}

if [[ $draft == yes ]]; then check_remote; fi
echo "Preparing SuperPair $tag from $commit"
# Exclude ignored files and bind the assets to the commit that passed CI.
tree=$(mktemp -d)
trap 'rm -rf -- "$tree"' EXIT
git archive "$commit" | tar -x -C "$tree"
SOURCE_DATE_EPOCH=$(git log -1 --format=%ct "$commit")
export SOURCE_DATE_EPOCH
"$tree/scripts/prepare-release.sh" "$tag"
mkdir -p dist
out=$(mktemp -d "dist/$tag.XXXXXXXX")
mv "$tree/dist/$tag/"* "$out/"
echo "Verified local release in $out"
if [[ $draft == no ]]; then exit 0; fi

# Recheck after signing in case main advanced while pinentry was open.
check_remote
flags=()
if [[ $tag == *-rc* ]]; then flags+=(--prerelease); fi
gh release create "$tag" --repo "$repo" --target "$commit" --draft --generate-notes "${flags[@]}" \
    "$out/install.sh" "$out/superpair.asc" "$out/SHA256SUMS" "$out/SHA256SUMS.asc" \
    "$out/superpair-amd64.deb" "$out/superpair_${tag#v}_amd64.deb"
echo "Draft only. Review the six assets and notes on GitHub before publishing."
