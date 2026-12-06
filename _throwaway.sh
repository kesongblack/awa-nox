#!/bin/bash
# throwaway instance on port 8795 with its own empty data folder (never touches the real data or PIN)
for p in $(pgrep -f "python3 server.py"); do
  if tr '\0' '\n' < /proc/$p/environ 2>/dev/null | grep -q '^AWA_PORT=8795$'; then kill $p; fi
done
sleep 1
rm -rf /tmp/awa-x && mkdir -p /tmp/awa-x
cp ~/AWA-data/onlyoffice.json /tmp/awa-x/ 2>/dev/null
cd ~/awa || exit 1
AWA_OO_BRIDGE_PORT=8792 AWA_DROP=/tmp/awa-x-drop AWA_DATA=/tmp/awa-x AWA_PORT=8795 nohup python3 server.py > /tmp/awa-x.log 2>&1 &
sleep 3
curl -s -X POST localhost:8795/api/topic -H 'Content-Type: application/json' -d '{"name":"Compliance"}' | head -c 100; echo
curl -s -X POST localhost:8795/api/topic -H 'Content-Type: application/json' -d '{"name":"Dev"}' | head -c 100; echo
