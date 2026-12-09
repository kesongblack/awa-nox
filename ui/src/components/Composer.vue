<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { api, uploadFile, uploadJob } from "../api";
import { friendlyMicError, micSupported, startRecording } from "../lib/recorder";
import { stopSpeaking } from "../lib/tts";
import { registerBack } from "../lib/backnav";
import { useApp } from "../stores/app";
import { useChat } from "../stores/chat";
import { useUi } from "../stores/ui";
import IconSend from "./IconSend.vue";

const app = useApp();
const chat = useChat();
const ui = useUi();

const text = ref(sessionStorage.getItem("awa.draft") || "");   // an unsent message survives a refresh
watch(text, v => { try { sessionStorage.setItem("awa.draft", v); } catch (e) { /* not important */ } });
const ta = ref(null);
const hint = ref("");
const menuOpen = ref(false);
const menuView = ref("main");   // main | upload | slash: the + menu has two small sub-menus
const toggleMenu = () => { menuView.value = "main"; menuOpen.value = !menuOpen.value; };
// Tapping or clicking anywhere else (or pressing Escape) closes the + menu.
const awayClose = e => { if (menuOpen.value && !(e.target.closest && e.target.closest(".menu, .plus"))) menuOpen.value = false; };
const escClose = e => { if (e.key === "Escape") menuOpen.value = false; };
onMounted(() => { document.addEventListener("pointerdown", awayClose); document.addEventListener("keydown", escClose); });
const unBack = registerBack(8, () => { if (menuOpen.value) { menuOpen.value = false; return true; } return false; });
onBeforeUnmount(() => { unBack(); document.removeEventListener("pointerdown", awayClose); document.removeEventListener("keydown", escClose); });

// Slash commands typed at the start of a message. To add one: add a line here and handle it in send().
const SLASH = [
  { cmd: "/diagram", usage: "/diagram Name: what to draw", insert: "/diagram ", desc: "Draw a diagram (flowchart, process, swimlanes) as an editable draw.io file." },
  { cmd: "/doc", usage: "/doc Name: what it should say", insert: "/doc ", desc: "Write a new document called Name, or change the existing one with that name." },
];
const slashHints = computed(() => /^\/[a-z]*$/i.test(text.value) ? SLASH.filter(c => c.cmd.startsWith(text.value.toLowerCase())) : []);
function useSlash(c) { text.value = c.insert; menuOpen.value = false; nextTick(() => { grow(); ta.value && ta.value.focus(); }); }
const docOn = ref(false);       // a document / file request is being composed
const fileT = ref(null);        // a file from the allowed folders (instead of an AWA document name)
const docName = ref("");
const fileMode = ref("ask");    // for a file: "ask" = answer a question about it, "change" = propose an edit
let modeTouched = false;
const known = ref([]);          // names of the topic's AWA documents, for the name suggestions
const touch = matchMedia("(pointer: coarse)").matches;

// Dropping a file anywhere on the chat screen uploads it, exactly like Upload a file or photo.
const dropping = ref(false);
let dragDepth = 0;
const hasFiles = e => e.dataTransfer && [...(e.dataTransfer.types || [])].includes("Files");
const onDragEnter = e => { if (hasFiles(e)) { e.preventDefault(); dragDepth++; dropping.value = true; } };
const onDragOver = e => { if (hasFiles(e)) e.preventDefault(); };
const onDragLeave = e => { if (hasFiles(e) && --dragDepth <= 0) { dragDepth = 0; dropping.value = false; } };
const onDropFile = e => {
  if (!hasFiles(e)) return;
  e.preventDefault(); dragDepth = 0; dropping.value = false;
  const files = [...e.dataTransfer.files];
  if (files.length > 1) say("One file at a time: I took “" + files[0].name + "”.");
  if (files[0]) uploadOne(files[0]);
};
onMounted(() => {
  app.ensureModels(); nextTick(grow);
  window.addEventListener("dragenter", onDragEnter); window.addEventListener("dragover", onDragOver);
  window.addEventListener("dragleave", onDragLeave); window.addEventListener("drop", onDropFile);
});
onBeforeUnmount(() => {
  window.removeEventListener("dragenter", onDragEnter); window.removeEventListener("dragover", onDragOver);
  window.removeEventListener("dragleave", onDragLeave); window.removeEventListener("drop", onDropFile);
});

