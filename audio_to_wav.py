"""Converts any recording to 16 kHz mono WAV (what the speaker-splitting model needs). Runs with the Whisper environment's Python.
Usage: audio_to_wav.py <in> <out.wav>"""
import sys, wave
import numpy as np
from faster_whisper.audio import decode_audio

audio = decode_audio(sys.argv[1], sampling_rate=16000)
pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype(np.int16)
with wave.open(sys.argv[2], "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
    w.writeframes(pcm.tobytes())
