#!/bin/bash
set -euo pipefail
[[ -f /etc/aibox-guest && "$EUID" == 0 && -b /dev/vda ]] || exit 64
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l
install -d -m 755 /etc/apt/keyrings
python3 -I /usr/local/lib/aibox/sources.py repositories
echo 'code code/add-microsoft-repo boolean false' | debconf-set-selections
apt-get -o Acquire::Retries=3 -o APT::Update::Error-Mode=any update
python3 -I /usr/local/lib/aibox/sources.py apps
apt-get -o DPkg::Lock::Timeout=180 -o Acquire::Retries=3 -y --with-new-pkgs --no-install-recommends upgrade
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
