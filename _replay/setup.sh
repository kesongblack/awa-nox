#!/bin/bash
# fresh copy of the real data, chat cut just before Kris's first message about the Features move
rm -rf /tmp/awa-replay && cp -a ~/AWA-data /tmp/awa-replay
CUT="$CUT" python3 - <<'P'
import json, os
p = "/tmp/awa-replay/quick/chat.jsonl"
rows = [l for l in open(p, encoding="utf-8").read().splitlines() if l.strip()]
keep = [l for l in rows if json.loads(l).get("ts", "") < os.environ.get("CUT", "2026-12-03T16:43:45")]
open(p, "w", encoding="utf-8").write("\n".join(keep) + "\n")
print("chat rows kept", len(keep), "of", len(rows))
P
