<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { api, runJob } from "../api";
import { friendlyMicError, micSupported } from "../lib/recorder";
import { TALK, encodeWav, isStopCommand, isUsableTranscript, rms } from "../lib/vad.mjs";
import { getTimings } from "../lib/talkprefs";
import { cardFromHistory, noteCard, isNo, isYes, looksActionable, wantsActions, wantsTask } from "../lib/taskintent";
import ActionBatch from "./ActionBatch.vue";
import { useApp } from "../stores/app";
import NoxIcon from "./NoxIcon.vue";
import VesperPeek from "./VesperPeek.vue";
import TaskProposals from "./TaskProposals.vue";

// Push-to-talk conversation with Nox. HOLD Space (laptop) or HOLD the owl (phone) while you talk, and let go when you are done: that is the
// only time your voice is captured, so nothing is cut off and background noise is never sent. Pressing while Nox speaks interrupts her.
// Everything runs on this laptop: Whisper (speech to text), the local model, and the Kokoro voice.
const props = defineProps({ name: { type: String, default: "Nox" } });
const emit = defineEmits(["close"]);
const app = useApp();

const MIN_HOLD_MS = 350;           // a shorter press is a mis-tap, not speech
const state = ref("starting");     // starting | listening | thinking | speaking | paused
const holding = ref(false);        // the key or the owl is held down right now
const level = ref(0);
const heard = ref(""), said = ref("");
const err = ref("");
const micOn = ref(false);
const timingLine = ref("");
const prevCount = ref(0);          // messages in the saved voice conversation (kept separately from the typed Nox chat)
const batch = ref(null);            // a batch of file/task changes Nox proposed: only a TAP on Accept runs it (never a spoken yes)
const proposals = ref(null);       // tasks Nox suggested; they are added only after a yes (spoken or tapped)
const showTimings = getTimings();
const scroller = ref(null);         // the scrolling conversation area
const log = ref([]);                // earlier turns of this voice conversation, oldest first: [{ who: "you" | "nox", text }]; the current turn is heard/said
const hasContent = computed(() => !!(log.value.length || heard.value || said.value || batch.value || proposals.value));
// Keep the newest words and cards in view as they arrive, unless you have scrolled up to read something earlier (your own new words always jump down).
// The watcher runs before the page updates, so it can tell whether you were at the bottom.
watch([heard, said, batch, proposals, err, () => log.value.length], (nv, ov) => {
  const el = scroller.value; if (!el) return;
  const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
  if (atBottom || nv[0] !== ov[0]) nextTick(() => { el.scrollTop = el.scrollHeight; });
});
// the finished turn moves up into the conversation so it stays on screen
function archiveTurn() {
  if (heard.value) log.value.push({ who: "you", text: heard.value });
  if (said.value) log.value.push({ who: "nox", text: said.value });
  heard.value = ""; said.value = "";
}
const labels = { starting: "Starting…", listening: "Ready", thinking: "Thinking", speaking: "Speaking", paused: "Paused" };

let ctx = null, stream = null, proc = null, src = null, wake = null, rate = 48000;
let turn = 0, ctrl = null, turnTimer = null, thinkTimer = null;
let frames = [], keyDown = false, pointerDown = false;
let player = null;   // { items: [{text, p}], pumping, streamDone, audio, t }

const now = () => performance.now();
const fail = msg => { err.value = msg; stopTurn(); state.value = "paused"; };

// ---- microphone (kept open so a press starts instantly; frames are kept only while held) ----
async function openMic() {
  if (!micSupported()) throw Object.assign(new Error("secure"), { name: "SecurityError" });
  stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
  const AC = window.AudioContext || window.webkitAudioContext;
  ctx = new AC();
  if (ctx.state === "suspended") await ctx.resume().catch(() => {});
  rate = ctx.sampleRate;
  src = ctx.createMediaStreamSource(stream);
  proc = ctx.createScriptProcessor(2048, 1, 1);
  proc.onaudioprocess = e => onFrame(new Float32Array(e.inputBuffer.getChannelData(0)));
  const mute = ctx.createGain(); mute.gain.value = 0;   // the processor must be connected to run, but must not play the mic back
  src.connect(proc); proc.connect(mute); mute.connect(ctx.destination);
  try { if (navigator.wakeLock) wake = await navigator.wakeLock.request("screen"); } catch (e) { /* optional */ }
  micOn.value = true;
}
function closeMic() {
  try { if (proc) { proc.onaudioprocess = null; proc.disconnect(); } if (src) src.disconnect(); } catch (e) { /* already closed */ }
  if (stream) stream.getTracks().forEach(t => t.stop());
  if (ctx) ctx.close().catch(() => {});
  if (wake) wake.release().catch(() => {});
  stream = ctx = proc = src = wake = null; micOn.value = false;
}
function onFrame(frame) {
  level.value = holding.value ? rms(frame) : 0;
  if (holding.value) frames.push(frame);
}

