#!/usr/bin/env bash
# Install the desktop app on the host. VM setup stays in SuperPair.
set -euo pipefail

# Only trust bundles issued to the release job's workflow on the upstream main branch.
identity=https://github.com/xdubois/superpair/.github/workflows/ci.yml@refs/heads/main
issuer=https://token.actions.githubusercontent.com
releases=https://github.com/xdubois/superpair/releases

fail() {
    echo "SuperPair: $*" >&2
    exit 1
}

usage() {
    cat <<'HELP'
Usage: bash install.sh [--local | --from-source | --verify] [--migrate]
  Default        Download the latest release for 64-bit Intel or AMD (amd64).
  --local        Install the signed package next to this script.
  --from-source  Build and install the package from this checkout.
  --verify       Only verify the signed local package.
  --migrate      Back up recognized source shortcuts after installing.
HELP
}

# Keep the fallback aligned with the release workflow. The digest comes from
# sigstore/cosign v3.1.7 cosign_checksums.txt, never from the download request.
verifier() {
    verifier_path=cosign
    if command -v cosign >/dev/null; then return; fi
    [[ $mode != verify ]] || fail "Install Cosign 2.5 or newer before verifying offline."
    local candidate
    candidate=$(LC_ALL=C apt-cache policy cosign | awk '/Candidate:/ {print $2}')
    if [[ $candidate =~ ^[0-9] ]] && dpkg --compare-versions "$candidate" ge 2.5; then
        sudo apt-get --no-remove install cosign
        command -v cosign >/dev/null || fail "Cosign is required to verify this release."
        return
    fi
    echo "Downloading a temporary copy of Cosign to verify the package."
    verifier_path=$tmp/cosign
    curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
        --connect-timeout 20 --retry 2 \
        https://github.com/sigstore/cosign/releases/download/v3.1.7/cosign-linux-amd64 -o "$verifier_path"
    echo "51c91de4d1a42872db0067b48518175e8cb08f6c1d53c21bdc8cb1c552f53afe  $verifier_path" | \
        sha256sum --check --status || fail "Cosign checksum mismatch."
    chmod 700 "$verifier_path"
}

signed_package() {
    local file verifier_path
    verifier
    for file in SHA256SUMS SHA256SUMS.sigstore.json "$asset"; do
        if [[ $mode == download ]]; then
            curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
                --connect-timeout 20 --retry 2 "$releases/latest/download/$file" -o "$tmp/$file" ||
                fail "No public stable download available. See $releases or use --local."
        else
            cp -- "$root/$file" "$tmp/$file"
        fi
    done
    (
        cd "$tmp"
        "$verifier_path" verify-blob --bundle SHA256SUMS.sigstore.json \
            --certificate-identity "$identity" --certificate-oidc-issuer "$issuer" SHA256SUMS
        # Check only the known package name, never arbitrary paths from a manifest.
        sha256sum "$asset" | grep -Fxq -f - SHA256SUMS || fail "Package checksum mismatch."
    )
}

