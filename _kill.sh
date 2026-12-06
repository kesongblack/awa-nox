#!/bin/bash
for p in $(pgrep -f "python3 server.py"); do
  if tr '\0' '\n' < /proc/$p/environ 2>/dev/null | grep -q '^AWA_PORT=8795$'; then kill $p && echo "stopped throwaway $p"; fi
done
rm -rf /tmp/awa-x
