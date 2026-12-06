"""AWA: meeting minutes and action items, written from a meeting transcript by the LOCAL model (nothing leaves the laptop).

* Minutes: summary, decisions, discussion points, open questions. Saved as a new local-only document.
* Action items: what someone committed to or was asked to do, with the owner and due date only if they were actually said.
  Saved as a document and also returned as a list, so the app can offer to add them to the tracker (you review them first).
* Long meetings are read in pieces and the notes are combined, so an hour-long meeting works.
* The model is told to use only the transcript. It is still a small model: read the result before relying on it.
"""
import datetime as dt
import re

CHUNK_CHARS = 16000          # about 4,000 tokens of transcript per piece: leaves room for the instructions and the answer

RULES = ("Use ONLY what is in the transcript. Do not invent decisions, owners, numbers, names or dates. "
         "Speaker labels like 'Speaker 1' come from voice detection and can be wrong; use a person's name only if it is clearly said in the transcript. "
         "Write plain, concise Markdown.")

MINUTES_PROMPT = ("Write the minutes of this meeting. Use exactly these sections:\n"
                  "## Summary\n(3 to 5 sentences)\n## Decisions\n(bullets; write 'None stated.' if there were none)\n"
                  "## Discussion\n(bullets of the main points)\n## Open questions\n(bullets; 'None.' if none)\n## Action items\n"
                  "(bullets: what, who (only if stated), by when (only if stated); 'None stated.' if none)\n\n" + RULES)

NOTES_PROMPT = ("These are notes on ONE PART of a longer meeting. List, as short bullets: the main points, any decisions, any open questions, and any "
                "action items (what, who if stated, by when if stated). " + RULES)

MERGE_PROMPT = ("Below are notes on consecutive parts of one meeting. Combine them into the minutes of the whole meeting, removing repetition. "
                "Use exactly these sections: ## Summary (3 to 5 sentences), ## Decisions, ## Discussion, ## Open questions, ## Action items. "
                "Write 'None stated.' for an empty section. " + RULES)

ACTIONS_PROMPT = ("List every action item in this meeting: something a person committed to do, or was asked to do. "
                  "Write ONE line per action item in EXACTLY this format, and nothing else:\n"
                  "ACTION | what to do | owner's name, or UNASSIGNED | due date as YYYY-MM-DD, or NONE\n"
                  "Rules: the owner is a person only if the transcript says who; otherwise UNASSIGNED. The due date is given only if a date or day was "
                  "stated; turn words like 'Friday' or 'next week' into a date using the meeting date given below (a weekday name means the NEXT "
                  "such day after the meeting date, never the meeting day itself), otherwise write NONE. "
                  "Never copy the format line itself. Example of the format (NOT from this meeting): ACTION | Order the new printers | Sam | 2026-03-14\n"
                  "If there are no action items, write the single word NONE. " + RULES)


def transcript_body(srv, topic, name):
    """The spoken text of a transcript document, without its title and recording line."""
    d = srv.read_doc(topic, name)
    lines = [l for l in d["body"].splitlines() if not l.startswith("# ") and not l.startswith("*Meeting recorded")]
    text = "\n".join(lines).strip()
    m = re.search(r"Meeting recorded (\d{4}-\d{2}-\d{2})", d["body"])
    return text, (m.group(1) if m else None), d["body"].splitlines()[0].lstrip("# ").strip() if d["body"] else name


def chunks(text, limit=CHUNK_CHARS):
    out, cur = [], ""
    for para in re.split(r"\n{2,}", text):
        while len(para) > limit:                      # a very long paragraph is cut at a sentence end
            cut = para.rfind(". ", 0, limit) + 1 or limit
            out.append((cur + "\n\n" + para[:cut]).strip() if cur else para[:cut])
            cur, para = "", para[cut:].strip()
        if len(cur) + len(para) + 2 > limit and cur:
            out.append(cur.strip())
            cur = ""
        cur += ("\n\n" if cur else "") + para
    if cur.strip():
        out.append(cur.strip())
    return out


PLACEHOLDERS = {"what to do", "what", "task", "action", "action item", "describe the task", "..."}


