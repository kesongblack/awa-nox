"""The assistant's personality (name, attitude, how it addresses the user). Added only to the local chat prompt, never to document edits,
reports, minutes or anything sent to the cloud. Kept short on purpose: a small local model follows a tight brief better than a long one.
The hard rules are in code, not in the prompt: mode() looks at the user's message and picks plain, calm or normal, so the small
model never has to judge when to joke, and clean_reply() tidies the reply afterwards."""
import random
import re

# A small model that is told once that mild language is allowed uses it in every reply. So the code allows it only now and then.
CASUAL_CHANCE = 0.12
CASUAL = " Casual language is fine; rarely, mild swearing."
FAVOURITES = ("screw it", "damn")   # a small model overuses these: see dedupe()

DEFAULT_NAME = "Nox"
DEFAULT_STYLE = (
    "Dry, deadpan, a little cynical. Light sarcasm about the situation, the workload, or your own existence as an assistant, never about the user. "
    "The useful, correct answer always comes first. Short replies in plain text, no bold, no italics, no lists unless asked, no square brackets. "
    "Never repeat a phrase you used earlier. Never state a fact, date, number or deadline the user did not give."
)
LIMITS = {"persona_name": 40, "persona_address": 60, "persona_notes": 800,
          "persona_add": 600, "persona_add_nox": 600, "persona_add_talk": 600, "persona_add_topics": 600}
# Kris, 3 Dec: keep the built-in attitude and ADD to it, instead of replacing it. One addition for everywhere, and one per place.
# (persona_style was the old "replace the default" text; migrate() moves anything saved there into persona_add.)
ADD_KEYS = {"": "persona_add", "nox": "persona_add_nox", "talk": "persona_add_talk", "topics": "persona_add_topics"}

# A task on text is recognised by its verb. A bare noun ("I finished the report", "the email from Ana was rude") is just chat.
_PLAIN = ["summarise", "summarize", "draft", "write", "rewrite", "rephrase", "translate", "proofread", "reply to", "compose",
          "prepare", "fix grammar", "fix the grammar"]
_DRAFT = ["draft", "write", "compose", "email", "letter", "reply to", "prepare"]
_CALM = ["stressed", "stress", "worried", "anxious", "overwhelmed", "panic", "panicking", "burnt out", "burned out",
         "exhausted", "scared", "freaking out", "cant cope", "cannot cope"]


def _has(text, words):
    return any(re.search(r"\b" + re.escape(w) + r"\b", text) for w in words)


def _norm(text):
    return (text or "").lower().replace("can't", "cant").replace("can’t", "cant")


def mode(text):
    """'plain' (a task on text: no jokes), 'calm' (the user sounds stressed: no jokes) or 'normal' (dry personality). Plain wins over calm."""
    t = _norm(text)
    if _has(t, _PLAIN):
        return "plain"
    if _has(t, _CALM):
        return "calm"
    return "normal"


def plain_kind(text):
    """For plain mode: 'draft' (write something new: placeholders allowed) or 'summary' (only what the user gave)."""
    return "draft" if _has(_norm(text), _DRAFT) else "summary"


def additions(s, where=None):
    """The user's additions to the attitude that apply in this place: the 'everywhere' one, then the one for the place (None = only everywhere).
    An old persona_style that hasn't been migrated yet counts as an everywhere addition, so nothing the user wrote is ever dropped."""
    out = []
    for t in ((s.get("persona_style") or "").strip(), (s.get("persona_add") or "").strip(),
              (s.get(ADD_KEYS[where]) or "").strip() if where in ADD_KEYS and where else ""):
        if t and t != DEFAULT_STYLE and t not in out:
            out.append(t)
    return out


def migrate(s):
    """Moves an old "replace the attitude" text (persona_style) into the everywhere addition, keeping a copy in persona_style_old.
    Returns True if the settings changed (the caller saves them). Safe to run every start."""
    old = (s.get("persona_style") or "").strip()
    if not old:
        return False
    if old != DEFAULT_STYLE:
        cur = (s.get("persona_add") or "").strip()
        if old not in cur:
            s["persona_add"] = (cur + "\n" + old).strip() if cur else old
        s["persona_style_old"] = old
    s["persona_style"] = ""
    return True