build_package() {
    if [[ $root == */docs && -x $root/../scripts/build-deb.sh ]]; then root=${root%/docs}; fi
    [[ -x $root/scripts/build-deb.sh && -f $root/packaging/control ]] ||
        fail "Run ./install.sh --from-source from a project checkout."
    if ! command -v desktop-file-validate >/dev/null || ! /usr/bin/python3 -c 'import yaml' 2>/dev/null; then
        sudo apt-get --no-remove install python3-yaml desktop-file-utils
    fi
    "$root/scripts/build-deb.sh" "$tmp"
    local packages=("$tmp"/superpair_*_"$arch".deb)
    [[ ${#packages[@]} == 1 && -f ${packages[0]} ]] || fail "Expected exactly one package."
    mv -- "${packages[0]}" "$tmp/$asset"
}

source_shortcuts() {
    local entry=$HOME/.local/share/applications/$1.desktop
    shift
    local link name target='' backup
    local files=("$entry")
    for name in "$@"; do
        link=$HOME/.local/bin/$name
        if [[ ! -e $link && ! -L $link ]]; then continue; fi
        if [[ -z $target ]]; then target=$(readlink -f -- "$link" || true); fi
        if [[ ! -L $link || -z $target || $(readlink -f -- "$link" || true) != "$target" ]]; then
            echo "Unrecognized shortcut $link left in place." >&2
            return
        fi
        files+=("$link")
    done
    if [[ -z $target && ! -e $entry && ! -L $entry ]]; then return; fi
    if [[ $target != */ai || ! -f ${target%/ai}/src/ai_workspace/install.py ||
          ! -f $entry || -L $entry ]] || ! grep -Fxq "Exec=\"$target\" gui" "$entry"; then
        echo "Local shortcuts may take precedence. Unrecognized files left in place." >&2
    elif [[ $migrate == yes ]]; then
        backup=$(mktemp -d "$HOME/.local/share/ai-workspace-shortcuts.XXXXXXXX")
        mv -- "${files[@]}" "$backup/"
        echo "Previous shortcuts saved in $backup. Open a new terminal to refresh the command path."
    else
        echo "Source shortcuts still point to $target. Repeat with --migrate to back them up." >&2
    fi
}

main() {
    # Offline verification checks the distributed artifact even on a different host.
    local arch=amd64 asset
    mode=download
    migrate=no
    for arg in "$@"; do
        case "$arg" in
            --local|--from-source|--verify)
                [[ $mode == download ]] || fail "Choose one installation mode."
                mode=${arg#--} ;;
            --migrate) migrate=yes ;;
            -h|--help) usage; return ;;
            *) usage >&2; exit 2 ;;
        esac
    done
    if [[ $mode != verify ]]; then
        [[ $EUID != 0 ]] || fail "Run as your regular user. Only APT needs sudo."
        for tool in dpkg dpkg-deb apt-get apt-cache sudo; do
            command -v "$tool" >/dev/null || fail "Missing $tool. Use a Debian-based host with APT and sudo."
        done
        # Debian calls the x86-64 ABI amd64 on both Intel and AMD processors.
        arch=$(dpkg --print-architecture)
        [[ $arch == amd64 ]] ||
            fail "Unsupported Debian architecture '$arch'. Use a 64-bit Intel or AMD system (amd64)."
    fi
    asset="superpair-$arch.deb"
    if [[ $mode == download ]]; then
        command -v curl >/dev/null || fail "Install curl or download the release files and use --local."
        # When piped to Bash, let APT read confirmation from the terminal.
        if [[ ! -t 0 && -t 1 ]]; then exec </dev/tty; fi
    else
        root=$(dirname "$(realpath -- "${BASH_SOURCE[0]:-$0}")")
    fi
    tmp=$(mktemp -d /tmp/ai-workspace-install.XXXXXXXX)
    trap 'rm -rf -- "$tmp"' EXIT
    if [[ $mode == from-source ]]; then
        build_package
    else
        signed_package
    fi
    deb=$tmp/$asset
    [[ $(dpkg-deb -f "$deb" Package) == superpair && $(dpkg-deb -f "$deb" Architecture) == "$arch" ]] ||
        fail "Unexpected package or architecture."
    version=$(dpkg-deb -f "$deb" Version)
    echo "SuperPair $version ($arch, 64-bit Intel/AMD)"
    if [[ $mode == verify ]]; then return; fi

    installed=$(dpkg-query -W -f='${db:Status-Status} ${Version}' superpair 2>/dev/null || true)
    if [[ $installed == installed\ * ]]; then
        echo "Installed version: ${installed#installed }"
        dpkg --compare-versions "$version" ge "${installed#installed }" || fail "Refusing a downgrade."
    fi
    # Allow the _apt sandbox to read the package without listing the directory.
    chmod 644 "$deb"
    chmod 711 "$tmp"
    sudo apt-get --no-remove install "$deb" ||
        fail "APT could not install SuperPair. Check the package errors above and run sudo apt update."
    source_shortcuts ch.local.AIWorkspace aibox
    source_shortcuts dev.superpair.SuperPair spair superpair
    if ! /usr/bin/spair doctor; then
        echo "Installed. Review the diagnostics above before creating a VM." >&2
    fi
    echo "Start SuperPair from the app menu or run /usr/bin/spair."
}

main "$@"
