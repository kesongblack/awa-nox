#!/bin/bash
ask() {
  cid="t$RANDOM$RANDOM"
  curl -s -X POST localhost:8791/api/quick/tasks -H 'Content-Type: application/json' -d "{\"cid\":\"$cid\",\"text\":\"$1\",\"topic\":\"Dev\"}" > /dev/null
  for i in $(seq 1 60); do
    r=$(curl -s localhost:8791/api/chatjob/$cid)
    case "$r" in *'"status": "done"'*|*'"status": "error"'*) echo "$1 => $r"; return;; esac
    sleep 1
  done
  echo "timeout: $1"
}
ask "Please add a task to submit the monthly compliance report to the regulator by next Friday, high priority"
ask "remind me to call Maria about the invoice"
ask "what is on my plate today?"
