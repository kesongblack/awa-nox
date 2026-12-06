"""AWA speech-to-text worker. Runs in the Python environment that already has faster-whisper (Hermes's), NOT in the app's Python.

Protocol: one JSON object per line.
  in : {"cmd": "transcribe", "path": "...", "language": "" | "en" | ..., "beam": 5, "start": seconds to skip, "prompt": text that came just before, "words": true to include word times}   or   {"cmd": "quit"}
  out: {"type": "ready"} then for each request {"type": "info", ...}, {"type": "segment", ...}*, {"type": "done"} (or {"type": "error"}).
Usage: stt_worker.py <model_dir> <device: cpu|cuda> <compute_type> [threads]
"""
import json, os, sys, time


# Whisper often takes Tagalog for Indonesian or Malay. So automatic detection is limited to the languages you actually speak.
TL_PROMPT = "Ito ay usapan sa Tagalog tungkol sa trabaho, minsan may halong Ingles (Taglish)."


def pick_language(all_probs, allowed):
    """The most likely language among `allowed` (others, such as Indonesian, are ignored). None if the model scored none of them."""
    best, p = None, -1.0
    for lang, prob in all_probs or []:
        if lang in allowed and prob > p:
            best, p = lang, prob
    return best


def emit(o):
    sys.stdout.write(json.dumps(o, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main():
    model_dir, device, compute = sys.argv[1], sys.argv[2], sys.argv[3]
    threads = int(sys.argv[4]) if len(sys.argv) > 4 else 8
    t0 = time.time()
    try:
        from faster_whisper import WhisperModel
        model = WhisperModel(model_dir, device=device, compute_type=compute, cpu_threads=threads)
    except Exception as e:  # e.g. not enough GPU memory
        emit({"type": "fatal", "error": str(e)[:300]})
        return 1
    emit({"type": "ready", "load_s": round(time.time() - t0, 1), "device": device, "compute": compute})
    for line in sys.stdin:
        try:
            cmd = json.loads(line)
        except ValueError:
            continue
        if cmd.get("cmd") == "quit":
            break
        if cmd.get("cmd") != "transcribe":
            continue
        try:
            # decode the file ourselves so "start" is exact (Whisper's own clip option shifts when speech detection is on)
            from faster_whisper.audio import decode_audio
            audio = decode_audio(cmd["path"], sampling_rate=16000)
            total = len(audio) / 16000.0
            start = float(cmd.get("start") or 0)
            if start > 0:
                audio = audio[int(start * 16000):]
            lang = cmd.get("language") or None
            allowed = cmd.get("languages") or []
            if not lang and allowed:
                try:
                    lang = pick_language(model.detect_language(audio=audio, language_detection_segments=2)[2], allowed)
                except Exception:
                    lang = None
            prompt = cmd.get("prompt") or (TL_PROMPT if lang == "tl" else None)
            segs, info = model.transcribe(audio, language=lang, vad_filter=True,
                                          beam_size=int(cmd.get("beam", 5)), condition_on_previous_text=False,
                                          initial_prompt=prompt, word_timestamps=bool(cmd.get("words")))
            emit({"type": "info", "duration": round(total, 2), "language": info.language, "probability": round(info.language_probability, 3)})
            for s in segs:
                m = {"type": "segment", "start": round(start + s.start, 2), "end": round(start + s.end, 2), "text": s.text.strip()}
                if cmd.get("words") and s.words:   # for telling speakers apart: when each word was said
                    m["words"] = [[round(start + w.start, 2), round(start + w.end, 2), w.word] for w in s.words]
                emit(m)
            emit({"type": "done"})
        except Exception as e:
            emit({"type": "error", "error": str(e)[:300]})
    return 0


if __name__ == "__main__":
    sys.exit(main())
