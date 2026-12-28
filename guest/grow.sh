#!/bin/bash
# Only the ext4 root layout shipped by our Ubuntu cloud image is supported.
set -euo pipefail
[[ "$EUID" == 0 && -f /etc/aibox-guest && -b /dev/vda1 ]]
[[ $(findmnt -n -o SOURCE /) == /dev/vda1 && $(findmnt -n -o FSTYPE /) == ext4 ]]
output=$(LC_ALL=C growpart /dev/vda 1 2>&1) || [[ "$output" == NOCHANGE:* ]] || { echo "$output" >&2; exit 1; }
resize2fs /dev/vda1
df -h /
