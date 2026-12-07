"""Works out who is speaking when (speaker diarization) with sherpa-onnx, fully on this laptop.
Runs with the app's Python plus the libraries in ./diar/lib.   Usage: diarize.py <16k.wav> <out.json> [num_speakers]
Output: [{"start": s, "end": s, "speaker": 0}, ...] sorted by time."""
import json, sys, wave
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent   # the project folder (nox/ lives inside it)
sys.path.insert(0, str(HERE / "diar" / "lib"))
import numpy as np          # noqa: E402
import sherpa_onnx          # noqa: E402

wav, out = sys.argv[1], sys.argv[2]
nspk = int(sys.argv[3]) if len(sys.argv) > 3 else 0
threshold = float(sys.argv[4]) if len(sys.argv) > 4 else 0.5
with wave.open(wav, "rb") as w:
    assert w.getframerate() == 16000 and w.getnchannels() == 1
    samples = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
cfg = sherpa_onnx.OfflineSpeakerDiarizationConfig(
    segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
        pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(model=str(HERE / "diar" / "models" / "segmentation.onnx")), num_threads=4),
    embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(HERE / "diar" / "models" / "embedding.onnx"), num_threads=4),
    clustering=sherpa_onnx.FastClusteringConfig(num_clusters=nspk if nspk > 0 else -1, threshold=threshold),
    min_duration_on=0.3, min_duration_off=0.5)
sd = sherpa_onnx.OfflineSpeakerDiarization(cfg)
res = sd.process(samples).sort_by_start_time()
json.dump([{"start": round(r.start, 2), "end": round(r.end, 2), "speaker": int(r.speaker)} for r in res], open(out, "w"))
