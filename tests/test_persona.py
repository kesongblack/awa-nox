"""Tests for the assistant's personality: it is in the local chat prompt only, and the settings are validated.
Run: python3 test_persona.py"""
import os, sys, tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-personatest-", dir=str(Path.home())))
os.environ["AWA_DATA"] = str(work / "data")
from nox import server, files, persona   # noqa: E402

ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)

seen = []
server.call_ollama = lambda msgs, model=None, temp=0.2: (seen.append(msgs), "ok")[1]
server.save_topics([{"name": "T", "label": "", "tasks": []}]) if hasattr(server, "save_topics") else None

d = files.load_settings()
check("the persona is on by default and called Nox", d["persona_enabled"] is True and d["persona_name"] == "Nox")
check("the default text names her and says the work comes first", "Nox" in persona.system_text(d, "hi") and "answer always comes first" in persona.system_text(d, "hi"))
check("mode: summarise and draft are plain", persona.mode("summarise: meeting moved to Friday") == "plain" and persona.mode("can you draft a polite reminder to the team about timesheets") == "plain")
check("mode: stressed is calm", persona.mode("I am stressed, the audit is tomorrow") == "calm")
check("mode: hi is normal", persona.mode("hi") == "normal" and persona.mode("the printer is jammed again") == "normal")
check("mode: plain wins over calm", persona.mode("I'm stressed, please summarise this") == "plain")
check("no quoted example sentence in the default style", "'" not in persona.DEFAULT_STYLE and '"' not in persona.DEFAULT_STYLE)
check("calm and plain texts do not invite jokes", all("remark" not in persona.system_text(d, m) and "quip" not in persona.system_text(d, m) for m in ("I am stressed", "summarise this")))
check("normal text invites at most one remark", "one short dry remark" in persona.system_text(d, "hi"))
check("mode: bare nouns are chat, task verbs are plain", persona.mode("I finished the report") == "normal" and persona.mode("the email from Ana was rude") == "normal" and persona.mode("draft an email to Ana") == "plain" and persona.mode("meeting in 5 minutes") == "normal")
check("plain splits into draft and summary", persona.plain_kind("draft an email to Ana") == "draft" and persona.plain_kind("summarise: meeting moved to Friday") == "summary")
check("summary prompt allows no placeholders or brackets", "no placeholders" in persona.system_text(d, "summarise this") and "square-bracket placeholders" not in persona.system_text(d, "summarise this"))
check("draft prompt allows placeholders only for missing details", "only for details the user did not give" in persona.system_text(d, "draft an email"))
persona.CASUAL_CHANCE = 1
check("casual language can be allowed (without naming phrases), normal mode only", "mild swearing" in persona.system_text(d, "hi") and "mild swearing" not in persona.system_text(d, "I am stressed") and "mild swearing" not in persona.system_text(d, "draft an email"))
persona.CASUAL_CHANCE = 0
check("by default the prompt does not mention it", "mild swearing" not in persona.system_text(d, "hi"))
persona.CASUAL_CHANCE = 0.12
check("the prompt never names screw it or damn", "screw it" not in persona.system_text(d, "hi").lower() and "damn" not in (persona.DEFAULT_STYLE + persona.CASUAL).lower())
used = ["Screw it, just do it."]
check("dedupe: a leading phrase is dropped and the next letter capitalised", persona.dedupe("Screw it, just do the one that hurts.", used) == "Just do the one that hurts.")
check("dedupe: 'Screw it.' as its own sentence goes", persona.dedupe("Send the invoices. Screw it. They are overdue.", used) == "Send the invoices. They are overdue.")
check("dedupe: a first use is kept", persona.dedupe("Screw it, just go.", ["Fine."]) == "Screw it, just go.")
check("dedupe: a reply that is only the phrase is kept", persona.dedupe("Screw it.", used) == "Screw it.")
check("dedupe: damn works the same way", persona.dedupe("Damn, that is hard. Try again.", ["Damn paper."]) == "That is hard. Try again.")
check("dedupe: only the last 10 replies count", persona.dedupe("Screw it, go.", ["Screw it, x."] + ["ok"] * 10) == "Screw it, go.")
check("clean_reply applies dedupe in normal mode only", persona.clean_reply("Screw it, go.", "hi", used) == "Go." and persona.clean_reply("Screw it, go.", "draft a note", used) == "Screw it, go.")
check("clean: a summary loses bold too", persona.clean_reply("Moved to **Friday**", "summarise: x") == "Moved to Friday")
check("clean: a reply wrapped in one pair of brackets is unwrapped", persona.clean_reply("[Meeting moved to Friday.]", "summarise: x") == "Meeting moved to Friday.")
check("clean: inner placeholders are kept", persona.clean_reply("Hi [Name], see [Link].", "draft a note") == "Hi [Name], see [Link].")
check("clean: normal mode loses bold and italics", persona.clean_reply("**Do** this *now* and snake_case stays", "hi") == "Do this now and snake_case stays")
check("clean: a draft keeps its formatting", persona.clean_reply("**Subject:** hi", "draft an email") == "**Subject:** hi")
check("switched off gives nothing", persona.system_text({**d, "persona_enabled": False}) == "")
t = persona.system_text({**d, "persona_address": "Kris", "persona_notes": "I am in compliance", "persona_name": "Vex"})
check("name, address and notes are included", "Vex" in t and "'Kris'" in t and "compliance" in t)

try:
    server.ask_hermes("T", "hi")
    sysmsg = seen[-1][0]["content"]
    check("local chat gets the persona", "Your name is Nox" in sysmsg)
    server.ask_hermes("T", "hi", llm=lambda m: (seen.append(m), "cloud")[1])
    check("the cloud route never gets it", "Your name is" not in seen[-1][0]["content"])
except Exception as e:
    check("chat test ran (%s)" % e, False)
check("document questions never get it", "Your name is" not in server.ASK_SYSTEM and "Your name is" not in getattr(server.jobs, "SYSTEM", ""))
print("\n%d passed, %d failed" % (ok, fail)); sys.exit(1 if fail else 0)
