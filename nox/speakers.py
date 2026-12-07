"""AWA: who said what (speaker labels for meeting transcripts). Runs entirely on this laptop.

The recording is converted to 16 kHz audio, a small model (sherpa-onnx: pyannote segmentation + a voice-fingerprint model)
works out who is speaking when, and each transcribed word is given to whoever was speaking at that moment. Speakers are
numbered in the order they first speak ("Speaker 1", "Speaker 2", ...) and can be renamed in the document.
It is a best guess: voices that sound alike, people talking over each other and very short remarks are sometimes mislabelled.
"""
import json, subprocess, sys
from pathlib import Path

from . import stt

HERE = Path(__file__).resolve().parent.parent   # the project folder (nox/ lives inside it)
DIAR = HERE / "diar"
MAX_PARA = 25.0      # a long turn is still split into paragraphs of about this many seconds
MAX_GAP = 3.0        # a pause this long also starts a new paragraph


def available():
    return bool(stt.python_bin()) and (DIAR / "lib").exists() and (DIAR / "models" / "segmentation.onnx").exists() and (DIAR / "models" / "embedding.onnx").exists()


def diarize(audio, workdir, num_speakers=0):
    """Returns [{"start", "end", "speaker"}] (speaker numbers from the model, 0-based, in no particular order)."""
    workdir = Path(workdir)
    wav, out = workdir / "speakers-16k.wav", workdir / "turns.json"
    try:
        subprocess.run([stt.python_bin(), str(HERE / "nox" / "audio_to_wav.py"), str(audio), str(wav)], check=True, capture_output=True, timeout=3600)
        subprocess.run([sys.executable, str(HERE / "nox" / "diarize.py"), str(wav), str(out), str(int(num_speakers or 0))], check=True, capture_output=True, timeout=14400)
        return json.loads(out.read_text())
    except subprocess.CalledProcessError as e:
        tail = (e.stderr or b"").decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError("Speaker detection failed" + (": " + tail[-1][:160] if tail else "."))
    finally:
        wav.unlink(missing_ok=True)
        out.unlink(missing_ok=True)


def _words(segments):
    items = []
    for s in segments:
        if s.get("words"):
            items += [(a, b, w) for a, b, w in s["words"]]
        else:                                   # a transcript made without word times: the whole segment moves together
            items.append((s["start"], s["end"], " " + s["text"]))
    return items


def assign(segments, turns):
    """Gives every word to a speaker and groups the words into paragraphs.
    Returns [{"start": seconds, "speaker": 1.., "text": str}], speakers numbered by first appearance."""
    items = _words(segments)
    if not items:
        return []
    if not turns:
        return [{"start": items[0][0], "speaker": 1, "text": "".join(w for _, _, w in items).strip()}]

    def who(a, b):
        mid = (a + b) / 2.0
        best, dist = turns[0]["speaker"], 1e9
        for t in turns:
            d = 0.0 if t["start"] <= mid <= t["end"] else min(abs(mid - t["start"]), abs(mid - t["end"]))
            if d < dist:
                best, dist = t["speaker"], d
        return best

    spk = [who(a, b) for a, b, _ in items]
    for _ in range(2):                          # a single stray word between two stretches by the same speaker belongs to them
        for i in range(1, len(spk) - 1):
            if spk[i] != spk[i - 1] and spk[i - 1] == spk[i + 1]:
                spk[i] = spk[i - 1]
    order = {}
    for s in spk:
        order.setdefault(s, len(order) + 1)
    paras, cur = [], None
    for (a, b, w), s in zip(items, spk):
        n = order[s]
        if cur is None or n != cur["speaker"] or a - cur["start"] >= MAX_PARA or a - cur["end"] >= MAX_GAP:
            cur = {"start": a, "end": b, "speaker": n, "text": ""}
            paras.append(cur)
        cur["text"] += w
        cur["end"] = b
    for p in paras:
        p["text"] = p["text"].strip()
        del p["end"]
    return [p for p in paras if p["text"]]


def speaker_names(body):
    """The speaker labels used in a transcript's text, in order of appearance."""
    import re
    seen = []
    for m in re.finditer(r"^\*\*\[[\d:]+\] ([^*\n]+?):\*\*", body, re.M):
        if m.group(1) not in seen:
            seen.append(m.group(1))
    return seen


def rename(body, mapping):
    """Replaces speaker labels ({"Speaker 1": "Jon"}) in a transcript's text. Only the label at the start of a paragraph changes."""
    import re
    def sub(m):
        return "**[%s] %s:**" % (m.group(1), mapping.get(m.group(2), m.group(2)))
    return re.sub(r"\*\*\[([\d:]+)\] ([^*\n]+?):\*\*", sub, body)