// ---- push-to-talk ----
function pressDown() {
  if (holding.value || state.value === "paused" || state.value === "starting" || !micOn.value) return;
  if (state.value === "speaking" || state.value === "thinking") { stopTurn(); said.value = said.value ? said.value + " …" : ""; }   // pressing interrupts Nox
  err.value = ""; frames = []; holding.value = true; state.value = "listening";
  try { if (navigator.vibrate) navigator.vibrate(18); } catch (e) { /* not supported */ }     // a small buzz on a phone: you know it is listening
}
function pressUp() {
  if (!holding.value) return;
  holding.value = false; level.value = 0;
  const got = frames; frames = [];
  const ms = got.reduce((n, f) => n + f.length, 0) / rate * 1000;
  if (ms < MIN_HOLD_MS) { err.value = "Hold the button (or Space) while you talk, then let go."; return; }
  handleUtterance(got);
}
function isTyping(e) { const t = e.target; return t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable); }
function onKeyDown(e) {
  if (e.code !== "Space" || isTyping(e)) return;
  e.preventDefault();
  if (e.repeat || keyDown) return;
  keyDown = true; pressDown();
}
function onKeyUp(e) { if (e.code !== "Space") return; if (keyDown) { e.preventDefault(); keyDown = false; pressUp(); } }
function onBlur() { if (keyDown) { keyDown = false; pressUp(); } }
function owlDown(e) { e.preventDefault(); try { e.currentTarget.setPointerCapture(e.pointerId); } catch (x) { /* optional */ } pointerDown = true; pressDown(); }
function owlUp() { if (pointerDown) { pointerDown = false; pressUp(); } }

// ---- one turn: speech -> text -> reply (streamed) -> voice ----
async function transcribe(blob) {
  const cid = Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
  const r = await fetch("/api/stt/transcribe?cid=" + cid, { method: "POST", headers: { "Content-Type": "audio/wav" }, body: blob });
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.statusText);
  const t0 = now();
  while (now() - t0 < 30000) {
    await new Promise(res => setTimeout(res, 120));
    const s = await (await fetch("/api/chatjob/" + j.job)).json();
    if (s.status === "done") return (s.reply && s.reply.text) || "";
    if (s.status === "error") throw new Error(s.error);
  }
  throw new Error("It took too long.");
}

async function handleUtterance(got) {
  const my = ++turn, T = { eos: now() };
  err.value = "";
  state.value = "thinking";
  clearTimeout(thinkTimer);   // "Thinking" with no sentence for too long: give up on this turn and listen again
  thinkTimer = setTimeout(() => { if (my === turn && state.value === "thinking") { stopTurn(); err.value = "That took too long, so I stopped. Hold to talk again."; state.value = "listening"; } }, TALK.thinkTimeoutMs);
  let text = "";
  try { text = (await transcribe(encodeWav(got, rate, 16000, TALK.padMs))).trim(); }
  catch (e) { if (my === turn) fail("Speech-to-text (Whisper) isn't working: " + e.message); return; }
  if (my !== turn) return;
  T.transcript = now();
  if (!isUsableTranscript(text)) { state.value = "listening"; err.value = "I didn't catch that. Hold to talk again."; return; }
  archiveTurn();
  heard.value = text;
  if (isStopCommand(text)) { end(); return; }
  // a spoken answer to "shall I add these tasks?"
  if (proposals.value) {
    const items = proposals.value;
    if (isYes(text)) { await addProposals(items, my); return; }
    proposals.value = null;
    if (isNo(text)) { await speakLine("Okay, I left the tracker alone.", my); return; }
  }
  await runTalk(text, my, T);
}