def parse_actions(text):
    """Reads the model's ACTION lines into [{"title", "owner", "due"}]. Anything that is not in the format is ignored."""
    items, seen = [], set()
    for line in text.splitlines():
        line = line.strip().lstrip("-*• ").strip()
        if not line.upper().startswith("ACTION"):
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 2 or not parts[1]:
            continue
        what = parts[1][:200]
        if what.lower().strip(" .") in PLACEHOLDERS or "owner's name" in what.lower():   # the model echoed the format line instead of an item
            continue
        owner = parts[2].strip() if len(parts) > 2 else ""
        due = parts[3].strip() if len(parts) > 3 else ""
        owner = "" if owner.upper() in ("", "UNASSIGNED", "NONE", "N/A", "UNKNOWN") else owner[:60]
        try:
            due = dt.datetime.strptime(due[:10], "%Y-%m-%d").strftime("%Y-%m-%d")
        except ValueError:
            due = ""
        key = re.sub(r"\W+", " ", what.lower()).strip()[:60]
        if key in seen:
            continue
        seen.add(key)
        items.append({"title": what, "owner": owner, "due": due})
    return items[:40]


def _unique_name(srv, topic, base):
    name, n = srv.safe_name(base), 1
    base = name
    while srv.doc_path(topic, name).exists():      # (document names can't contain brackets, so a second one is "… - 2")
        n += 1
        name = srv.safe_name("%s - %d" % (base, n))
    return name


def run(srv, topic, name, kind, model):
    """kind: "minutes" or "actions". Saves a local-only document and returns {"doc", "text", "items"}."""
    if kind not in ("minutes", "actions"):
        raise ValueError("Unknown kind.")
    text, day, title = transcript_body(srv, topic, name)
    if len(text) < 80:
        raise ValueError("There isn't enough in this transcript to work from.")
    parts = chunks(text)
    llm = lambda sys_, user: srv.call_ollama([{"role": "system", "content": sys_}, {"role": "user", "content": user}], model).strip()
    meeting_line = "MEETING: %s%s" % (title, (" on %s (%s)" % (day, dt.datetime.strptime(day, "%Y-%m-%d").strftime("%A"))) if day else "")
    items = []
    if kind == "minutes":
        if len(parts) == 1:
            body = llm(MINUTES_PROMPT, "%s\n\nTRANSCRIPT:\n%s" % (meeting_line, parts[0]))
        else:
            notes = [llm(NOTES_PROMPT, "%s\nPART %d OF %d\n\nTRANSCRIPT:\n%s" % (meeting_line, i + 1, len(parts), p)) for i, p in enumerate(parts)]
            body = llm(MERGE_PROMPT, "%s\n\n%s" % (meeting_line, "\n\n".join("NOTES, PART %d:\n%s" % (i + 1, n) for i, n in enumerate(notes))))
        head = "# Minutes: %s\n\n*Written by the local model from the transcript “%s”. Check decisions and names before sharing.*\n\n" % (title, name)
        doc = _unique_name(srv, topic, "Minutes - " + re.sub(r"^Meeting - ", "", name))
    else:
        raw = []
        for i, p in enumerate(parts):
            raw.append(llm(ACTIONS_PROMPT + "\n\n" + meeting_line, "TRANSCRIPT%s:\n%s" % (" (part %d of %d)" % (i + 1, len(parts)) if len(parts) > 1 else "", p)))
        items = parse_actions("\n".join(raw))
        if items:
            body = "\n".join("- [ ] %s%s%s" % (it["title"], " — " + it["owner"] if it["owner"] else " — (no owner stated)", " — by " + it["due"] if it["due"] else "") for it in items)
        else:
            body = "No action items were found in this meeting."
        head = "# Action items: %s\n\n*Found by the local model in the transcript “%s”. Owners and dates are only filled in where they were said.*\n\n" % (title, name)
        doc = _unique_name(srv, topic, "Action items - " + re.sub(r"^Meeting - ", "", name))
    with srv.LOCK:
        srv.write_doc(topic, doc, "local-only", head + body)
    return {"doc": doc, "text": body, "items": items, "kind": kind}
