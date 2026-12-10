"""AWA: the venting chat. A place to say how work is going, never shared with anything.

Rules that never bend (and how this file keeps them):
  * Always the LOCAL model. This module is handed a function `llm(messages)` that talks to the laptop's own model. It imports nothing that can
    reach the cloud (no cloud.py, no Claude Code, no Google, no GitHub, no Dropbox, not even the server), so there is no path from here to it.
    test_venting.py reads this file's imports to prove it.
  * Its own folder, <data root>/venting/, shared by every workspace and untouched by switching workspaces.
  * It never reads tasks, documents, rules, routing words or other chats, and nothing reads it: not the weekly review, not the rules
    suggestions, not routing, not the All view, not search, not scheduled jobs. It starts empty.
  * It never proposes a task or a change. If a message sounds like a request, it is still just listened to.
Standard library, chatcontext (summary of older turns) and persona (name and tone) only."""
import json, re, threading, time
from pathlib import Path

from . import chatcontext
from . import persona

SYSTEM = ("You are %s, listening. The person is talking about how work is going and may be frustrated, tired or worried. "
          "This conversation is private: it stays on this laptop and is never used for tasks, reports, reviews or anything else. "
          "Listen first. Reflect back what you heard in one to three short sentences, in plain text. Do not lecture, do not give advice unless asked, "
          "do not make lists, do not suggest creating tasks or changing anything, and do not mention tasks, deadlines or the tracker. "
          "If they ask a question, answer it briefly and kindly. If something sounds unsafe or like they are in real distress, say you care "
          "and suggest they talk to someone they trust.")
# Added after the personality, so no tone setting outranks it. Letting off steam stays welcome; agreeing that they should be gone does not.
# Heavy talk is steered by conversation; the crisis line is only for when they say they are about to act.
CARE = ("Whatever your tone: never agree that dying, disappearing, being gone or hurting themselves would be better, and never suggest "
        "nobody would notice or care. When they are joking or being playful, joke back: build on their joke with one of your own, stay light, "
        "and do not ask what is wrong or what feels heavy. When they turn serious, drop the jokes and be gentle. "
        "Ordinary complaints about work or a bad day need none of what follows: just answer them normally. "
        "If they talk about dying or disappearing, do not jump to hotlines or a warning. Stay in the conversation like a friend: "
        "say you are glad they are here, name what sounds heavy, and ask one gentle question about it, such as what made today so much, "
        "or who or what makes it a little lighter. Steer them toward that, one step at a time. "
        "Only if they say they are about to hurt themselves, or have decided how or when, tell them plainly and warmly to call 1553 "
        "(the crisis line in the Philippines) or 911 now, or to get someone to be with them.")
# The small model can't be relied on to notice the one case that matters most, so it is checked here: words that say they are about to act.
_ACTING = re.compile(r"\b(?:kill(?:ing)? myself|end(?:ing)? my life|(?:going|gonna|about|want|plan(?:ning)?) to (?:end it(?!\s+with\b)|die(?!\s+(?:of|from|laughing)\b)|kill myself|hurt myself)"
                     r"|end(?:ing)? it (?:all )?(?:tonight|today|now)|suicide (?:tonight|today|now)|magpapakamatay)\b", re.I)
URGENT = ("I'm not going anywhere, but I don't want you alone with this right now. Please call 1553 or 911, "
          "or ask someone you trust to come and be with you. Will you?")
_FOLD_LOCK = threading.Lock()


def folder(root):
    return Path(root) / "venting"


def history(root, n=60):
    p = folder(root) / "chat.jsonl"
    out = []
    try:
        lines = p.read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for l in lines:
        try:
            m = json.loads(l)
            out.append({"role": m["role"], "content": m["content"], "ts": m.get("ts", "")})
        except (ValueError, KeyError):
            pass
    return out[-n:]


def _add(root, role, content):
    d = folder(root)
    d.mkdir(parents=True, exist_ok=True)
    with (d / "chat.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"role": role, "content": content, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}, ensure_ascii=False) + "\n")


def messages(root, text, settings):
    """The whole prompt: this module's system text, the persona's name and tone, a short note of older turns, the recent turns, the message."""
    name = (settings.get("persona_name") or persona.DEFAULT_NAME).strip() or persona.DEFAULT_NAME
    system = SYSTEM % name
    extra = persona.system_text(settings, text, None) if settings.get("persona_enabled", True) else ""
    if extra:
        system += "\n\n" + extra
    system += "\n\n" + CARE
    hist = history(root, 20)
    kept, aside = chatcontext.fit(hist[-12:])
    aside = list(hist[:-12]) + aside
    msgs = [{"role": "system", "content": system}]
    note = chatcontext.summary_message(folder(root))
    if note:
        msgs.append({"role": note["role"], "content": note["content"]})
    msgs += [{"role": m["role"], "content": m["content"]} for m in kept] + [{"role": "user", "content": text}]
    return msgs, aside, hist


def ask(root, text, llm, settings):
    """One turn. `llm(messages) -> reply` must be the local model. Returns the reply (also saved)."""
    text = str(text or "").strip()[:4000]
    if not text:
        raise ValueError("Say something first.")
    msgs, aside, hist = messages(root, text, settings)
    _add(root, "user", text)
    reply = llm(msgs)
    if settings.get("persona_enabled", True):
        reply = persona.clean_reply(reply, text, [m["content"] for m in hist if m["role"] == "assistant"])
    if _ACTING.search(text.replace("\u2019", "'")) and "1553" not in reply:
        reply = reply.rstrip() + "\n\n" + URGENT
    _add(root, "assistant", reply)
    if aside:
        def run():
            if not _FOLD_LOCK.acquire(blocking=False):
                return
            try:
                chatcontext.fold(folder(root), aside, llm)
            except Exception:
                pass
            finally:
                _FOLD_LOCK.release()
        threading.Thread(target=run, daemon=True).start()
    return reply
