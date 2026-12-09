#!/bin/bash
# Run every test from the project folder (~/awa). Needs AWA_BACKUP_DIR etc. only if a test is changed to touch real folders: tests use temporary ones.
cd ~/awa || exit 1
for t in tests/test_*.py; do
  printf "%s: " "$t"
  timeout 600 python3 "$t" 2>&1 | tail -1
done
for t in tests/test_*.mjs; do
  printf "%s: " "$t"
  node "$t" 2>&1 | tail -1
done
