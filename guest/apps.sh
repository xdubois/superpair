#!/bin/bash
set -euo pipefail
[[ "$(hostname -s)" == ai-workspace && "$EUID" == 0 && -e /dev/vda ]] || exit 64
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a
install -d -m 755 /etc/apt/keyrings
repo() {
    local name="$1" key_url="$2" fingerprint="$3" source="$4" key
    key=$(mktemp)
    curl --fail --silent --show-error --location --proto '=https' --retry 3 "$key_url" > "$key"
    test "$(gpg --show-keys --with-colons "$key" | awk -F: '$1=="pub"{nextkey=1} $1=="fpr" && nextkey{print $10; nextkey=0}')" = "$fingerprint"
    install -m 644 "$key" "/etc/apt/keyrings/$name.asc"
    rm -f "$key"
    echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/$name.asc] $source" > "/etc/apt/sources.list.d/$name.list"
}
repo docker https://download.docker.com/linux/ubuntu/gpg 9DC858229FC7DD38854AE2D88D81803C0EBFCD88 'https://download.docker.com/linux/ubuntu resolute stable'
repo mozilla https://packages.mozilla.org/apt/repo-signing-key.gpg 35BAA0B33E9EB396F59CA838C0BA5CE6DC6315A3 'https://packages.mozilla.org/apt mozilla main'
repo vscode https://packages.microsoft.com/keys/microsoft.asc BC528686B50D79E339D3721CEB3E94ADBE1229CF 'https://packages.microsoft.com/repos/code stable main'
cat >/etc/apt/preferences.d/ai-workspace <<'PINS'
Package: firefox*
Pin: origin packages.mozilla.org
Pin-Priority: 1001

Package: code
Pin: origin packages.microsoft.com
Pin-Priority: 990
PINS
echo 'code code/add-microsoft-repo boolean false' | debconf-set-selections
apt-get -o Acquire::Retries=3 -o APT::Update::Error-Mode=any update
apt-get -o DPkg::Lock::Timeout=180 -o Acquire::Retries=3 install -y --no-install-recommends \
  firefox firefox-l10n-fr code docker-ce docker-ce-cli containerd.io docker-ce-rootless-extras \
  docker-buildx-plugin docker-compose-plugin
systemctl disable --now docker.socket docker.service containerd.service
apt-get clean

# On Resolute the generic Firefox profile can lose its attachment when the
# Mozilla launcher re-execs firefox-bin. Reuse Ubuntu's policy on that exact
# root-owned executable, without changing the machine-wide namespace policy.
if [[ -x /usr/lib/firefox/firefox-bin ]] &&
   grep -Fq 'firefox{,-esr,-bin} flags=(unconfined)' /etc/apparmor.d/firefox &&
   [[ $(stat -c %U /usr/lib/firefox/firefox-bin) == root ]]; then
    cat >/etc/apparmor.d/ai-firefox-bin <<'PROFILE'
abi <abi/5.0>,
include <tunables/global>
profile ai-firefox-bin /usr/lib/firefox/firefox-bin flags=(unconfined) {
  userns,
  @{exec_path} mr,
  include if exists <local/firefox>
}
PROFILE
    apparmor_parser -r /etc/apparmor.d/ai-firefox-bin
fi
