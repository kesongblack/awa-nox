// Turn-taking for the hands-free Talk screen: decides when you start and stop speaking, keeps a short pre-roll so the first word is
// not cut, and packs the speech into a 16 kHz WAV for the laptop's Whisper. Pure functions and classes (no browser needed), so they can be
// tested with node. All the numbers you may want to tune are in TALK.
export const TALK = {
  calibMs: 500,            // the first half second measures the room's background noise
  floorMult: 2.5,          // speech must be this many times louder than the background...
  margin: 0.015,           // ...plus this much (RMS, 0..1)
  minThreshold: 0.02,      // never trigger below this level, however quiet the room
  startMs: 150,            // loud for this long = you started speaking
  endMs: 900,              // quiet for this long = you finished
  minUtteranceMs: 400,     // shorter than this is a click or cough: ignored
  preRollMs: 300,          // audio kept from before the start was detected, so the first word survives
  maxUtteranceMs: 30000,   // a hard stop for one phrase
  bargeStartMs: 250,       // interrupting Nox: loud for this long while Nox speaks (short enough for the one word "stop")...
  bargeMult: 2.5,          // ...and this many times above the normal threshold (Nox's own voice leaks into the mic)
  minBargeUtteranceMs: 200, // an utterance that interrupted Nox is kept even if it is this short (it may be just "stop")
  stuckHearingMs: 25000,   // "Hearing you" for this long without an end: send what was recorded
  thinkTimeoutMs: 20000,   // "Thinking" for this long with no sentence: cancel and listen again
  padMs: 300,              // silence added before and after each phrase when sent to Whisper (very short clips are often misheard)
  turnTimeoutMs: 60000,    // one question-and-answer turn may take at most this long
};

export class Detector {
  constructor(cfg = TALK) { this.cfg = cfg; this.barge = false; this.reset(true); }
  reset(full = false) {
    this.elapsed = full ? 0 : this.cfg.calibMs; this.sum = full ? 0 : this.sum || 0; this.n = full ? 0 : this.n || 0;
    this.loud = 0; this.inSpeech = false; this.speechMs = 0; this.quiet = 0;
  }
  setBarge(on) { this.barge = !!on; }
  get floor() { return this.n ? this.sum / this.n : 0; }
  get threshold() {
    const c = this.cfg, base = Math.max(c.minThreshold, this.floor * c.floorMult + c.margin);
    return this.barge ? base * c.bargeMult : base;
  }
  // level: RMS of one audio frame (0..1); dt: that frame's length in ms. Returns null, {type:"start"} or {type:"end", ms}.
  push(level, dt) {
    const c = this.cfg;
    if (this.elapsed < c.calibMs) { this.sum += level; this.n++; this.elapsed += dt; return null; }
    const loud = level > this.threshold;
    if (!this.inSpeech) {
      this.loud = loud ? this.loud + dt : Math.max(0, this.loud - dt);
      if (this.loud >= (this.barge ? c.bargeStartMs : c.startMs)) { this.inSpeech = true; this.speechMs = this.loud; this.quiet = 0; return { type: "start" }; }
      return null;
    }
    this.speechMs += dt;
    this.quiet = loud ? 0 : this.quiet + dt;
    if (this.quiet >= c.endMs || this.speechMs >= c.maxUtteranceMs) {
      const ms = this.speechMs - this.quiet;
      this.inSpeech = false; this.loud = 0; this.speechMs = 0; this.quiet = 0;
      return { type: "end", ms };
    }
    return null;
  }
}

// Keeps the last few seconds of audio frames, and records from a point a little before the speech was detected.
export class Capture {
  constructor(maxRingMs = 3000) { this.ring = []; this.ringMs = 0; this.maxRingMs = maxRingMs; this.rec = null; }
  push(frame, ms) {
    if (this.rec) { this.rec.push(frame); return; }
    this.ring.push({ frame, ms }); this.ringMs += ms;
    while (this.ringMs > this.maxRingMs && this.ring.length > 1) this.ringMs -= this.ring.shift().ms;
  }
  begin(backMs) {
    const take = []; let got = 0;
    for (let i = this.ring.length - 1; i >= 0 && got < backMs; i--) { take.unshift(this.ring[i].frame); got += this.ring[i].ms; }
    this.rec = take; this.ring = []; this.ringMs = 0;
  }
  finish() { const r = this.rec || []; this.rec = null; return r; }
  cancel() { this.rec = null; this.ring = []; this.ringMs = 0; }
  // Everything in the short rolling buffer (the last few seconds), for the Send now fallback when nothing was detected.
  take() { const r = this.ring.map(x => x.frame); this.ring = []; this.ringMs = 0; return r; }
}

// Frames of Float32 samples at `rate` Hz -> a 16 kHz, 16-bit mono WAV (a Blob, or bytes where Blob is not available).
export function encodeWav(frames, rate, outRate = 16000, padMs = 0) {
  const pad = Math.round((padMs / 1000) * rate);
  let len = pad * 2; for (const f of frames) len += f.length;
  const all = new Float32Array(len); let o = pad; for (const f of frames) { all.set(f, o); o += f.length; }   // silence before and after
  const ratio = rate / outRate, n = Math.floor(len / ratio), pcm = new Int16Array(n);
  for (let i = 0; i < n; i++) {   // average the samples that fall into each output sample (a simple low-pass for downsampling)
    const a = Math.floor(i * ratio), b = Math.max(a + 1, Math.min(len, Math.floor((i + 1) * ratio)));
    let s = 0; for (let j = a; j < b; j++) s += all[j];
    const v = Math.max(-1, Math.min(1, s / (b - a)));
    pcm[i] = v < 0 ? v * 0x8000 : v * 0x7fff;
  }
  const buf = new ArrayBuffer(44 + n * 2), dv = new DataView(buf);
  const str = (p, t) => { for (let i = 0; i < t.length; i++) dv.setUint8(p + i, t.charCodeAt(i)); };
  str(0, "RIFF"); dv.setUint32(4, 36 + n * 2, true); str(8, "WAVE"); str(12, "fmt "); dv.setUint32(16, 16, true); dv.setUint16(20, 1, true);
  dv.setUint16(22, 1, true); dv.setUint32(24, outRate, true); dv.setUint32(28, outRate * 2, true); dv.setUint16(32, 2, true); dv.setUint16(34, 16, true);
  str(36, "data"); dv.setUint32(40, n * 2, true);
  new Int16Array(buf, 44, n).set(pcm);
  return typeof Blob !== "undefined" ? new Blob([buf], { type: "audio/wav" }) : new Uint8Array(buf);
}

export const rms = f => { let s = 0; for (let i = 0; i < f.length; i++) s += f[i] * f[i]; return Math.sqrt(s / (f.length || 1)); };

// Words that end the conversation when they are all you say.
export const isStopCommand = t => /^\s*(?:(?:ok|okay|alright|hey|please|nox|knox)\W+)*(?:stop(?: it| talking| listening| that)?|end(?: call| the call| it)?|goodbye|bye(?: bye)?|that'?s all|that is all|that'?s enough|enough|hang up|quit|cancel(?: that)?|be quiet|quiet)(?:\W+(?:please|now|nox|knox|thanks|thank you))*\W*$/i.test(t || "");
export const isUsableTranscript = t => ((t || "").replace(/[^\p{L}\p{N}]/gu, "").length >= 2);
