#!/bin/bash
cat ~/awa/deploy-ui.sh
cd /mnt/c/Users/rocal/test/awa
for f in server.py noxactions.py noxledger.py test_ledger.py test_intent.mjs ui/src/lib/taskintent.js ui/src/components/QuickNox.vue ui/src/components/TalkScreen.vue; do
  echo "== $f $(diff <(tr -d '\r' < $f) ~/awa/$f | grep -c '^[<>]') changed lines; live mtime $(date -r ~/awa/$f +%H:%M)"
done
