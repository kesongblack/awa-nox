"""AWA: live transcription of a meeting while it is still being recorded. Everything stays on this laptop.

The phone uploads the recording in small pieces; the pieces are appended to one growing audio file. Every few seconds this
module transcribes the part of that file that is new. Text is only "committed" once it is a few seconds behind the end of
the recording (the last words may still change), and the final pass at the end only has to do the short tail.
It needs the graphics card: on the processor Whisper is slower than the meeting, so live transcription is simply off there
(the recording is transcribed after you stop, as before).
"""
import threading, time
from pathlib import Path

from . import stt

STYLE = "Meeting notes. Everything is written with normal capital letters and punctuation, e.g. \"Okay, let's start. Maria will send the report on Friday.\""
TICK = 4.0          # seconds between passes
SAFE = 4.0          # text this close to the end of the audio is shown as a draft, not committed
IDLE_STOP = 180     # no new audio for this long (the phone went away): release the graphics card
LIVE = {}
_lock = threading.Lock()


class Live:
    def __init__(self, mid, audio, language, device):
        self.mid, self._audio, self.language, self.device = mid, Path(audio), language or "", device
        self.segments, self.committed, self.draft, self.duration = [], 0.0, "", 0.0
        self.worker, self.error, self.active = None, "", True
        self.last_chunk, self.size_seen = time.time(), 0
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    @property
    def audio(self):
        """The recording so far. `audio` may be the meeting's folder (the file's name depends on the phone's format and doesn't exist yet)."""
        if self._audio.is_dir():
            return next((p for p in sorted(self._audio.glob("audio.*"))), self._audio / "audio.webm")
        return self._audio

    def touch(self):
        self.last_chunk = time.time()

    def _run(self):
        try:
            self.worker = stt.Worker(self.device)
        except Exception as e:
            self.error, self.active = "Live transcription isn't available (%s). It will be transcribed when you stop." % str(e)[:80], False
            return
        try:
            while not self._stop.wait(TICK):
                if time.time() - self.last_chunk > IDLE_STOP:
                    break
                size = self.audio.stat().st_size if self.audio.exists() else 0
                if size < 2000 or size == self.size_seen:
                    continue
                self.size_seen = size
                self._pass()
        except Exception as e:
            self.error = "Live transcription stopped (%s). The rest will be transcribed when you stop." % str(e)[:80]
        self.active = False
        if not self._stop.is_set():         # (when stopped on purpose, finish() or cancel() takes over the worker)
            self._close_worker()

    def _pass(self):
        res = self.worker.transcribe(self.audio, self.language, start=self.committed, prompt=self._prompt(), words=True)
        self.duration = res["duration"]
        if not self.language and res.get("language"):
            self.language = res["language"]  # keep the detected language steady for the rest of the meeting
        commit, draft = [], []
        for s in res["segments"]:
            (commit if s["end"] <= self.duration - SAFE else draft).append(s)
        if commit:
            self.segments += commit
            self.committed = commit[-1]["end"]
        self.draft = " ".join(s["text"] for s in draft)

    def _prompt(self):
        """The last few words already written: keeps capital letters, punctuation and spelling steady across passes."""
        tail = " ".join(s["text"] for s in self.segments)[-150:]
        return STYLE + (" " + tail if tail else "")

    def _close_worker(self):
        if self.worker:
            self.worker.close()
            self.worker = None

    def snapshot(self):
        return {"text": " ".join(s["text"] for s in self.segments), "draft": self.draft, "upto": round(self.committed, 1),
                "active": self.active, "error": self.error}

    def finish(self, audio, language, device, on_info=None, on_segment=None):
        """The recording is complete: transcribe only what is left after the committed part, and return the whole transcript."""
        self._stop.set()
        if self.thread.is_alive():
            self.thread.join(timeout=300)
        lang = language or self.language
        try:
            if self.worker and self.worker.proc.poll() is None:
                res = self.worker.transcribe(audio, lang, on_info, on_segment, self.committed, self._prompt(), True)
            else:
                res = stt.transcribe_file(audio, lang, device, on_info, on_segment, start=self.committed, prompt=self._prompt(), words=True)
        finally:
            self._close_worker()
            forget(self.mid)
        tail = [s for s in res["segments"] if s["start"] < res["duration"] - 0.3]   # drop the stray word Whisper invents at the very end
        segs = self.segments + tail
        return {"text": " ".join(s["text"] for s in segs).strip(), "segments": segs, "duration": res["duration"],
                "language": res.get("language") or self.language}

    def cancel(self):
        self._stop.set()
        if self.thread.is_alive():
            self.thread.join(timeout=60)
        self._close_worker()
        forget(self.mid)


def start(mid, audio, language, device):
    """Begin live transcription for a meeting (once). Returns None if it can't run."""
    if device != "cuda" or not stt.available():
        return None
    with _lock:
        if mid in LIVE:
            return LIVE[mid]
        if any(l.active for l in LIVE.values()):      # one live meeting at a time
            return None
        LIVE[mid] = Live(mid, audio, language, device)
        LIVE[mid].thread.start()
        return LIVE[mid]


def get(mid):
    return LIVE.get(mid)


def forget(mid):
    with _lock:
        LIVE.pop(mid, None)
