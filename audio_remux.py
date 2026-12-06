"""Rewrites a recording without re-encoding it (so no quality is lost) so browsers can show its length and jump around in it.
Phone recordings are written as a stream with no length or index. Runs with the Whisper environment's Python (it has PyAV).
Usage: audio_remux.py <in> <out>    (the output container follows the output file's extension)"""
import sys
import av

src, dst = sys.argv[1], sys.argv[2]
inp = av.open(src)
a = inp.streams.audio[0]
fmt = {"webm": "webm", "ogg": "ogg", "m4a": "mp4", "mp4": "mp4", "mp3": "mp3"}.get(dst.rsplit(".", 1)[-1].lower(), None)
out = av.open(dst, "w", format=fmt)
o = out.add_stream_from_template(a)
try:
    for pkt in inp.demux(a):
        if pkt.dts is None:
            continue
        pkt.stream = o
        out.mux(pkt)
except av.error.EOFError:
    pass
out.close()
inp.close()
