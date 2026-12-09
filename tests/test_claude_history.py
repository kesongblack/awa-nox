"""Self-test for claude_history.py using made-up session files. Run: python3 test_claude_history.py"""
import json, os, shutil, sys
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nox import claude_history as ch

root = Path.home() / "awa-cctest"
shutil.rmtree(root, ignore_errors=True)
proj = root / "-home-me-projects-shop"
proj.mkdir(parents=True)
ch.sources = lambda: [("Ubuntu", root)]

SID = "11111111-2222-3333-4444-555555555555"
lines = [
    {"type": "mode"}, {"type": "file-history-snapshot", "snapshot": {}},
    {"type": "user", "timestamp": "2026-11-01T10:00:00Z", "cwd": "/home/me/projects/shop", "gitBranch": "main",
     "message": {"role": "user", "content": "Fix the login bug on Safari\n<system-reminder>secret reminder</system-reminder>"}},
    {"type": "assistant", "timestamp": "2026-11-01T10:00:05Z", "message": {"role": "assistant", "content": [{"type": "thinking", "thinking": "hmm"}]}},
    {"type": "assistant", "timestamp": "2026-11-01T10:00:06Z", "message": {"role": "assistant", "content": [{"type": "text", "text": "Looking at the code."}, {"type": "tool_use", "name": "Read", "input": {"file": "x"}}]}},
    {"type": "user", "timestamp": "2026-11-01T10:00:07Z", "message": {"role": "user", "content": [{"type": "tool_result", "content": "HUGE TOOL OUTPUT"}]}},
    {"type": "assistant", "timestamp": "2026-11-01T10:00:09Z", "message": {"role": "assistant", "content": [{"type": "text", "text": "Found it: the cookie flag."}]}},
    {"type": "user", "timestamp": "2026-11-01T10:01:00Z", "isMeta": True, "message": {"role": "user", "content": "meta injected"}},
    {"type": "user", "timestamp": "2026-11-01T10:01:10Z", "isSidechain": True, "message": {"role": "user", "content": "sub-agent chatter"}},
    {"type": "user", "timestamp": "2026-11-01T10:02:00Z", "message": {"role": "user", "content": "<command-name>/clear</command-name>"}},
    {"type": "user", "timestamp": "2026-11-01T10:03:00Z", "message": {"role": "user", "content": "Thanks, ship it"}},
    {"type": "assistant", "timestamp": "2026-11-01T10:03:05Z", "message": {"role": "assistant", "content": "Done. Merged."}},
    {"type": "ai-title", "aiTitle": "Fix Safari login cookie"},
    "not json at all",
]
with open(proj / (SID + ".jsonl"), "w", encoding="utf-8") as f:
    for l in lines:
        f.write((json.dumps(l) if isinstance(l, dict) else l) + "\n")
(proj / "empty.jsonl").write_text('{"type":"mode"}\n')

ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)

ss = ch.list_sessions()
check("one real conversation listed (empty one skipped)", len(ss) == 1 and ss[0]["id"] == SID)
s = ss[0]
check("title from the ai-title entry", s["title"] == "Fix Safari login cookie")
check("project from the working directory", s["project"] == "shop" and s["branch"] == "main")
check("message count: 2 typed + 2 answers (tool output, thinking, meta, sub-agent, commands excluded)", s["messages"] == 4)
check("first prompt is clean of reminders", s["first_prompt"] == "Fix the login bug on Safari")

summary, msgs, total = ch.transcript(SID)
check("transcript is trimmed to readable text", [m["role"] for m in msgs] == ["user", "assistant", "user", "assistant"] and total == 4)
joined = "\n".join(m["text"] for m in msgs)
check("tool output, thinking, reminders and meta are gone", all(x not in joined for x in ("HUGE TOOL", "hmm", "secret reminder", "meta injected", "sub-agent", "/clear")))
check("assistant parts of one message are kept", msgs[1]["text"] == "Looking at the code.\n\nFound it: the cookie flag.")
_, last2, total2 = ch.transcript(SID, last_n=2)
check("last N messages", [m["text"] for m in last2] == ["Thanks, ship it", "Done. Merged."] and total2 == 4)
md = ch.to_markdown(summary, last2, total2)
check("markdown names the project and says it is partial", md.startswith("# Fix Safari login cookie") and "last 2 of 4 messages" in md and "**You:** Thanks, ship it" in md)

for bad in ("../../etc/passwd", "", "zzzz"):
    try:
        ch.find_file(bad); check("bad id refused: %r" % bad, False)
    except (ValueError, FileNotFoundError):
        check("bad id refused: %r" % bad, True)

# cache is refreshed when the file grows
before = ch.list_sessions()[0]["messages"]
with open(proj / (SID + ".jsonl"), "a", encoding="utf-8") as f:
    f.write(json.dumps({"type": "user", "timestamp": "2026-11-02T09:00:00Z", "message": {"role": "user", "content": "One more thing"}}) + "\n")
check("cache notices a changed file", ch.list_sessions()[0]["messages"] == before + 1)

shutil.rmtree(root, ignore_errors=True)
print("\n%d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
