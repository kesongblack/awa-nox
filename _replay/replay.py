# Replays Kris's 3 Dec messages against a COPY of the data. Usage: AWA_DATA=/tmp/awa-replay python3 replay.py
import json, os, subprocess, sys
CODE = os.environ.get("AWA_CODE", "/mnt/c/Users/rocal/test/awa"); sys.path.insert(0, CODE)
import server, noxactions, noxtasks
MSGS = [
    'How about moving that Finalize presentation feature into a new task named "Features"?',
    'It\'s on the sub-task of Weekly Monitoring. It\'s not supposed to be there, so we need to move it into a new task named "Features"',
    "No, it's not in the Regional IT Center. It should still be under PDMS",
    'The "Finalize presentation feature" sub-task? It\'s under "Weekly Monitoring" of the PDMS tho?',
]
ROUTE_JS = CODE + "/_replay/route.mjs"
model = server.MODELS[0]["id"]
only = sys.argv[1:] and [int(x) for x in sys.argv[1:]]
for i, m in enumerate(MSGS):
    if only and i not in only:
        continue
    hist = server.quick_history(10)
    route = subprocess.run(["node", ROUTE_JS, m, json.dumps(hist)], capture_output=True, text=True).stdout.strip()
    print("\n>>>", m, "\n    route:", route)
    if route == "actions":
        r = server.propose_with_reply(m, model, "quick", "actions")
        print("    said:", r.get("intro"))
        for a in ((r.get("plan") or {}).get("actions") or []):
            print("    card:", a.get("kind"), a.get("before"), "->", a.get("after"))
        print("    skipped:", r.get("skipped"))
    elif route == "tasks":
        r = server.propose_with_reply(m, model, "quick", "tasks")
        print("    said:", r.get("intro"))
    else:
        print("    reply:", server.ask_quick(m, model))
# extra: a plain question goes to the chat, which now sees groups and the named task
if os.environ.get("ASK"):
    q = os.environ["ASK"]
    print("\n>>>", q, "\n    reply:", server.ask_quick(q, model))
