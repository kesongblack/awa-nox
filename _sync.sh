#!/bin/bash
# copy source files from the Windows folder into ~/awa (then run what is passed as arguments)
cd ~/awa || exit 1
for f in "$@"; do cp "/mnt/c/Users/rocal/test/awa/$f" "$f" || echo "copy failed: $f"; done
