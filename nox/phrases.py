"""The phrases that open the private chat, kept in a plain text file on this laptop: <data root>/private-phrases.txt, one per line.
The file is made with the defaults the first time; edit it any time. Lines starting with # are notes."""
from pathlib import Path

DEFAULTS = ["Nox, I think I'm hitting my limit again.",
            "I'm hitting my limit.",
            "I'm at my limit.",
            "I'm on my limit."]
HEADER = ("# Typing one of these as a whole message to Nox opens the private chat. One phrase per line.\n"
          "# Capitals, punctuation and small words around it (\"oh\", \"really\", \"though\") make no difference. Changes work straight away.\n")


STORY_DEFAULTS = ["Nox, open the story book."]
STORY_HEADER = ("# Typing one of these as a whole message to Nox opens the story chat (a separate page with its own storage).\n"
                "# One phrase per line. Changes work straight away.\n")


def private_phrases(root):
    return _read(Path(root) / "private-phrases.txt", HEADER, DEFAULTS)


def story_phrases(root):
    return _read(Path(root) / "story-phrases.txt", STORY_HEADER, STORY_DEFAULTS)


def _read(p, header, defaults):
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(header + "\n".join(defaults) + "\n", encoding="utf-8")
    lines = p.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    return [l.strip() for l in lines if l.strip() and not l.lstrip().startswith("#")]
