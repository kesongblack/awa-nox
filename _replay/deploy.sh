#!/bin/bash
set -e
B=/tmp/bak-find-subtask; mkdir -p $B/ui/src/lib $B/ui/src/components
cd ~/awa
for f in server.py noxactions.py noxledger.py test_ledger.py test_intent.mjs ui/src/lib/taskintent.js ui/src/components/QuickNox.vue ui/src/components/TalkScreen.vue; do
  cp "$f" "$B/$f"; tr -d '\r' < "/mnt/c/Users/rocal/test/awa/$f" > "$f"
done
python3 -c "import ast,sys; [ast.parse(open(f).read()) for f in ('server.py','noxactions.py','noxledger.py')]" && echo syntax ok
bash ~/awa/deploy-ui.sh 2>&1 | tail -3
systemctl --user restart awa.service; sleep 4; systemctl --user is-active awa.service
curl -s -o /dev/null -w "http %{http_code}\n" localhost:8780/
