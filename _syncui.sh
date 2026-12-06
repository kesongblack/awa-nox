#!/bin/bash
cp -r /mnt/c/Users/rocal/test/awa/ui/src/. ~/awa/ui/src/ && cd ~/awa && ./deploy-ui.sh 2>&1 | grep -v "^dist" | head -25