async function addProposals(items, my) {
  proposals.value = null;
  let n = 0;
  try {
    for (const r of items) {
      const j = await api("/api/task", { topic: r.topic, task: { title: r.title, status: "todo", due: r.due || "", priority: r.priority || "", notes: r.notes || "" } });
      app.setTopics(j.topics); n++;
    }
    await speakLine("Done. I added " + n + (n === 1 ? " task" : " tasks") + " to the tracker.", my);
  } catch (e) { err.value = "Couldn't add the task: " + e.message; state.value = "listening"; }
}

// Say one short line in Nox's voice (used for confirmations).
async function speakLine(line, my) {
  const v = app.voice || (await app.loadVoice());
  ctrl = new AbortController();
  player = { items: [], pumping: false, streamDone: true, audio: null, my, T: {}, v, first: true };
  said.value = "";
  enqueue(line, my);
}

async function runTalk(text, my, T) {
  const last = log.value[log.value.length - 1];
  const prior = said.value || (last && last.who === "nox" ? last.text : "");   // Nox's previous reply (it has just moved up into the conversation)
  ctrl = new AbortController();
  turnTimer = setTimeout(() => { if (my === turn) { ctrl.abort(); fail("That took too long, so I stopped (over a minute)."); } }, TALK.turnTimeoutMs);
  const v = app.voice || (await app.loadVoice());
  if (!v.tts) { fail("The voice (Kokoro) isn't running on the laptop, so I can't speak. Check it in Settings."); return; }
  await app.ensureModels();
  player = { items: [], pumping: false, streamDone: false, audio: null, my, T, v, first: true };
  said.value = "";
  const askActions = wantsActions(text);
  const askTasks = !askActions && wantsTask(text, prior);
  batch.value = null;
  if (askActions || askTasks) {
    // A change request: no free reply from the model (it used to say "I can't create tasks" just before the card). The card is built first
    // and Nox says what is on it.
    try {
      const pr = await runJob(askActions ? "/api/quick/actions" : "/api/quick/tasks", { text, model: app.model, topic: app.chatTopic || "", log: "talk" });
      if (my !== turn) return;
      if (askActions && pr && (pr.plan || (pr.offers && pr.offers.length))) batch.value = { plan: pr.plan || { id: "", actions: [] }, skipped: pr.skipped || [], offers: pr.offers || [] };
      if (askActions && pr && !pr.plan) noteCard("none");
      if (askTasks && pr && pr.proposals && pr.proposals.length) { proposals.value = pr.proposals; noteCard("proposed"); }
      const line = (pr && (pr.intro || pr.said)) || "";
      if (line) enqueue(line, my);
    } catch (e) {
      if (my !== turn) return;
      fail("Couldn't put that list together: " + e.message);
      return;
    }
    player.streamDone = true;
    pump(my);
    return;
  }
  try {
    const r = await fetch("/api/talk", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text, model: app.model }), signal: ctrl.signal });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || r.statusText);
    const reader = r.body.getReader(), dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (my !== turn) { reader.cancel().catch(() => {}); return; }
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n")) >= 0) {
        const line = buf.slice(0, i).trim(); buf = buf.slice(i + 1);
        if (!line) continue;
        const ev = JSON.parse(line);
        if (ev.error) { fail("The local model (Ollama) had a problem: " + ev.error); return; }
        if (ev.sentence) enqueue(ev.sentence, my);
      }
    }
    const autoTasks = looksActionable(text);      // (explicit change and task requests were handled above, before any model reply)
    if (autoTasks && my === turn) {
      try {
        const pr = await runJob("/api/quick/tasks", { text, model: app.model, topic: app.chatTopic || "", auto: true });
        if (my === turn && pr && pr.proposals && pr.proposals.length) {
          proposals.value = pr.proposals;
          const first = pr.proposals[0].title, more = pr.proposals.length - 1;
          enqueue("Shall I add " + (more ? first + " and " + more + " more" : first) + " to the tracker? Say yes or no.", my);
        } else if (my === turn && pr && pr.said) enqueue(pr.said, my);
      } catch (e) { /* the spoken reply already happened; a failed suggestion is not worth an error screen */ }
    }
  } catch (e) {
    if (my !== turn) return;                      // interrupted on purpose
    fail(e.name === "AbortError" ? "That was cancelled." : "Couldn't reach Nox's brain (the local model): " + e.message);
    return;
  }
  if (my !== turn) return;
  player.streamDone = true;
  pump(my);
}

