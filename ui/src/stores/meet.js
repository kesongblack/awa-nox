import { defineStore } from "pinia";
import { ref } from "vue";
import { api, sleep } from "../api";
import { friendlyMicError, startRecording } from "../lib/recorder";
import { useApp } from "./app";
import { useChat } from "./chat";

// Meetings: record on the phone (sent to the laptop in small pieces as it goes) or upload a recording. The laptop
// transcribes it with Whisper in the background and saves a local-only document, a 🎙 row and a chat note.
// The state lives here (not in the dialog) so closing the dialog never loses a recording or a transcription in progress.
export const useMeet = defineStore("meet", () => {
  const app = useApp();
  const chat = useChat();
  const phase = ref("idle");      // idle | recording | sending | working | done | error
  const title = ref("Meeting");
  const language = ref("");
  const seconds = ref(0);
  const prog = ref({ done: 0, total: 0, tail: "", state: "" });
  const msg = ref("");
  const nspk = ref(0);
  const docName = ref("");   // the saved transcript, once done (so the dialog can offer to edit it)
  const liveText = ref(""), liveDraft = ref(""), liveNote = ref("");   // the transcript so far, while recording
  let poller = null;
  let rec = null, timer = null, id = "", ctx = null;
  let chunks = [], sent = 0, sending = false, stopped = false;
  let recPass = "";   // lets this one recording keep sending audio (and finish) while the app is locked; it can read nothing
  const busy = () => ["recording", "sending", "working"].includes(phase.value);

  // A request for this recording: with the recording pass, and the recording id and topic in the address (the laptop checks both).
  async function recPost(path, body) {
    const r = await fetch(path + "?" + qs({ topic: ctx.topic, id }), { method: "POST", headers: { "Content-Type": "application/json", ...(recPass ? { "X-AWA-Rec": recPass } : {}) }, body: JSON.stringify(body) });
    const j = await r.json();
    if (r.status === 401) { window.dispatchEvent(new Event("awa-locked")); throw new Error("The app is locked. Enter your PIN, and the recording will be sent."); }
    if (!r.ok) throw new Error(j.error || r.statusText);
    return j;
  }

  const newId = () => Math.random().toString(36).slice(2, 10) + Date.now().toString(36);
  const qs = o => Object.entries(o).filter(([, v]) => v !== undefined && v !== "").map(([k, v]) => k + "=" + encodeURIComponent(v)).join("&");

  async function pushChunks() {
    if (sending) return;
    sending = true;
    let fails = 0;
    try {
      while (sent < chunks.length) {
        const b = chunks[sent];
        try {
          const r = await fetch("/api/meeting/chunk?" + qs({ topic: ctx.topic, id, seq: sent, language: language.value }), { method: "POST", headers: { "Content-Type": b.type || "audio/webm", ...(recPass ? { "X-AWA-Rec": recPass } : {}) }, body: b });
          const j = await r.json();
          if (r.status === 401) { window.dispatchEvent(new Event("awa-locked")); await sleep(3000); continue; }   // locked and no pass: the audio waits on the phone for the PIN
          if (r.status === 409 && typeof j.next === "number") { sent = j.next; continue; }   // the laptop is missing an earlier piece: resend from there
          if (!r.ok) throw new Error(j.error || r.statusText);
          sent++; fails = 0;
        } catch (e) {
          if (++fails > 60 && stopped) throw new Error("Couldn't reach the laptop to send the recording. It is kept on this phone until you try again.");
          await sleep(Math.min(1000 * fails, 5000));   // a dropped signal just waits
        }
      }
    } finally { sending = false; }
  }

  async function start(t, lang, n) {
    if (phase.value !== "idle" && phase.value !== "done" && phase.value !== "error") return;
    ctx = { topic: app.chatTopic, conv: chat.curConv(app.chatTopic) };
    title.value = (t || "").trim() || "Meeting";
    language.value = lang || ""; nspk.value = Number(n) || 0;
    id = newId(); chunks = []; sent = 0; stopped = false; msg.value = ""; recPass = "";
    try {
      rec = await startRecording({ timeslice: 6000, onChunk: b => { chunks.push(b); pushChunks().catch(() => {}); } });
    } catch (e) { msg.value = friendlyMicError(e); phase.value = "error"; return; }
    api("/api/meeting/warm", { topic: ctx.topic, id, language: language.value }).then(j => { recPass = j.pass || ""; }).catch(() => {});   // load the speech model while the first seconds are recorded; the answer carries the recording pass
    phase.value = "recording"; seconds.value = 0; liveText.value = liveDraft.value = liveNote.value = "";
    poller = setInterval(async () => {
      try {
        if (app.locked) return;            // the live text is not shown (or fetched) while the app is locked; the recording goes on
        const s = await api("/api/meeting/status?id=" + id);
        if (s.live) { liveText.value = s.live.text; liveDraft.value = s.live.draft; liveNote.value = s.live.error || ""; }
      } catch (e) { /* the connection comes back by itself */ }
    }, 2000);
    timer = setInterval(() => { seconds.value = Math.floor(rec.seconds()); }, 500);
  }

  async function stop() {
    if (phase.value !== "recording") return;
    clearInterval(timer); clearInterval(poller);
    phase.value = "sending";
    stopped = true;
    try {
      await rec.stop();                      // the last piece arrives through onChunk before this resolves
      await sleep(50);
      await pushChunks();
      while (sent < chunks.length) await sleep(500);
      let j;
      for (;;) {     // locked with no usable pass (e.g. the laptop restarted): wait for the PIN instead of losing the recording
        try { j = await recPost("/api/meeting/finish", { topic: ctx.topic, id, title: title.value, language: language.value, conv: ctx.conv, speakers: nspk.value }); break; }
        catch (e) { if (!app.locked) throw e; await sleep(3000); }
      }
      recPass = "";
      watch(j.id || id);
    } catch (e) { msg.value = e.message; phase.value = "error"; }
  }

  function cancelRecording() {
    clearInterval(timer); clearInterval(poller);
    if (rec) rec.cancel();
    rec = null; chunks = []; phase.value = "idle";
    if (id) recPost("/api/meeting/cancel", { topic: ctx.topic, id }).catch(() => {});   // the laptop deletes the pieces it received
    recPass = "";
  }

  // A recording file picked on the phone or laptop (voice memo, Teams/Zoom audio…).
  async function uploadAudio(file, t, lang, n) {
    ctx = { topic: app.chatTopic, conv: chat.curConv(app.chatTopic) };
    title.value = (t || "").trim() || file.name.replace(/\.[^.]+$/, "") || "Meeting";
    language.value = lang || ""; nspk.value = Number(n) || 0; msg.value = ""; phase.value = "sending";
    id = newId();
    try {
      const r = await fetch("/api/meeting/upload?" + qs({ topic: ctx.topic, id, title: title.value, name: file.name, language: language.value, conv: ctx.conv, speakers: nspk.value }),
        { method: "POST", headers: { "Content-Type": file.type || "application/octet-stream" }, body: file });
      const j = await r.json();
      if (!r.ok) throw new Error(j.error || r.statusText);
      watch(id);
    } catch (e) { msg.value = e.message === "Failed to fetch" ? "Couldn't reach the laptop. Check your connection and try again." : e.message; phase.value = "error"; }
  }

  // Follow the transcription until it finishes (it keeps running on the laptop even if you leave this screen).
  async function watch(mid) {
    phase.value = "working"; prog.value = { done: 0, total: 0, tail: "", state: "queued" };
    const mine = ctx;
    for (let miss = 0; ;) {
      await sleep(2000);
      if (app.locked) continue;           // locked: the laptop keeps transcribing; progress shows again after the PIN
      let s;
      try { s = await api("/api/meeting/status?id=" + mid); miss = 0; } catch (e) { if (app.locked) continue; if (++miss > 90) { msg.value = "Lost contact with the laptop. The transcript will still appear in the topic when it is ready."; phase.value = "error"; return; } continue; }
      prog.value = { done: s.done_s || 0, total: s.total_s || 0, tail: s.tail || "", state: s.state };
      if (s.state === "error") { msg.value = s.error || "The transcription failed."; phase.value = "error"; return; }
      if (s.state === "unknown") { msg.value = "The laptop restarted before it finished. Upload the recording again."; phase.value = "error"; return; }
      if (s.state === "done") {
        msg.value = "Saved “" + s.name + "”"; docName.value = s.name;
        phase.value = "done";
        try { await app.load(); } catch (e) { /* the list refreshes next time */ }
        chat.addMeetingNote(mine.topic, mine.conv, title.value, s.name, fmt(s.duration));
        return;
      }
    }
  }

  const fmt = sec => { sec = Math.floor(sec || 0); const h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60), s = sec % 60; return h ? `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}` : `${m}:${String(s).padStart(2, "0")}`; };
  function reset() { if (phase.value === "done" || phase.value === "error") { phase.value = "idle"; msg.value = ""; docName.value = ""; } }

  return { busy, docName, phase, title, language, seconds, prog, msg, liveText, liveDraft, liveNote, start, stop, cancelRecording, uploadAudio, reset, fmt };
});
