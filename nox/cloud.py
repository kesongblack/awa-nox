"""AWA Stage 4: the cloud gate. THE one door through which ordinary chat and document work may leave the laptop.

Rules, all enforced here (never only in the app screens):
  1. Every item that would be sent carries a label (topic / document). Anything that is not "cloud-allowed" blocks the send.
  2. Nothing is sent until the user has seen a preview of the exact text and approved it. The text that goes out is hashed, and a send whose
     text differs from the previewed one is refused.
  3. Every send is written to cloud-log.md, with a saved copy of exactly what was sent (cloud-sent/).
  4. The model route is Claude through Claude Code with all tools disabled (claude_code.complete), so it can only reply with text.
"""
import hashlib, json, re, threading, time
from pathlib import Path

from . import claude_code

CTX = threading.local()
CLOUD_ALLOWED = "cloud-allowed"
SECRET_PATTERNS = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "a private key"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"), "an API key (sk-…)"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "an AWS access key"),
    (re.compile(r"\bghp_[A-Za-z0-9]{30,}"), "a GitHub token"),
    (re.compile(r"\bxox[abp]-[A-Za-z0-9-]{10,}"), "a Slack token"),
    (re.compile(r"(?i)\b(password|passwd|pwd|secret|api[_-]?key|token)\b\s*[:=]\s*\S{6,}"), "a password, secret or token written as text"),
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "something that looks like a social security number"),
    (re.compile(r"\b(?:\d[ -]?){15,16}\b"), "something that looks like a card number"),
]


class PreviewStop(Exception):
    """Raised by the dry-run model function to hand back the messages that would be sent."""
    def __init__(self, msgs):
        super().__init__("preview")
        self.msgs = msgs


class CloudBlocked(Exception):
    pass


# ---- per-request context: the items that make up a send, and dry-run mode ----
def begin(dry=False):
    CTX.dry = dry
    CTX.items = []


def end():
    CTX.dry = False
    CTX.items = []


def is_dry():
    return bool(getattr(CTX, "dry", False))


def note(kind, name, label, sent=True, why=""):
    """Declare an item that is part of (or deliberately left out of) what would be sent."""
    if not hasattr(CTX, "items"):
        CTX.items = []
    CTX.items.append({"kind": kind, "name": name, "label": label or "local-only", "sent": bool(sent), "why": why})


def items():
    return list(getattr(CTX, "items", []))


def blockers(its=None):
    return [i for i in (its if its is not None else items()) if i["sent"] and i["label"] != CLOUD_ALLOWED]


# ---- the payload ----
def render(msgs):
    """The exact text handed to the model, in readable form. This is what the preview shows and what the hash covers."""
    parts = []
    for m in msgs:
        parts.append("[%s]\n%s" % (m["role"], m["content"]))
    return "\n\n".join(parts)


def digest(msgs):
    return hashlib.sha256(json.dumps(msgs, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def secret_warnings(text):
    out = []
    for rx, label in SECRET_PATTERNS:
        if rx.search(text) and label not in out:
            out.append(label)
    return out


def to_prompt(msgs):
    system = "\n\n".join(m["content"] for m in msgs if m["role"] == "system")
    convo = [m for m in msgs if m["role"] != "system"]
    if len(convo) == 1:
        return system, convo[0]["content"]
    lines = ["%s: %s" % ("User" if m["role"] == "user" else "Assistant", m["content"]) for m in convo]
    return system, "Conversation so far:\n\n" + "\n\n".join(lines) + "\n\nReply to the last User message."


# ---- the model functions the actions call ----
def preview_llm(msgs):
    raise PreviewStop(msgs)


def route_info(settings):
    return {"name": "Claude (via Claude Code, all tools disabled)", "model": settings.get("claude_model"), "effort": settings.get("claude_effort")}


def make_cloud_llm(expect_hash, data_dir, settings, meta):
    """The function actions call to reach the cloud. It re-checks the labels and the previewed hash, logs, then sends."""
    def llm(msgs):
        its = items()
        bad = blockers(its)
        if bad:
            raise CloudBlocked("Blocked: " + "; ".join("%s “%s” is %s" % (b["kind"], b["name"], b["label"]) for b in bad) + ".")
        h = digest(msgs)
        if not expect_hash or h != expect_hash:
            raise CloudBlocked("What would be sent changed since the preview, so nothing was sent. Please preview it again.")
        text = render(msgs)
        sent_dir = Path(data_dir) / "cloud-sent"
        sent_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        copy = sent_dir / ("%s-%s.txt" % (stamp, h[:8]))
        copy.write_text(text, encoding="utf-8")
        system, prompt = to_prompt(msgs)
        try:
            reply = claude_code.complete(system, prompt, settings.get("claude_model"), settings.get("claude_effort"), Path(data_dir) / "cloud-sandbox")
            outcome = "answered (%d characters back)" % len(reply)
        except Exception as e:
            _log(data_dir, meta, its, h, len(text), copy, "failed: " + str(e)[:160], settings)
            raise
        _log(data_dir, meta, its, h, len(text), copy, outcome, settings)
        return reply
    return llm


def _log(data_dir, meta, its, h, chars, copy, outcome, settings):
    p = Path(data_dir) / claude_code.LOG_NAME
    if not p.exists():
        p.write_text("# Cloud log\n\nEverything that was sent off this laptop, newest last.\n\n", encoding="utf-8")
    sent = [i for i in its if i["sent"]]
    left_out = [i for i in its if not i["sent"]]
    entry = ("## %s: cloud send (%s)\n- Route: Claude via Claude Code, all tools disabled · model %s, effort %s\n- Topic: %s\n"
             "- Sent: %s\n- Left out: %s\n- Size: %d characters · sha256 %s\n- Exact text saved at: `%s`\n- Outcome: %s\n\n") % (
        time.strftime("%Y-%m-%d %H:%M:%S"), meta.get("type", "?"), settings.get("claude_model"), settings.get("claude_effort"), meta.get("topic", ""),
        "; ".join("%s “%s” (%s)" % (i["kind"], i["name"], i["label"]) for i in sent) or "your message only",
        "; ".join("%s “%s” (%s)" % (i["kind"], i["name"], i["why"] or i["label"]) for i in left_out) or "nothing",
        chars, h[:16], copy, outcome)
    with p.open("a", encoding="utf-8") as f:
        f.write(entry)


def describe(msgs, its, settings):
    """What the preview dialog shows."""
    text = render(msgs)
    bad = blockers(its)
    return {
        "hash": digest(msgs), "text": text, "chars": len(text), "route": route_info(settings), "items": its,
        "blocked": bool(bad),
        "reasons": ["%s “%s” is %s, so it can't be sent to the cloud." % (b["kind"].capitalize(), b["name"], b["label"]) for b in bad],
        "warnings": secret_warnings(text),
    }
