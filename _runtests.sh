#!/bin/bash
cd ~/awa || exit 1
for t in test_*.py; do
  printf "%s: " "$t"
  timeout 600 python3 "$t" 2>&1 | tail -1
done
