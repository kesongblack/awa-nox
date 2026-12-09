#!/bin/bash
# Go back to the previous (pre-Vue) front end.
set -e
[ -d ~/awa/static-legacy ] || { echo "no legacy front end saved"; exit 1; }
rm -rf ~/awa/static && cp -r ~/awa/static-legacy ~/awa/static
echo "legacy front end restored"
