// Microphone recording in the browser (needs https, which the app has over Tailscale).
const TYPES = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"];

export function micSupported() {
  return !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder && window.isSecureContext);
}

export function friendlyMicError(e) {
  if (!window.isSecureContext) return "The microphone only works on the secure (https) address.";
  if (e && (e.name === "NotAllowedError" || e.name === "SecurityError")) return "Microphone access was blocked. Allow it for this site in your browser settings.";
  if (e && e.name === "NotFoundError") return "No microphone was found.";
  return "Couldn't start the microphone: " + ((e && e.message) || e);
}

// Records until stop() is called. onChunk(blob, seq) receives a piece every `timeslice` ms (used for long meetings,
// so a paused phone or dropped connection loses at most one piece). stop() resolves with the whole recording.
export async function startRecording({ timeslice = 0, onChunk = null } = {}) {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 } });
  const type = TYPES.find(t => MediaRecorder.isTypeSupported(t)) || "";
  const rec = new MediaRecorder(stream, type ? { mimeType: type, audioBitsPerSecond: 32000 } : undefined);
  const parts = [];
  let seq = 0, wake = null;
  rec.ondataavailable = e => {
    if (!e.data || !e.data.size) return;
    parts.push(e.data);
    if (onChunk) onChunk(e.data, seq++);
  };
  try { if (navigator.wakeLock) wake = await navigator.wakeLock.request("screen"); } catch (e) { /* optional */ }
  const started = Date.now();
  rec.start(timeslice || undefined);
  return {
    mime: rec.mimeType || type || "audio/webm",
    seconds: () => (Date.now() - started) / 1000,
    stop: () => new Promise(resolve => {
      rec.onstop = () => {
        stream.getTracks().forEach(t => t.stop());
        if (wake) wake.release().catch(() => {});
        resolve(new Blob(parts, { type: rec.mimeType || type || "audio/webm" }));
      };
      if (rec.state !== "inactive") rec.stop(); else rec.onstop();
    }),
    cancel: () => { rec.onstop = null; try { rec.stop(); } catch (e) { /* already stopped */ } stream.getTracks().forEach(t => t.stop()); if (wake) wake.release().catch(() => {}); },
  };
}
