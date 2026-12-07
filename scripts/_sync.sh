#!/bin/bash
# copy source files from the Windows folder into ~/awa (paths are relative to the project folder, e.g. nox/server.py tests/test_nox.py)
cd ~/awa || exit 1
for f in "$@"; do mkdir -p "$(dirname "$f")"; cp "/mnt/c/Users/rocal/test/awa/$f" "$f" || echo "copy failed: $f"; done
