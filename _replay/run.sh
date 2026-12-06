#!/bin/bash
export NVM_DIR="$HOME/.nvm"; . "$NVM_DIR/nvm.sh" >/dev/null 2>&1
CUT="${CUT:-2026-12-03T16:43:45}" bash /mnt/c/Users/rocal/test/awa/_replay/setup.sh
cd /tmp && AWA_DATA=/tmp/awa-replay python3 /mnt/c/Users/rocal/test/awa/_replay/replay.py "$@"