function enqueue(sentence, my) {
  if (my !== turn) return;
  if (player.first) { player.T.firstSentence = now(); clearTimeout(thinkTimer); }
  const v = player.v;
  const p = fetch("/api/tts", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text: sentence, voice: v.voice, speed: v.speed }), signal: ctrl.signal })
    .then(async r => { if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || "The voice didn't answer."); return URL.createObjectURL(await r.blob()); });
  p.catch(() => {});   // handled when it is awaited
  player.items.push({ text: sentence, p });
  pump(my);
}

async function pump(my) {
  const pl = player;
  if (!pl || pl.pumping || pl.my !== my) return;
  pl.pumping = true;
  while (pl.items.length && my === turn) {
    const item = pl.items.shift();
    let url;
    try { url = await item.p; } catch (e) { if (my === turn) fail("The voice (Kokoro) isn't working: " + e.message); pl.pumping = false; return; }
    if (my !== turn) { URL.revokeObjectURL(url); break; }
    if (!holding.value) state.value = "speaking";
    said.value = (said.value ? said.value + " " : "") + item.text;
    if (pl.first) { pl.first = false; pl.T.firstAudio = now(); }
    await new Promise(res => {
      const a = new Audio(url); pl.audio = a;
      const done = () => { URL.revokeObjectURL(url); res(); };
      a.onended = done; a.onerror = done;
      a.play().catch(done);
    });
    pl.audio = null;
  }
  pl.pumping = false;
  if (my === turn && pl.streamDone && !pl.items.length) {
    clearTimeout(turnTimer);
    if (pl.T && pl.T.eos) logTimings(pl.T);
    if (!holding.value) state.value = "listening";
    loadPrev();
  }
}

function logTimings(T) {
  const d = (a, b) => (T[a] != null && T[b] != null ? Math.round(T[b] - T[a]) : null);
  const row = { speechEndToTranscript: d("eos", "transcript"), transcriptToFirstSentence: d("transcript", "firstSentence"), firstSentenceToFirstAudio: d("firstSentence", "firstAudio"), total: d("eos", "firstAudio") };
  (window.__talkTimings = window.__talkTimings || []).push(row);
  timingLine.value = "release → transcript " + row.speechEndToTranscript + " ms · → first sentence " + row.transcriptToFirstSentence + " ms · → first audio " + row.firstSentenceToFirstAudio + " ms · total " + row.total + " ms";
}

// Stop whatever the turn is doing right now (speaking, waiting for the reply, or transcribing).
function stopTurn() {
  turn++; clearTimeout(turnTimer); clearTimeout(thinkTimer);
  if (ctrl) { try { ctrl.abort(); } catch (e) { /* done */ } ctrl = null; }
  if (player) { if (player.audio) { try { player.audio.pause(); } catch (e) { /* done */ } } for (const it of player.items) it.p.then(u => URL.revokeObjectURL(u)).catch(() => {}); player = null; }
}
function stopNow() { stopTurn(); holding.value = false; frames = []; state.value = "listening"; }
function toggleMute() {
  holding.value = false; frames = [];
  if (state.value === "paused") { err.value = ""; state.value = "listening"; }
  else { stopTurn(); state.value = "paused"; }
}
function end() { stopTurn(); closeMic(); emit("close"); }
function proposalsDone(n) { proposals.value = null; if (n) { archiveTurn(); said.value = "Added " + n + (n === 1 ? " task" : " tasks") + " to the tracker."; } }

// On opening, show the saved voice conversation so you can scroll back through it (the laptop keeps it until you tap New).
async function loadPrev(fill) {
  try {
    const m = (await api("/api/talk/history")).messages;
    prevCount.value = m.length;
    cardFromHistory(m);
    if (fill && !log.value.length && !heard.value && !said.value)
      log.value = m.filter(x => x.content && (x.role === "user" || x.role === "assistant")).map(x => ({ who: x.role === "user" ? "you" : "nox", text: !x.card ? x.content : x.content.replace(/^\(Tracker card\)\s*/, "📋 ") }));
  } catch (e) { /* not important */ }
}
async function newConversation() {
  try { await api("/api/talk/clear", {}); prevCount.value = 0; log.value = []; heard.value = said.value = ""; err.value = ""; } catch (e) { err.value = e.message; }
}
async function start() {
  err.value = ""; state.value = "starting";
  try { await openMic(); }
  catch (e) { closeMic(); err.value = friendlyMicError(e); state.value = "paused"; return; }
  state.value = "listening";
}
onMounted(() => { start(); loadPrev(true); window.addEventListener("keydown", onKeyDown); window.addEventListener("keyup", onKeyUp); window.addEventListener("blur", onBlur); });
onBeforeUnmount(() => { window.removeEventListener("keydown", onKeyDown); window.removeEventListener("keyup", onKeyUp); window.removeEventListener("blur", onBlur); stopTurn(); closeMic(); });
</script>

