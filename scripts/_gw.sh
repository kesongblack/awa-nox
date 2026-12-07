#!/bin/bash
cd ~/awa || exit 1
for f in "$@"; do mkdir -p "$(dirname "$f")"; tr -d '\r' < "/mnt/c/Users/rocal/test/awa/$f" > "$f"; done
