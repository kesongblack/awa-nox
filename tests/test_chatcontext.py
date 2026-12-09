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
for i in range(cc.USAGE_MAX_LINES * 5 // 4 + 5):
    cc.record_usage(u, "talk", [{"role": "user", "content": "x" * (i + 3)}])
lines = (u / "usage.jsonl").read_text(encoding="utf-8").splitlines()
check("the usage file is trimmed back to its limit once it passes the slack", cc.USAGE_MAX_LINES <= len(lines) <= cc.USAGE_MAX_LINES * 5 // 4)
rep = cc.usage_report(u, last=10)
check("the report gives average, max and last", rep["count"] == 10 and rep["max_tokens"] >= rep["avg_tokens"] and rep["last_tokens"] == rep["max_tokens"])
check("no usage yet reports zero", cc.usage_report(work / "none") == {"count": 0})

# ---- fixes of 7 Dec ----
# 1. more than one batch waiting: nothing is skipped
dd = work / "batch"
many = [turn(i, "user", "t%d" % i) for i in range(40)]
seen = []
cc.fold(dd, many, lambda m: seen.append(m[1]["content"]) or "note %d" % len(seen))
sent = "\n".join(seen)
check("40 waiting turns are folded in two calls, none skipped", len(seen) == 2 and all(("User: t%d\n" % i) in sent + "\n" for i in range(40)))
check("the note records the newest folded turn", cc.load_summary(dd)["upto"] == many[-1]["ts"])
# a failure in the second batch keeps the first
seen.clear(); calls_n = [0]
def half(m):
    calls_n[0] += 1
    if calls_n[0] == 2: raise RuntimeError("down")
    return "first half"
dh = work / "half"
cc.fold(dh, many, half)
check("a failure part-way keeps the folded part and retries the rest later", cc.load_summary(dh)["upto"] == many[29]["ts"] and cc.load_summary(dh)["text"] == "first half")
# 2. turns without a timestamp
dn = work / "nots"
mixed = [turn(0, "user", "a"), {"role": "user", "content": "no stamp"}, turn(2, "assistant", "b")]
got = []
cc.fold(dn, mixed, lambda m: got.append(m[1]["content"]) or "n")
check("a turn without a timestamp is folded", "no stamp" in got[0])
cc.fold(dn, mixed, lambda m: got.append(m[1]["content"]) or "n")
check("and not folded twice", len(got) == 1)
# 3. privacy label
dl = work / "label"
cc.fold(dl, [dict(turn(0, "user", "x"), label="cloud-allowed")], lambda m: "n1")
check("a note from cloud-allowed turns is cloud-allowed", cc.summary_label(dl) == cc.CLOUD)
cc.fold(dl, [dict(turn(0, "user", "x"), label="cloud-allowed"), dict(turn(1, "user", "secret"), label="local-only")], lambda m: "n2")
check("one local-only turn makes the note local-only", cc.summary_label(dl) == cc.LOCAL and cc.summary_message(dl)["label"] == cc.LOCAL)
cc.fold(dl, [dict(turn(i, "user", "x"), label="cloud-allowed") for i in range(5)], lambda m: "n3")
check("and it stays local-only after more cloud turns", cc.summary_label(dl) == cc.LOCAL)
du = work / "unlabelled"
cc.fold(du, [turn(0, "user", "x")], lambda m: "n")
check("a turn without a label counts as local-only", cc.summary_label(du) == cc.LOCAL)
check("no note means nothing to protect", cc.summary_label(work / "nonote") == cc.CLOUD)
# 4. pinned user note
dp = work / "pinned"
cc.save_summary(dp, "Boss is Ma'am Reyes. Never schedule Fridays.", "", edited=True)
prompts = []
cc.fold(dp, [turn(0, "user", "new info")], lambda m: prompts.append(m[1]["content"]) or "Working on the memo.")
s_ = cc.load_summary(dp)
check("the user's note is kept word for word", s_["pinned"] == "Boss is Ma'am Reyes. Never schedule Fridays." and s_["text"].startswith("Boss is Ma'am Reyes."))
check("the model's part is added after it", s_["text"].endswith("Working on the memo."))
check("the model is told the user's note is fixed", "do not repeat it" in prompts[0])
# 5. budget from the window
check("budget grows with the window", cc.budget_for(16384) > cc.budget_for(8192) > cc.budget_for(4096))
check("budget never drops below the floor", cc.budget_for(1000, system_chars=50000) == 2000)
check("no window known keeps the old budget", cc.budget_for(None) == cc.BUDGET_CHARS)
# 6. system turns are not called Nox
dsys = work / "sys"
ps = []
cc.fold(dsys, [dict(turn(0, "system", "tool output"))], lambda m: ps.append(m[1]["content"]) or "n")
check("system turns are labelled App, not Nox", "App: tool output" in ps[0])
check("fold returns what it stored", cc.fold(work / "ret", [turn(0, "user", "x")], lambda m: "z" * 5000) == cc.load_summary(work / "ret")["text"])

print("\n%d passed, %d failed" % (ok, fail)); sys.exit(1 if fail else 0)
