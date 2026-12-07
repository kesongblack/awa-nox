"""Tests for keeping the main Nox chat small (chatcontext.py): fitting the history, the rolling note, the usage measurement.
Run: python3 test_chatcontext.py"""
import os, sys, tempfile, json
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from nox import chatcontext as cc   # noqa: E402

work = Path(tempfile.mkdtemp(prefix="awa-ctxtest-"))
ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)

def turn(i, role, text):
    return {"role": role, "content": text, "ts": "2026-12-06T10:%02d:00" % i}

# ---- a short chat is untouched ----
short = [turn(0, "user", "hi"), turn(1, "assistant", "Hello."), turn(2, "user", "what is due?"), turn(3, "assistant", "Two things.")]
kept, aside = cc.fit(short)
check("a short chat is sent as it is", kept == short and aside == [])
check("an empty history is fine", cc.fit([]) == ([], []) and cc.fit(None) == ([], []))

# ---- a long chat: oldest turns are set aside, newest kept ----
long_chat = []
for i in range(30):
    long_chat.append(turn(i, "user" if i % 2 == 0 else "assistant", ("message %d " % i) + "x" * 400))
kept, aside = cc.fit(long_chat, budget=2000, keep_last=4)
check("the newest turns are kept in order", [m["content"][:11] for m in kept][-1] == "message 29 " and len(kept) >= 4)
check("what is kept fits the budget (beyond the minimum four)", sum(len(m["content"]) for m in kept) <= 2000 + 4 * 420)
check("the oldest turns are returned, oldest first, and nothing is lost", aside + [m for m in long_chat[len(aside):]] == long_chat and aside[0]["content"].startswith("message 0 "))
check("kept and set-aside together are the whole chat", len(kept) + len(aside) == 30)

# ---- long replies are shortened, cards too ----
big = [turn(0, "user", "q"), dict(turn(1, "assistant", "a" * 5000)), dict(turn(2, "assistant", "c" * 2000), card=True)]
kept, aside = cc.fit(big, budget=100000)
check("a long reply is cut with an ellipsis", len(kept[1]["content"]) == cc.ASSISTANT_CAP and kept[1]["content"].endswith("…"))
check("a card record is cut shorter and keeps its card flag", len(kept[2]["content"]) == cc.CARD_CAP and kept[2].get("card") is True)
check("the original messages are not modified", len(big[1]["content"]) == 5000)
check("the newest turns are always kept even over the budget", len(cc.fit(big, budget=10, keep_last=3)[0]) == 3)

# ---- the rolling note ----
d = work / "chat"
check("no note at first", cc.summary_message(d) is None and cc.load_summary(d)["text"] == "")
calls = []
def llm(msgs):
    calls.append(msgs)
    return "Working on the PDMS minutes. Deadline moved to Monday."
old = [turn(i, "user" if i % 2 == 0 else "assistant", "turn %d" % i) for i in range(6)]
new = cc.fold(d, old, llm)
check("fold writes a note from the set-aside turns", new.startswith("Working on the PDMS") and cc.load_summary(d)["upto"] == old[-1]["ts"])
check("the prompt shows the turns and the empty note", "(none yet)" in calls[-1][1]["content"] and "User: turn 0" in calls[-1][1]["content"] and "Nox: turn 1" in calls[-1][1]["content"])
msg = cc.summary_message(d)
check("the note becomes one system line", msg["role"] == "system" and msg["content"].startswith(cc.SUMMARY_NOTE) and "PDMS" in msg["content"])
n = len(calls)
cc.fold(d, old, llm)
check("turns already folded are not folded twice (no model call)", len(calls) == n)
more = old + [turn(7, "user", "also add a task")]
cc.fold(d, more, llm)
check("only the new turn is sent, with the previous note", len(calls) == n + 1 and "turn 0" not in calls[-1][1]["content"] and "also add a task" in calls[-1][1]["content"] and "PDMS" in calls[-1][1]["content"])
def bad(msgs): raise RuntimeError("model down")
before = cc.load_summary(d)["text"]
cc.fold(d, more + [turn(9, "user", "later")], bad)
check("a model failure keeps the old note", cc.load_summary(d)["text"] == before)
check("an empty model answer keeps the old note", cc.fold(d, more + [turn(10, "user", "again")], lambda m: "  ") == before)
long_out = cc.fold(work / "chat2", old, lambda m: "z" * 5000)
check("a very long note is cut", len(cc.load_summary(work / "chat2")["text"]) <= cc.SUMMARY_MAX)
cc.save_summary(d, "my own note", cc.load_summary(d)["upto"], edited=True)
check("an edited note is flagged and kept as the base", cc.load_summary(d)["edited"] is True and cc.summary_message(d)["content"].endswith("my own note"))
cc.clear_summary(d)
check("clearing removes the note", cc.summary_message(d) is None)
(work / "chat3").mkdir()
(work / "chat3" / "summary.json").write_text("not json", encoding="utf-8")
check("a damaged note file is ignored", cc.load_summary(work / "chat3")["text"] == "")