let hintTimer;
function say(t) { hint.value = t; clearTimeout(hintTimer); hintTimer = setTimeout(() => { hint.value = ""; }, 4000); }
// The Cloud switch (off = Local, on = Cloud). It stays off by itself; with it on, every send shows a preview you must approve.
const cloudOn = computed(() => app.cloudOn);
async function cloudClick() {
  if (app.cloudOn) { app.cloudOn = false; return; }
  const st = await app.checkClaude();
  if (!st.installed) { say("Claude Code isn't installed in Ubuntu, so the cloud route isn't available."); return; }
  if (!st.logged_in) { say("Claude isn't signed in in Ubuntu. Run `claude auth login` in an Ubuntu terminal first."); return; }
  app.cloudOn = true;
  say("Cloud is on. Before anything is sent you'll see exactly what would leave, and approve it.");
}

// A gentle suggestion, never an automatic switch: if the message reads like a request to write a document, offer to make it one.
const DOC_NOUNS = "memo|report|letter|email|e-mail|note|notes|document|doc|summary|minutes|proposal|plan|policy|procedure|sop|checklist|outline|agenda|handover|brief|template|guide|announcement";
const DOC_REQUEST = new RegExp("\\b(write|draft|create|prepare|compose|put together|make me|generate)\\b[^.?!\\n]{0,45}?\\b(" + DOC_NOUNS + ")\\b", "i");
const suggestion = ref(null);   // { name }
let dismissedFor = "";
function suggestDoc(t) {
  if (docOn.value || fileT.value || /^\//.test(t.trim())) return null;
  const m = t.match(DOC_REQUEST);
  if (!m) return null;
  // a name from the up-to-two words just before the noun, e.g. "write a short handover note ..." -> "Handover note"
  const STOP = new Set(["a", "an", "the", "me", "short", "quick", "brief", "new", "one", "some", "please", "to", "of", "for", "about", "on", "regarding", "from", "with", "that", "this", "these", "those", "my", "our", "your", "their", "and", "in", "at", "by", "as"]);
  let end = m.index + m[0].length;   // "handover note": the match stops at "handover", so also take a following noun like "note"
  const more = t.slice(end).match(new RegExp("^(?:\\s+(?:" + DOC_NOUNS + ")\\b)+", "i"));
  if (more) end += more[0].length;
  const words = t.slice(0, end).replace(/^.*\b(write|draft|create|prepare|compose|generate|put together|make me)\b/i, "").split(/\s+/).filter(Boolean);
  const noun = words.length ? words[words.length - 1].replace(/[^\w-]/g, "") : m[2];
  const keep = [];
  for (let i = words.length - 2; i >= 0 && keep.length < 2; i--) { const w = words[i].replace(/[^\w-]/g, ""); if (!w || STOP.has(w.toLowerCase())) break; keep.unshift(w); }
  const name = [...keep, noun].join(" ").toLowerCase();
  return { name: name.charAt(0).toUpperCase() + name.slice(1) };
}
watch(text, t => {
  if (!t.trim()) { dismissedFor = ""; suggestion.value = null; return; }
  const s = suggestDoc(t);
  suggestion.value = s && dismissedFor !== s.name ? s : null;
});
async function acceptSuggestion() {
  const name = suggestion.value.name;
  suggestion.value = null;
  await setDoc(true);
  docName.value = name;
}
function dismissSuggestion() { dismissedFor = suggestion.value.name; suggestion.value = null; }

// Until you pick a mode yourself, it follows what you type: questions and "summarize" read the file, anything else edits it.
const ASK_WORDS = /\b(summari[sz]e|summary|explain|what|who|when|where|why|which|how|list|find|tell me|read|review|check|extract|describe|is there|are there|does|do you|can you tell|key points|main points|overview)\b|\?\s*$/i;
function setMode(m) { fileMode.value = m; modeTouched = true; }
// An existing document (stored by the app, including attached Claude Code conversations) works the same way as a file: Ask or Change.
const existingDoc = computed(() => !fileT.value && !!docName.value.trim() && known.value.some(n => n.toLowerCase() === docName.value.trim().toLowerCase()));
const hasTarget = computed(() => !!fileT.value || existingDoc.value);
watch(text, t => { if (hasTarget.value && !modeTouched) fileMode.value = !t.trim() || ASK_WORDS.test(t) ? "ask" : "change"; });
watch(docName, () => { modeTouched = false; fileMode.value = !text.value.trim() || ASK_WORDS.test(text.value) ? "ask" : "change"; });
const noteText = () => fileT.value ? (fileT.value.repo ? "will answer from the code" : isRO.value ? "read-only: ask about it" : fileMode.value === "ask" ? "will answer from the file" : "will propose a change")
  : !docName.value.trim() ? "" : existingDoc.value ? (fileMode.value === "ask" ? "existing: will answer from it" : "existing: will propose a change") : "new";

async function setDoc(on) {
  docOn.value = on; fileT.value = null; menuOpen.value = false;
  if (!on) { docName.value = ""; return; }
  try { known.value = (await api("/api/docs?topic=" + encodeURIComponent(app.chatTopic))).docs.map(d => d.name); } catch (e) { known.value = []; }
}
// A file that already exists in one of your allowed folders: the next message says what to change in it.
function setFile(f) { docOn.value = true; fileT.value = f; fileMode.value = "ask"; modeTouched = false; menuOpen.value = false; loadPdfInfo(f); nextTick(() => ta.value && ta.value.focus()); }
// PDFs and pictures can be read and asked about, not changed. A long PDF gets a page range, so only the pages you need are read (scans use OCR, which is slow).
const READ_ONLY = /\.(pdf|png|jpe?g|webp|bmp|tiff?)$/i;
const isRO = computed(() => !!fileT.value && !fileT.value.repo && READ_ONLY.test(fileT.value.name || ""));
const pdfInfo = ref(null), pages = ref(""), vision = ref(false);
async function loadPdfInfo(f) {
  pdfInfo.value = null; pages.value = "";
  if (f.repo || !READ_ONLY.test(f.name || "")) return;
  try {
    const i = await api("/api/pdf/info?path=" + encodeURIComponent(f.path));
    pdfInfo.value = i;
    if (i.kind === "pdf" && (i.pages > 40 || (i.scanned || []).length > 15)) pages.value = "1-" + Math.min(i.pages, 40);
  } catch (e) { pdfInfo.value = { kind: "error", why: e.message }; }
}
watch(fileT, v => { vision.value = false; if (!v) { pdfInfo.value = null; pages.value = ""; } });
// A code repository (a folder in an allowed location): questions only, answered from its README, project files and matching code.
const setRepo = f => setFile({ ...f, repo: true });

// Upload a file from the phone into the laptop's upload folder; it then becomes the target of the next message.
const fileIn = ref(null);
async function onPicked(e) {
  const f = e.target.files && e.target.files[0];
  e.target.value = "";
  if (f) uploadOne(f);
}
async function uploadOne(f) {
  say("Uploading " + f.name + "…");
  try {
    const r = await uploadFile(f, app.chatTopic);
    setFile({ name: r.name, path: r.path });
    say(READ_ONLY.test(r.name) ? "Uploaded “" + r.name + "”. Ask a question about it." : "Uploaded “" + r.name + "”. Say what to change in it.");
  } catch (er) { say(er.message); }
}

// Voice: tap the mic, speak, tap again. The laptop transcribes it locally and the words land in the box (or send themselves in voice mode).
const micOk = micSupported();
const micState = ref("idle");   // idle | rec | busy
const recSecs = ref(0);
let recorder = null, recTimer = null;
async function micClick() {
  if (micState.value === "busy") return;
  if (micState.value === "rec") return finishMic();
  stopSpeaking();
  const v = app.voice || (await app.loadVoice());
  if (!v.available) { say("Speech-to-text isn't ready on the laptop (the Whisper model is missing)."); return; }
  try { recorder = await startRecording(); } catch (e) { say(friendlyMicError(e)); return; }
  micState.value = "rec"; recSecs.value = 0; menuOpen.value = false;
  recTimer = setInterval(() => { recSecs.value = Math.floor(recorder.seconds()); }, 500);
}
async function finishMic() {
  clearInterval(recTimer);
  micState.value = "busy";
  say("Transcribing on the laptop…");
  try {
    const blob = await recorder.stop();
    recorder = null;
    if (blob.size < 1500) { say("That was too short. Tap the mic and try again."); return; }
    const r = await uploadJob("/api/stt/transcribe", blob);
    const t = (r.text || "").trim();
    if (!t) { say("I didn't catch any speech."); return; }
    text.value = (text.value.trim() ? text.value.trim() + " " : "") + t;
    nextTick(grow);
    if (app.voiceMode) send(); else nextTick(() => ta.value && ta.value.focus());
  } catch (e) { say(e.message); }
  finally { micState.value = "idle"; }
}
function toggleVoiceMode() {
  app.setVoiceMode(!app.voiceMode);
  if (!app.voiceMode) stopSpeaking();
  say(app.voiceMode ? "Voice mode on: voice messages send themselves and replies are read aloud (by the voice on this laptop)." : "Voice mode off.");
}
const mmss = s => Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");

// A roomier box on a laptop or desktop (about four lines, growing up to a tall one); the compact one stays on phones.
const roomy = () => false;   // the Chat tab box stays compact; the roomier box is only in Nox's floating chat
function grow() { const e = ta.value; if (!e) return; const lo = roomy() ? 104 : 44, hi = roomy() ? 340 : 150; e.style.height = lo + "px"; e.style.height = Math.min(Math.max(e.scrollHeight, lo), hi) + "px"; }

// Sends one message. With Cloud on, the chat store first shows the preview and waits for your approval; if you decline,
// it answers false and the text stays in the box.
async function go(t, doc, after) {
  const ok = await chat.sendChat(t, doc, { speak: app.voiceMode });
  if (ok === false) return;
  text.value = ""; nextTick(grow);
  if (after) after();
}

function send() {
  menuOpen.value = false;
  const t = text.value.trim();
  if (!t) return;
  const dg = t.match(/^\/diagram\s+([^:\n]+?)\s*:\s*([\s\S]+)$/i);   // /diagram Name: what to draw
  if (dg) { chat.makeDiagram(dg[1].trim(), dg[2].trim()); text.value = ""; nextTick(grow); return; }
  if (/^\/diagram\b/i.test(t)) { say("Use: /diagram Name: what to draw, e.g. /diagram Audit approval: request, review, approve or reject"); return; }
  const m = t.match(/^\/doc\s+([^:\n]+?)\s*:\s*([\s\S]+)$/i);   // /doc Name: what it should say
  if (m) { go(m[2].trim(), { name: m[1].trim() }); return; }
  if (/^\/doc\b/i.test(t)) { say("Use: /doc Name: what it should say"); return; }
  const unknown = t.match(/^\/([a-z]+)(?=\s|$)/i);
  if (unknown && !SLASH.some(c => c.cmd === "/" + unknown[1].toLowerCase())) { say("“/" + unknown[1] + "” isn't a command. Press + then Slash commands to see them."); return; }
  if (docOn.value && fileT.value) {
    const f = fileT.value;
    if (f.repo) { go(t, { name: f.name, path: f.path, ask: true, repo: true }); return; }   // a repository is read-only: always a question
    if (isRO.value && vision.value) { go(t, { name: f.name, path: f.path, ask: true, vision: true }); return; }   // look at the picture with the local vision model
    if (isRO.value) { go(t, { name: f.name, path: f.path, ask: true, pages: pages.value.trim() }); return; }   // PDFs and pictures: always a question
    if (fileMode.value === "ask") { go(t, { name: f.name, path: f.path, ask: true }); return; }  // the file stays attached for follow-up questions
    go(t, { name: f.name, path: f.path }, () => setDoc(false)); return;
  }
  if (docOn.value) {
    const name = docName.value.trim();
    if (!name) { say("Give the document a name first."); return; }
    if (existingDoc.value && fileMode.value === "ask") { go(t, { name, ask: true }); return; }  // stays attached for follow-ups
    go(t, { name }, () => setDoc(false)); return;
  }
  go(t, undefined, () => ta.value && ta.value.focus());
}
// Phones and tablets: Enter inserts a newline and the Send button sends. Desktop: Enter sends, Shift+Enter inserts a newline.
const onKey = e => { if (e.key === "Enter" && !e.shiftKey && !touch) { e.preventDefault(); send(); } };
</script>

<template>
  <div class="chatin">
    <div v-if="dropping" class="dropzone"><div>Drop the file to upload it</div></div>
    <div v-if="menuOpen" class="menu">
      <template v-if="menuView === 'main'">
        <button @click="setDoc(true)">Document: write or change one</button>
        <button @click="menuView = 'upload'">Upload a file or photo…</button>
        <button @click="menuOpen = false; ui.meeting = true">Meeting: record or upload…</button>
        <button @click="menuOpen = false; ui.openPicker(setRepo, 'dir')">Code repository…</button>
        <button @click="menuOpen = false; ui.google = true">Google Drive and Calendar…</button>
        <button @click="menuView = 'slash'">Slash commands…</button>
      </template>
      <template v-else-if="menuView === 'upload'">
        <div class="hint">Where is the file?</div>
        <button @click="menuOpen = false; fileIn.click()">From this device (phone or computer)</button>
        <button @click="menuOpen = false; ui.openPicker(setFile)">From the laptop's folders</button>
        <div class="hint">You can also drag a file onto the chat.</div>
        <button class="back" @click="menuView = 'main'">← Back</button>
      </template>
      <template v-else>
        <div class="hint">Type one at the start of a message. Tap one to start it.</div>
        <button v-for="c in SLASH" :key="c.cmd" @click="useSlash(c)"><b>{{ c.usage }}</b><span class="meta" style="display:block">{{ c.desc }}</span></button>
        <button class="back" @click="menuView = 'main'">← Back</button>
      </template>
    </div>
    <input ref="fileIn" type="file" accept=".docx,.xlsx,.pptx,.md,.txt,.pdf,image/*" style="display:none" @change="onPicked" />
    <div v-if="hint" class="hint">{{ hint }}</div>

    <div v-if="suggestion && !docOn" class="chip" style="background:var(--bg);border-radius:12px;padding:6px 10px">
      <span class="meta" style="margin:0;flex:1">📄 Make this a document called “{{ suggestion.name }}”?</span>
      <button class="mini" @click="acceptSuggestion">Yes</button>
      <button class="mini" title="No, just chat" @click="dismissSuggestion">✕</button>
    </div>

    <div v-if="docOn" class="chip">
      <span>{{ fileT ? (fileT.repo ? "🗂" : "📁") : "📄" }}</span>
      <span v-if="fileT" class="fname">{{ fileT.name }}</span>
      <input v-if="!fileT" v-model="docName" class="dname" list="docnames" placeholder="Document name" />
      <div v-if="hasTarget && !(fileT && fileT.repo) && !isRO" class="seg" style="border-radius:99px">
        <button :class="{ on: fileMode === 'ask' }" style="padding:5px 12px;font-size:13px" @click="setMode('ask')">Ask</button>
        <button :class="{ on: fileMode === 'change' }" style="padding:5px 12px;font-size:13px" @click="setMode('change')">Change</button>
      </div>
      <datalist id="docnames"><option v-for="n in known" :key="n" :value="n"></option></datalist>
      <span class="meta">{{ noteText() }}</span>
      <button class="mini" title="Cancel" @click="setDoc(false)">✕</button>
      <div v-if="isRO && pdfInfo" class="meta" style="flex-basis:100%">
        <template v-if="pdfInfo.kind === 'pdf'">
          PDF · {{ pdfInfo.pages }} page{{ pdfInfo.pages === 1 ? "" : "s" }}
          <label class="pgs">Pages <input v-model="pages" placeholder="all" inputmode="text" maxlength="20" /></label>
          <span v-if="(pdfInfo.scanned || []).length">· {{ pdfInfo.scanned.length }} scanned page{{ pdfInfo.scanned.length === 1 ? "" : "s" }} (read with OCR, about 1 to 3 seconds each). Choose a range to read only what you need.</span>
        </template>
        <template v-else-if="pdfInfo.kind === 'image'">
          Picture ·
          <label class="pgs"><input v-model="vision" type="checkbox" style="width:18px;height:18px" /> Look at the picture itself (local vision model; slower)</label>
          <span v-if="!vision">Otherwise the writing in it is read with OCR (it can contain mistakes).</span>
          <span v-else>Ask what is in it. The first answer takes about a minute while the model loads, and the chat model reloads afterwards.</span>
        </template>
        <template v-else-if="pdfInfo.kind === 'error'">Couldn't check this file: {{ pdfInfo.why }}</template>
        <template v-if="pdfInfo.available === false"> PDF reading isn't installed on the laptop.</template>
      </div>
    </div>

    <div v-if="slashHints.length" class="chip" style="background:var(--bg);border-radius:12px;padding:6px 10px;flex-direction:column;align-items:flex-start;gap:2px">
      <button v-for="c in slashHints" :key="c.cmd" class="mini" style="width:100%;text-align:left" @click="useSlash(c)"><b>{{ c.usage }}</b> <span class="meta" style="display:inline">{{ c.desc }}</span></button>
    </div>
    <textarea ref="ta" v-model="text" rows="1" :placeholder="docOn ? (hasTarget ? (fileT && fileT.repo ? 'Ask about this code, e.g. What is it for?' : fileMode === 'ask' ? 'Ask something about it, e.g. Summarize it' : 'What should change?') : 'What should it say, or what should change?') : (cloudOn ? 'Message (☁ you will preview it before it is sent)…' : 'Message (stays on this laptop)…')"
              @input="grow" @keydown="onKey" @focus="menuOpen = false"></textarea>

    <div class="crow">
      <button class="plus" title="Add" @click="toggleMenu">+</button>
      <!-- Off = Local (stays on this laptop). On = Cloud: every send is previewed and needs your approval. -->
      <button class="cloudsw" :class="{ on: cloudOn }" role="switch" :aria-checked="cloudOn"
              :aria-label="cloudOn ? 'Cloud is on' : 'Local only: cloud is off'" :title="cloudOn ? 'Cloud on' : 'Local only (cloud off)'" @click="cloudClick">
        <span class="knob">
          <svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true"><path d="M19.4 10.04A7.5 7.5 0 0 0 5.1 8.6 5.5 5.5 0 0 0 6 19.5h12.5a4.5 4.5 0 0 0 .9-8.96z"/></svg>
        </span>
      </button>
      <select class="msel" :value="app.model" @change="app.pickModel($event.target.value)">
        <option v-for="m in app.models || []" :key="m.id" :value="m.id">{{ m.label }}</option>
      </select>
      <button class="voicesw" :class="{ on: app.voiceMode }" :title="app.voiceMode ? 'Voice mode on: replies are read aloud' : 'Voice mode off'" :aria-pressed="app.voiceMode" @click="toggleVoiceMode">{{ app.voiceMode ? "🔊" : "🔈" }}</button>
      <button v-if="micOk" class="micbtn" :class="{ on: micState === 'rec', busy: micState === 'busy' }" :title="micState === 'rec' ? 'Tap to stop' : 'Speak (tap, talk, tap again)'" @click="micClick">
        <svg v-if="micState !== 'rec'" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v4"/></svg>
        <span v-else style="font-size:11px;font-weight:600">{{ mmss(recSecs) }}</span>
      </button>
      <button class="go" title="Send" aria-label="Send" @click="send"><IconSend /></button>
    </div>
  </div>
</template>
