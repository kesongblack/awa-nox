#!/bin/bash
# runs the Python suites on a scratch copy: .py from the Windows source, big folders linked read-only from ~/awa, throwaway data dir
rm -rf /tmp/awa-fixtest && mkdir -p /tmp/awa-fixtest/ui
for e in ~/awa/*; do n=$(basename "$e"); [ "$n" = ui ] && continue; case "$n" in *.py) ;; *) ln -s "$e" "/tmp/awa-fixtest/$n";; esac; done
for e in ~/awa/ui/*; do n=$(basename "$e"); [ "$n" = src ] && continue; ln -s "$e" "/tmp/awa-fixtest/ui/$n"; done
cp -a /mnt/c/Users/rocal/test/awa/ui/src /tmp/awa-fixtest/ui/src
cd /mnt/c/Users/rocal/test/awa && for f in *.py; do tr -d '\r' < "$f" > "/tmp/awa-fixtest/$f"; done
cd /tmp/awa-fixtest && export AWA_DATA=/tmp/awa-fixtest-data && mkdir -p $AWA_DATA
TESTS="$*"; [ -z "$TESTS" ] && TESTS=$(ls test_*.py)
for t in $TESTS; do printf "%s: " "$t"; timeout 900 python3 "$t" 2>&1 | tail -1; done
