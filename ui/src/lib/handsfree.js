// Hands-free listening: keeps the microphone open and records one spoken phrase at a time. It starts when you begin to speak and
// stops by itself after a short silence, so no button is needed. The audio goes only to the laptop (local Whisper).
import { micSupported } from "./recorder";

const TYPES = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"];

export async function openHandsFree() {
  if (!micSupported()) throw Object.assign(new Error("Microphone not available"), { name: "NotFoundError" });
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 } });
  const AC = window.AudioContext || window.webkitAudioContext;
  const ctx = new AC();
  if (ctx.state === "suspended") await ctx.resume().catch(() => {});
  const src = ctx.createMediaStreamSource(stream);
  const an = ctx.createAnalyser();
  an.fftSize = 1024;
  src.connect(an);
  const buf = new Float32Array(an.fftSize);
  const level = () => { an.getFloatTimeDomainData(buf); let s = 0; for (const v of buf) s += v * v; return Math.sqrt(s / buf.length); };
  const type = TYPES.find(t => MediaRecorder.isTypeSupported(t)) || "";
  let wake = null, closed = false, cancelCur = null;
  try { if (navigator.wakeLock) wake = await navigator.wakeLock.request("screen"); } catch (e) { /* optional */ }

  // Resolves with { blob } for one phrase, { blob: null } if nobody spoke within startTimeout, or { blob: null, cancelled: true }.
  function listen({ silenceMs = 1400, startTimeoutMs = 20000, maxMs = 40000, onLevel = null } = {}) {
    return new Promise(resolve => {
      if (closed) return resolve({ blob: null, cancelled: true });
      const parts = [];
      const rec = new MediaRecorder(stream, type ? { mimeType: type, audioBitsPerSecond: 32000 } : undefined);
      rec.ondataavailable = e => { if (e.data && e.data.size) parts.push(e.data); };
      const t0 = Date.now();
      let floor = 0, calib = 0, speechAt = 0, lastLoud = 0, finished = false;
      const finish = (keep, cancelled) => {
        if (finished) return; finished = true; clearInterval(tick); cancelCur = null;
        rec.onstop = () => resolve({ blob: keep ? new Blob(parts, { type: rec.mimeType || type || "audio/webm" }) : null, cancelled: !!cancelled });
        if (rec.state !== "inactive") rec.stop(); else rec.onstop();
      };
      cancelCur = () => finish(false, true);
      rec.start();
      const tick = setInterval(() => {
        const now = Date.now(), lv = level();
        if (onLevel) onLevel(lv);
        if (now - t0 < 500) { floor += lv; calib++; return; }            // the first half second measures the room's background noise
        const thr = Math.max(0.025, (floor / Math.max(1, calib)) * 3);
        if (lv > thr) { if (!speechAt) speechAt = now; lastLoud = now; }
        if (!speechAt && now - t0 > startTimeoutMs) return finish(false);
        if (speechAt && now - lastLoud > silenceMs) return finish(lastLoud - speechAt > 350);   // under 0.35 s of sound: a click or cough, not speech
        if (speechAt && now - speechAt > maxMs) return finish(true);
      }, 50);
    });
  }
  function close() {
    closed = true;
    if (cancelCur) cancelCur();
    stream.getTracks().forEach(t => t.stop());
    ctx.close().catch(() => {});
    if (wake) wake.release().catch(() => {});
  }
  return { listen, close, cancel: () => { if (cancelCur) cancelCur(); } };
}
