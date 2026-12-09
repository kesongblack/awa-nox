#!/bin/bash
# Build the Vue front end and publish it (the Python server serves ~/awa/static).
set -e
export NVM_DIR="$HOME/.nvm"; [ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh"
cd ~/awa/ui && npx vite build
rm -rf ~/awa/static.new && cp -r dist ~/awa/static.new
[ -d ~/awa/static-legacy ] || cp -r ~/awa/static ~/awa/static-legacy   # first time only: keep the old front end
rm -rf ~/awa/static && mv ~/awa/static.new ~/awa/static
echo "front end published"