# ---- measurement ----
u = work / "usage"
r = cc.record_usage(u, "quick", [{"role": "system", "content": "a" * 300}, {"role": "user", "content": "b" * 300}], ctx=16384, set_aside=2)
check("a usage row has the size and the estimate", r["chars"] == 600 and r["tokens_est"] == 200 and r["messages"] == 2 and r["set_aside"] == 2)
for i in range(cc.USAGE_MAX_LINES + 20):
    cc.record_usage(u, "talk", [{"role": "user", "content": "x" * (i + 3)}])
lines = (u / "usage.jsonl").read_text(encoding="utf-8").splitlines()
check("the usage file is trimmed to its limit", len(lines) == cc.USAGE_MAX_LINES)
rep = cc.usage_report(u, last=10)
check("the report gives average, max and last", rep["count"] == 10 and rep["max_tokens"] >= rep["avg_tokens"] and rep["last_tokens"] == rep["max_tokens"])
check("no usage yet reports zero", cc.usage_report(work / "none") == {"count": 0})

# ---- wired into the server's chat prompts ----
os.environ["AWA_DATA"] = str(work / "data")
from nox import server, files, noxledger   # noqa: E402
server.call_ollama = lambda msgs, model=None, temp=0.2: "Working on the PDMS minutes."
qd = work / "qdir"
short_hist = [turn(i, "user" if i % 2 == 0 else "assistant", "m%d" % i) for i in range(6)]
msgs, aside = server.chat_messages("SYS", short_hist, "now", qd, "quick", "x")
check("a short chat gives the same prompt as before", msgs == [{"role": "system", "content": "SYS"}] + noxledger.for_model(short_hist) + [{"role": "user", "content": "now"}] and aside == [])
check("every prompt is measured", cc.usage_report(qd)["count"] == 1)
big_hist = [turn(i % 60, "user" if i % 2 == 0 else "assistant", ("m%d " % i) + "y" * 900) for i in range(20)]
msgs, aside = server.chat_messages("SYS", big_hist, "now", qd, "quick", "x")
check("a long chat sends less than the plain last-12", sum(len(m["content"]) for m in msgs) < sum(len(m["content"]) for m in [{"content": "SYS"}] + big_hist[-12:] + [{"content": "now"}]))
check("the turns left out are handed back for the note (including those older than 12)", len(aside) >= 8 and aside[0]["content"].startswith("m0 "))
check("the newest turn is still in the prompt", msgs[-2]["content"].startswith("m19 ") and msgs[-1]["content"] == "now")
server.fold_in_background(qd, aside, "x")
import time as _t
for _ in range(50):
    if cc.load_summary(qd)["text"]: break
    _t.sleep(0.1)
check("the note is written in the background", cc.load_summary(qd)["text"].startswith("Working on the PDMS"))
msgs, aside2 = server.chat_messages("SYS", big_hist, "now", qd, "quick", "x")
check("the next prompt carries the note as one system line", msgs[1]["role"] == "system" and msgs[1]["content"].startswith(cc.SUMMARY_NOTE))
s0 = files.load_settings(); s0["compact_chat"] = False; files.save_settings(s0)
msgs, aside3 = server.chat_messages("SYS", big_hist, "now", qd, "quick", "x")
check("compact_chat off gives the old prompt (last 12, no note)", aside3 == [] and len(msgs) == 14 and msgs[1]["content"].startswith("m8 "))
s0["compact_chat"] = True; files.save_settings(s0)
(qd / "chat.jsonl").write_text(json.dumps({"role": "user", "content": "hi", "ts": "2026-12-06T10:00:00"}) + "\n", encoding="utf-8")
server.quick_clear(qd)
check("starting a new conversation clears the note", cc.summary_message(qd) is None)

print("\n%d passed, %d failed" % (ok, fail)); sys.exit(1 if fail else 0)
