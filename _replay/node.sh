#!/bin/bash
export NVM_DIR="$HOME/.nvm"; . "$NVM_DIR/nvm.sh" >/dev/null 2>&1
cd /mnt/c/Users/rocal/test/awa && for f in "$@"; do node "$f" 2>&1 | tail -12; done