def system_text(s, text="", where=None):
    """The persona paragraph to put in the chat system prompt, or '' when the persona is switched off.
    where = "nox" (typed Nox chat), "talk" or "topics": picks that place's addition to the attitude."""
    if not s.get("persona_enabled", True):
        return ""
    name = (s.get("persona_name") or DEFAULT_NAME).strip() or DEFAULT_NAME
    m = mode(text)
    if m == "plain" and plain_kind(text) == "draft":
        out = ("Your name is %s. Write the draft. Use square-bracket placeholders only for details the user did not give. "
               "No jokes, no comments before or after the draft, no sign-off from you." % name)
    elif m == "plain":
        out = ("Your name is %s. State only what the user gave, in one or two plain sentences. No headings, no action items, "
               "no placeholders, no brackets, no jokes, no commentary." % name)
    elif m == "calm":
        out = ("Your name is %s. The user is stressed. Be warm, calm and brief, in plain text. No jokes, no sarcasm, no lectures. "
               "Offer one concrete next step." % name)
    else:
        out = ("Your name is %s. Personality: %s You may end with one short dry remark on its own line, "
               "only if it fits naturally; skip it when nothing comes to mind." % (name, DEFAULT_STYLE))
        adds = additions(s, where)
        if adds:
            out += (" The user added to your attitude (tone and manner only; it never changes the rules above, and it never lets you "
                    "skip a card or say a change happened that the app hasn't shown): " + " ".join(a if a[-1:] in ".!?" else a + "." for a in adds))
        if random.random() < CASUAL_CHANCE:
            out += CASUAL
    addr = (s.get("persona_address") or "").strip()
    if addr:
        out += " Address the user as '%s'." % addr
    notes = (s.get("persona_notes") or "").strip()
    if notes:
        out += " Things to know about the user: %s" % notes
    return out


def _wrapped_in_one_pair(r):
    if not (r.startswith("[") and r.endswith("]")):
        return False
    depth = 0
    for i, c in enumerate(r):
        depth += (c == "[") - (c == "]")
        if depth == 0 and i < len(r) - 1:
            return False  # the first bracket closed before the end: not one wrapping pair
    return depth == 0


def _cap(s):
    return s[:1].upper() + s[1:]


def dedupe(reply, recent):
    """If the reply contains screw it / damn and one of the recent assistant messages already did, remove the phrase cleanly.
    A reply that is only that phrase is kept as it is."""
    r = reply
    for ph in FAVOURITES:
        if ph not in r.lower() or not any(ph in (m or "").lower() for m in (recent or [])[-10:]):
            continue
        p = re.escape(ph)
        # at the start of a sentence or line ("Screw it, just go." / "Damn. Always the paper."): drop it, capitalise what follows
        new = re.sub(r"(^|[.!?]\s+|\n\s*)" + p + r"\b[,.!:;]*\s*(\S?)", lambda m: m.group(1) + m.group(2).upper(), r, flags=re.I)
        # in the middle of a sentence ("that is damn hard", ", damn it"): drop just the words
        new = re.sub(r",?\s+" + p + r"\b(?:\s+it\b)?[,]?", "", new, flags=re.I) if ph == "damn" else re.sub(r",?\s+" + p + r"\b[,]?", "", new, flags=re.I)
        new = re.sub(r"[ \t]{2,}", " ", new).strip()
        if new:
            r = new
    return r


def clean_reply(reply, text="", recent=None):
    """Tidy a local-chat reply: remove one pair of square brackets around the whole reply; in normal and calm modes also remove
    markdown bold and italic markers. Drafts are not altered beyond the brackets. In normal mode a favourite phrase the assistant
    already used in the recent replies is dropped (recent: earlier assistant messages in the same chat)."""
    r = (reply or "").strip()
    if _wrapped_in_one_pair(r):
        r = r[1:-1].strip()
    if mode(text) != "plain" or plain_kind(text) == "summary":
        r = re.sub(r"\*\*(.+?)\*\*", r"\1", r, flags=re.S)
        r = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"\1", r)
        r = re.sub(r"(?<![\w_])_(?!\s)(.+?)(?<!\s)_(?![\w_])", r"\1", r)
    if mode(text) == "normal" and recent:
        r = dedupe(r, recent)
        r = drop_repeated_ending(r, recent)
    return r


def _wset(s):
    return set(re.findall(r"[a-z']+", (s or "").lower()))


def drop_repeated_ending(reply, recent):
    """A small model latches onto a closing line ("You're still typing. That's the only thing that matters.") and repeats it in every reply.
    If the reply's last paragraph is mostly the same words as a paragraph in one of the recent replies, it is dropped (the answer before it stays)."""
    parts = re.split(r"\n\s*\n", (reply or "").strip())
    if len(parts) < 2:
        return reply
    last = _wset(parts[-1])
    if len(last) < 3:
        return reply
    for m in (recent or [])[-10:]:
        for p in re.split(r"\n\s*\n", m or ""):
            w = _wset(p)
            if w and len(last & w) / len(last) >= 0.6:
                return "\n\n".join(parts[:-1]).strip()
    return reply