<template>
  <div class="talk" role="dialog" :aria-label="'Talk with ' + props.name">
    <VesperPeek :quiet="state === 'listening' && !holding" :busy="holding || state === 'thinking' || state === 'speaking'" />
    <!-- the conversation scrolls in its own area; the hold button and controls stay fixed at the bottom, so nothing can cover them -->
    <!-- top: status and Nox stay put, always the same size; only the conversation below scrolls -->
    <div class="ttop">
      <div class="tstate">{{ holding ? "Listening… let go when done" : labels[state] }}</div>
      <button class="towl" :class="[state, { hear: holding }]" :style="{ '--lv': Math.min(1, level * 8) }" :title="'Hold to talk (or hold Space)'" :aria-label="'Hold to talk to ' + props.name"
              @pointerdown="owlDown" @pointerup="owlUp" @pointercancel="owlUp" @contextmenu.prevent>
        <NoxIcon class="towlicon" :size="120" blink />
      </button>
      <div class="tname">{{ props.name }}</div>
    </div>
    <div ref="scroller" class="tmid" :class="{ busy: hasContent }">
      <div v-if="hasContent" class="tlines">
        <div v-for="(m, i) in log" :key="i" class="tlw" :class="{ me: m.who === 'you' }"><div class="tlabel">{{ m.who === "you" ? "You" : props.name }}</div><div class="tl">{{ m.text }}</div></div>
        <div v-if="heard" class="tlw me"><div class="tlabel">You</div><div class="tl">{{ heard }}</div></div>
        <div v-if="said" class="tlw"><div class="tlabel">{{ props.name }}</div><div class="tl">{{ said }}</div></div>
        <ActionBatch v-if="batch" :key="batch.plan.id || 'none'" :plan="batch.plan" :skipped="batch.skipped" :offers="batch.offers" style="margin:0;text-align:left" />
        <TaskProposals v-if="proposals" :key="proposals.map(p => p.title).join('|')" :items="proposals" style="margin:0;text-align:left" @done="proposalsDone" />
      </div>
      <div v-if="err" class="terr">{{ err }}</div>
      <div v-if="showTimings && timingLine" class="meta tdebug">{{ timingLine }}</div>
      <div v-if="!hasContent" class="meta thint">Press and hold the big button (or the owl, or the Space bar on a laptop) while you talk, and let go when you are done. Pressing while I speak interrupts me. Headphones work best. Say “stop” to end.</div>
      <div v-if="log.length && !heard && !said" class="meta thint">Your voice conversation stays here until you tap New (the old one is then kept in History).</div>
    </div>
    <div class="tbottom">
    <button class="holdbar" :class="{ on: holding }" :disabled="state === 'paused' || state === 'starting'" aria-label="Hold to talk"
            @pointerdown="owlDown" @pointerup="owlUp" @pointercancel="owlUp" @contextmenu.prevent>{{ holding ? "Listening… let go to send" : "Hold to talk" }}</button>
    <div class="tbtns">
      <button v-if="prevCount || log.length || heard || said" class="tbtn" title="Save this voice conversation and start a new one" @click="newConversation">New</button>
      <button v-if="state === 'thinking' || state === 'speaking'" class="tbtn send" title="Stop and be ready again" @click="stopNow">
        <svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2"/></svg> Stop
      </button>
      <button class="tbtn" @click="state === 'paused' && !micOn ? start() : toggleMute()">{{ state === "paused" ? (micOn ? "Resume" : "Try again") : "Mute" }}</button>
      <button class="tbtn end" @click="end">End</button>
    </div>
    </div>
  </div>
