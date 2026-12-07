// Tests for the Talk screen's turn-taking logic (no microphone needed). Run: node test_vad.mjs
import { TALK, Detector, Capture, encodeWav, rms, isStopCommand, isUsableTranscript } from "../ui/src/lib/vad.mjs";

let ok = 0, fail = 0;
const check = (name, cond) => { if (cond) { ok++; console.log("PASS", name); } else { fail++; console.log("FAIL", name); } };
const DT = 20;
// feed a list of [level, ms] segments; returns the events with the time they happened
function run(det, segs, t0 = 0) {
  const ev = []; let t = t0;
  for (const [lv, ms] of segs) for (let i = 0; i < ms / DT; i++) { const e = det.push(lv, DT); t += DT; if (e) ev.push({ ...e, t }); }
  return ev;
}
const QUIET = 0.004, SPEECH = 0.12;

let d = new Detector();
let ev = run(d, [[QUIET, 600], [SPEECH, 1000], [QUIET, 1200]]);
check("speech start and end are detected", ev.length === 2 && ev[0].type === "start" && ev[1].type === "end");
check("start is reported after about 150 ms of speech", ev[0].t >= 600 + TALK.startMs && ev[0].t <= 600 + TALK.startMs + 60);
check("end is reported after about 900 ms of silence", ev[1].t >= 1600 + TALK.endMs && ev[1].t <= 1600 + TALK.endMs + 60);
check("the speech length does not include the trailing silence", Math.abs(ev[1].ms - 1000) <= 40);

d = new Detector();
ev = run(d, [[QUIET, 600], [SPEECH, 100], [QUIET, 800]]);
check("a 100 ms click does not start speech", ev.length === 0);
d = new Detector();
ev = run(d, [[QUIET, 600], [SPEECH, 1000], [QUIET, 500], [SPEECH, 1000], [QUIET, 1200]]);
check("a pause shorter than 900 ms does not end the phrase", ev.length === 2 && Math.abs(ev[1].ms - 2500) <= 40);
d = new Detector();
ev = run(d, [[0.03, 500], [0.06, 400], [0.0, 1200]]);
check("a noisy room raises the threshold (background 0.03 is not speech)", ev.length === 0 && d.threshold > 0.03);
d = new Detector();
ev = run(d, [[QUIET, 600], [SPEECH, 40000]]);
check("a very long phrase is cut at the maximum length", ev.some(e => e.type === "end"));

// barge-in
d = new Detector(); d.setBarge(true);
ev = run(d, [[QUIET, 600], [0.04, 800]]);
check("barge-in: Nox's own voice leaking into the mic (level 0.04) does not interrupt", ev.length === 0);
d = new Detector(); d.setBarge(true);
ev = run(d, [[QUIET, 600], [0.25, 150]]);
check("barge-in: 150 ms of speech is not enough", ev.length === 0);
d = new Detector(); d.setBarge(true);
ev = run(d, [[QUIET, 600], [0.25, 500]]);
check("barge-in: loud speech for about 250 ms interrupts", ev.length === 1 && ev[0].type === "start" && ev[0].t >= 600 + TALK.bargeStartMs && ev[0].t <= 600 + TALK.bargeStartMs + 60);
d = new Detector(); d.setBarge(true);
run(d, [[QUIET, 600], [0.25, 500]]); d.setBarge(false);
ev = run(d, [[0.12, 300], [QUIET, 1200]], 2000);
check("after an interruption the normal thresholds apply and the phrase ends normally", ev.some(e => e.type === "end"));
d = new Detector(); run(d, [[QUIET, 600]]); d.reset(false);
ev = run(d, [[SPEECH, 400], [QUIET, 1000]]);
check("a soft reset keeps the noise floor (no new calibration delay)", ev.length === 2 && ev[0].type === "start");

// pre-roll capture
const cap = new Capture(2000);
const mk = v => new Float32Array(960).fill(v);   // 20 ms at 48 kHz
for (let i = 0; i < 100; i++) cap.push(mk(i / 1000), 20);          // 2 s of quiet frames, each tagged by its value
cap.begin(TALK.startMs + TALK.preRollMs);                            // the start was just detected
for (let i = 0; i < 10; i++) cap.push(mk(0.5), 20);
const frames = cap.finish();
check("the capture starts about 450 ms (start delay + pre-roll) before the detection", frames.length === 10 + Math.ceil((TALK.startMs + TALK.preRollMs) / 20));
check("the pre-roll frames are the newest ones before the detection", Math.abs(frames[0][0] - (100 - Math.ceil(450 / 20)) / 1000) < 1e-6);
check("finish empties the capture", cap.finish().length === 0);

// WAV
const wav = encodeWav([new Float32Array(48000).fill(0.5)], 48000);
const bytes = new Uint8Array(await wav.arrayBuffer());
const dv = new DataView(bytes.buffer);
check("the WAV is 16 kHz, 16-bit, mono, one second long", new TextDecoder().decode(bytes.slice(0, 4)) === "RIFF" && dv.getUint32(24, true) === 16000 && dv.getUint16(34, true) === 16 && dv.getUint16(22, true) === 1 && dv.getUint32(40, true) === 32000);
check("the samples are kept", Math.abs(dv.getInt16(44, true) - 16383) <= 2);
check("rms of a constant signal", Math.abs(rms(new Float32Array(100).fill(0.3)) - 0.3) < 1e-6);

// words
check("stop commands", ["stop", "Stop listening.", "goodbye", "that's all", "hang up"].every(isStopCommand));
check("polite, addressed and Whisper-style forms all stop it", ["Okay, stop.", "Stop please", "Nox, stop!", "ok stop now", "Stop talking", "Stop it.", "Be quiet", "Cancel", "That's all.", "Goodbye", "End.", "Hey Knox, stop"].every(isStopCommand));
check("sentences that merely contain those words do not", !["stop the printer", "end of the month report", "cancel my meeting on Friday", "I need quiet to think"].some(isStopCommand));
const pcm = new Uint8Array(await encodeWav([new Float32Array(16000).fill(0.5)], 16000, 16000, 300).arrayBuffer());
check("padding adds silence before and after (0.3 s each side)", new DataView(pcm.buffer).getUint32(40, true) === (16000 + 2 * 4800) * 2 && new DataView(pcm.buffer).getInt16(44, true) === 0);
const c2 = new Capture(1000); for (let n = 0; n < 20; n++) c2.push(new Float32Array(960).fill(0.1), 20);
check("take() returns the rolling buffer (the Send now fallback) and empties it", c2.take().length === 20 && c2.take().length === 0);
check("the stuck-guard constants exist", TALK.stuckHearingMs === 25000 && TALK.thinkTimeoutMs === 20000 && TALK.minBargeUtteranceMs <= 250);
check("a sentence that only contains stop is not a stop command", !isStopCommand("stop the printer from jamming") && !isStopCommand("what is due"));
check("empty or tiny transcripts are ignored", !isUsableTranscript("") && !isUsableTranscript(" . ") && !isUsableTranscript("a") && isUsableTranscript("hi"));
console.log("\n%d passed, %d failed", ok, fail); process.exit(fail ? 1 : 0);
