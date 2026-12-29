#!/bin/bash
# Developer shortcut for guest setup. This does not update the host package.
set -euo pipefail
if [[ $# != 1 || $1 == -* ]]; then
    echo "Usage: ./update.sh NAME (reconfigure Ubuntu and tools inside an existing VM)" >&2
    exit 2
fi
cd "$(dirname "$0")"
exec ./ai --machine "$1" setup