</template>

<style scoped>
/* Three parts: .ttop (status, owl, name) and .tbottom (hold button + controls) never move or shrink; .tmid (conversation, cards) scrolls between them.
   Every child is flex: none so nothing can be squeezed smaller than its content and spill over its neighbours (the old overlap). */
.talk { position: fixed; inset: 0; z-index: 60; background: var(--bg); display: flex; flex-direction: column; text-align: center;
  padding: 16px 16px calc(12px + env(safe-area-inset-bottom)); }
.ttop { flex: none; display: flex; flex-direction: column; align-items: center; gap: 8px; padding-bottom: 10px; border-bottom: 1px solid var(--line); position: relative; z-index: 1; }
.tmid { flex: 1 1 auto; min-height: 0; overflow-y: auto; overscroll-behavior: contain; display: flex; flex-direction: column; align-items: center; gap: 12px; padding: 4px 0 12px; }
.tmid > * { flex: none; }
.tmid:not(.busy)::before, .tmid:not(.busy)::after { content: ""; flex: 1 1 0; }   /* centred when there is nothing to scroll; top-aligned once it can */
.tbottom { flex: none; display: flex; flex-direction: column; align-items: center; gap: 10px; padding-top: 10px; border-top: 1px solid var(--line); background: var(--bg); }
.tstate { font-size: 1.25rem; font-weight: 600; min-height: 28px; }
.towl { width: 190px; height: 190px; border-radius: 50%; border: 0; background: var(--nox-tile); display: grid; place-items: center; flex: none;
  box-shadow: 0 0 0 calc(var(--lv, 0) * 22px) color-mix(in srgb, var(--accent) 30%, transparent); transition: box-shadow .08s linear, transform .1s;
  touch-action: none; user-select: none; -webkit-user-select: none; -webkit-touch-callout: none; }
.towl.speaking { animation: noxpulse 1.6s ease-in-out infinite; }
.towl.thinking { opacity: .7; }
.towl.paused { opacity: .45; }
.towl.hear { transform: scale(.96); box-shadow: 0 0 0 calc(10px + var(--lv, 0) * 22px) color-mix(in srgb, var(--accent) 35%, transparent); }
@keyframes noxpulse { 0%, 100% { transform: scale(1); } 50% { transform: scale(1.05); } }
.tname { font-weight: 600; }
.tlines { width: 100%; max-width: 440px; display: flex; flex-direction: column; gap: 8px; }
.tlines > * { flex: none; }
.tl { background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 8px 12px; text-align: left; overflow-wrap: anywhere; }
.tlw { text-align: left; }
.tlw.me .tl { background: color-mix(in srgb, var(--accent) 12%, var(--card)); }
.tlabel { font-size: 0.75rem; color: var(--mute); margin: 0 0 3px 6px; }
.terr { color: var(--hi); max-width: 440px; }
.tdebug { max-width: 440px; font-size: 0.75rem; }
.thint { max-width: 360px; }
.holdbar { width: min(440px, 100%); min-height: 96px; border-radius: 22px; border: 2px solid var(--accent); background: var(--card); color: var(--ink); font-size: 1.25rem; font-weight: 600;
  touch-action: none; user-select: none; -webkit-user-select: none; -webkit-touch-callout: none; flex: none; }
.holdbar.on { background: var(--accent); color: var(--card); transform: scale(.98); }
.holdbar:disabled { opacity: .4; }
.tbtns { display: flex; justify-content: center; gap: 8px; width: min(440px, 100%); }
.tbtn { flex: 1 1 0; min-width: 0; padding: 14px 8px; border-radius: 99px; border: 1px solid var(--line); background: var(--card); color: var(--ink); font-size: 1rem; white-space: nowrap; }
/* shorter phones: a smaller (but still fixed) owl so the conversation keeps enough room */
@media (max-height: 760px) { .towl { width: 140px; height: 140px; } .towlicon { width: 92px; height: 92px; } }
@media (max-height: 700px) { .holdbar { min-height: 72px; } .tbtn { padding: 11px 6px; }  }
.tbtn.send { display: inline-flex; align-items: center; justify-content: center; gap: 8px; background: var(--accent); border-color: var(--accent); color: var(--card); }
.tbtn.end { background: #c0392b; border-color: #c0392b; color: #fff; }
</style>
