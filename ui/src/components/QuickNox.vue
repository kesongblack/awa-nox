<script setup>
import { ask } from "../lib/dialogs";
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { registerBack } from "../lib/backnav";
import { api, runJob, uploadJob } from "../api";
import { friendlyMicError, micSupported, startRecording } from "../lib/recorder";
import { speak, stopSpeaking } from "../lib/tts";
import { useApp } from "../stores/app";
import { useUi } from "../stores/ui";
import NoxIcon from "./NoxIcon.vue";
import TalkScreen from "./TalkScreen.vue";
import IconSend from "./IconSend.vue";
import { secretPhrase, openStoryChat } from "../lib/private";
import IconHeadset from "./IconHeadset.vue";
import { cameo } from "../lib/vesper";
import CloudSwitch from "./CloudSwitch.vue";
import ModelPicker from "./ModelPicker.vue";
import TopicScope from "./TopicScope.vue";
import { useChat } from "../stores/chat";
import TaskProposals from "./TaskProposals.vue";
import { cardAnswer, cardFromHistory, liveCardId, looksActionable, noteCard, wantsActions, wantsTask } from "../lib/taskintent";
import ActionBatch from "./ActionBatch.vue";
import { openRemember } from "../lib/remember";
const lastUser = i => { for (let k = i - 1; k >= 0; k--) if (msgs.value[k].role === "user") return msgs.value[k].content; return ""; };

// A floating button that opens a quick chat with the assistant on any screen. It needs no topic, always uses the LOCAL model
// (never the cloud) and keeps its own history, so it never mixes into your topic chats. Long-press the button (or tap the mic)
// to start talking straight away; when you stop, the words are sent.
const props = defineProps({ home: Boolean });   // home: the Nox-first layout's front screen (the same chat, as a page instead of a pop-up)
const app = useApp();
const ui = useUi();
const chat = useChat();
const open = ref(false);
const msgs = ref([]);
const text = ref("");
const busy = ref(false);
const hint = ref("");
let hintTimer = null;
// short confirmations ("Saved…", "Voice on…") fade away on their own; progress and error messages stay
watch(hint, v => { clearTimeout(hintTimer); if (/^(Saved|Voice (on|off))/.test(v)) hintTimer = setTimeout(() => { if (hint.value === v) hint.value = ""; }, 3500); });
const name = ref("Nox");
const box = ref(null), ta = ref(null);
const micOk = micSupported();
const talking = ref(false);   // the full-screen hands-free Talk view
onMounted(() => { if (cameo.preview) talking.value = true; });   // "Show me now" in Settings: the visit happens in Talk
const micState = ref("idle");   // idle | rec | busy
let recorder = null;

// The message box grows with what you type, like the one in a topic chat.
function grow() { const el = ta.value; if (!el) return; el.style.height = "44px"; el.style.height = Math.min(el.scrollHeight, 150) + "px"; }
const scroll = () => nextTick(() => { if (box.value) box.value.scrollTop = box.value.scrollHeight; });
async function load() {
  try {
    const h = (await api("/api/quick/history")).messages;
    cardFromHistory(h);        // a follow-up to a waiting or declined card goes back to the card
    msgs.value = h.map(m => ({ role: m.role, voice: !!m.voice, cloud: !!m.cloud, content: !m.card ? m.content : (m.content || "").replace(/^\(Tracker card\)\s*/, "📋 ") }));
  }
  catch (e) { hint.value = e.message; }
  scroll();
  resumePending();
}
// After a refresh: a reply still being written on the laptop shows as waiting again and appears when it is ready.
let resuming = false;
async function resumePending() {
  if (resuming || busy.value) return;
  let jobs = [];
  try { jobs = (await api("/api/quick/pending")).jobs; } catch (e) { return; }
  if (!jobs.length) return;
  resuming = true; busy.value = true;
  const slot = { role: "assistant", content: "…", pending: true };
  msgs.value.push(slot); scroll();
  for (let i = 0; i < 600; i++) {
    await new Promise(r => setTimeout(r, 1500));
    let j; try { j = await api("/api/chatjob/" + jobs[0]); } catch (e) { continue; }
    if (j.status === "done" || j.status === "error") break;
  }
  try { msgs.value = (await api("/api/quick/history")).messages.map(m => ({ role: m.role, cloud: !!m.cloud, content: !m.card ? m.content : (m.content || "").replace(/^\(Tracker card\)\s*/, "📋 ") })); } catch (e) { slot.pending = false; slot.content = "The reply is ready: reopen this chat to see it."; }
  busy.value = false; resuming = false; scroll();
}
async function loadName() {
  try { const s = app.settings || (await app.loadSettings()); name.value = (s.persona_name || "").trim() || "Nox"; } catch (e) { /* keep the default */ }
}
onMounted(() => { loadName(); app.ensureModels(); if (props.home) open.value = true; if (props.home) { fitHeader(); window.addEventListener("resize", fitHeader); if (ui.noxHistory) wantHistory(); } });
onBeforeUnmount(() => window.removeEventListener("resize", fitHeader));
// The Nox-first screen fills the space under the top bar, so the message bar stays put at the bottom while only the messages scroll.
function fitHeader() { const h = document.querySelector("header"); if (h) document.documentElement.style.setProperty("--hh", h.offsetHeight + "px"); }
// Menu > History: show the saved conversations (once the chat has loaded, so the current one is counted).
function wantHistory() { ui.noxHistory = false; open.value = true; load().then(showHistory); }
watch(() => ui.noxHistory, v => { if (v && props.home) wantHistory(); });
// The + menu (Nox-first): the same Add menu as the Classic chat bar, limited to what works without a topic.
const plusOpen = ref(false);
const plusKind = ref("");        // set while the + menu is asking which topic
const togglePlus = () => { plusKind.value = ""; plusOpen.value = !plusOpen.value; };
// Documents, files, code and slash commands belong to a topic: pick it, and the same screen switches to it with that ready.
function openTopic(name) {
  plusOpen.value = false;
  ui.chatIntent = plusKind.value;
  app.chatTopic = name;
  if (!props.home) open.value = false;
  app.goTab("chat");
}
const awayClose = e => { if (plusOpen.value && !(e.target.closest && e.target.closest(".menu, .plus"))) plusOpen.value = false; };
onMounted(() => document.addEventListener("pointerdown", awayClose));
onBeforeUnmount(() => document.removeEventListener("pointerdown", awayClose));
// Back: leave the Talk screen, then the history views, then close the Nox panel.
const unBack = registerBack(10, () => {
  if (talking.value) { talking.value = false; return true; }
  if (plusOpen.value) { plusOpen.value = false; return true; }
  if (!open.value) return false;
  if (view.value !== "chat") { view.value = "chat"; return true; }
  if (props.home) return false;
  open.value = false; return true;
});
onBeforeUnmount(unBack);
watch(open, v => { if (v) { view.value = "chat"; loadName(); load().then(() => ta.value && ta.value.focus()); } else { stopSpeaking(); } });

// Cloud on: the message goes to Claude through the same gate as everywhere else (you see exactly what would leave, and approve it).
// Claude is not given the tracker, files or anything said to the model on the laptop.
async function sendCloud(t) {
  busy.value = true; hint.value = "";
  const action = { type: "nox", text: t };
  let pv;
  try { pv = await api("/api/cloud/preview", { action }); } catch (e) { hint.value = e.message; busy.value = false; return; }
  if (!(await ui.askCloud(pv))) { busy.value = false; return; }
  text.value = "";
  msgs.value.push({ role: "user", content: t, cloud: true });
  msgs.value.push({ role: "assistant", content: "…", pending: true, cloud: true });
  const slot = msgs.value[msgs.value.length - 1];
  scroll();
  try {
    slot.content = await runJob("/api/cloud/send", { action, hash: pv.hash, approved: true });
    if (app.voiceMode && slot.content) { const v = app.voice || (await app.loadVoice()); speak(slot.content, { voice: v.voice, speed: v.speed }).catch(() => {}); }
  } catch (e) { slot.content = e.message; slot.error = true; }
  slot.pending = false; busy.value = false; scroll();
}

async function send() {
  const t = text.value.trim();
  if (!t || busy.value) return;
  const secret = await secretPhrase(t);
  if (secret) { text.value = ""; hint.value = ""; if (!props.home) open.value = false; if (secret === "story") openStoryChat(); else app.goTab("venting"); return; }
  const ans = cardAnswer(t);
  if (ans && liveCardId()) {            // "go" / "yes" / "no" to the card on screen: the card runs it (same as its buttons); no model reply
    text.value = ""; hint.value = "";
    msgs.value.push({ role: "user", content: t }); scroll();
    window.dispatchEvent(new CustomEvent("awa-card-answer", { detail: { ans, said: t } }));
    return;
  }
  if (app.cloudOn) { await sendCloud(t); return; }
  text.value = ""; hint.value = ""; busy.value = true;
  msgs.value.push({ role: "user", content: t });
  const slot = { role: "assistant", content: "…", pending: true };
  msgs.value.push(slot); scroll();
  const prevReply = [...msgs.value].reverse().find((m, i) => i > 1 && m.role === "assistant" && !m.pending);
  const askActions = wantsActions(t);
  const askTasks = !askActions && wantsTask(t, prevReply ? prevReply.content : "");
  let card = null;
  try {
    await app.ensureModels();
    if (askActions || askTasks) {
      // A change request: the card is built first, and Nox's reply says what is on it ("I'll move “X” to Features once you tap Accept").
      const r = await runJob(askActions ? "/api/quick/actions" : "/api/quick/tasks", { text: t, model: app.model, topic: app.chatTopic || "", log: "quick" });
      slot.content = (r && r.intro) || (r && r.said) || "";
      card = r;
    } else {
      slot.content = await runJob("/api/quick", { text: t, model: app.model });
    }
    slot.pending = false;
    if (app.voiceMode && slot.content) {
      const v = app.voice || (await app.loadVoice());
      speak(slot.content, { voice: v.voice, speed: v.speed }).catch(() => {});
    }
  } catch (e) { slot.content = e.message; slot.pending = false; slot.error = true; }
  busy.value = false; scroll();
  if (slot.error) return;
  if (card && askActions && !card.plan) noteCard("none");
  if (card && askActions) showActions(card);
  else if (card) { showTasks(card); if (card.proposals && card.proposals.length) noteCard("proposed"); }   // a correction to the Add card goes back to a card
  else if (looksActionable(t)) await proposeTasks(t, true);      // no trigger words: Nox looks for a to-do in what was said, and stays silent if there is none
}
function showActions(r) {
  if (r && (r.plan || (r.offers && r.offers.length))) msgs.value.push({ role: "assistant", content: "", batch: r.plan || { id: "", actions: [] }, skipped: r.skipped || [], offers: r.offers || [] });
  scroll();
}
function showTasks(r) {
  if (r && r.proposals && r.proposals.length) msgs.value.push({ role: "assistant", content: "", proposals: r.proposals });
  scroll();
}
// (Change requests: Nox proposes changes to files and tasks as a before/after card; nothing happens until you tap Accept on it. See send().)
// Nox suggests tasks from what was said; they only reach the tracker after you tap Add on the card.
async function proposeTasks(t, auto = false) {
  try {
    const r = await runJob("/api/quick/tasks", { text: t, model: app.model, topic: app.chatTopic || "", auto });
    if (r && r.proposals && r.proposals.length) { msgs.value.push({ role: "assistant", content: "", proposals: r.proposals }); }
    else if (r && r.said) { msgs.value.push({ role: "assistant", content: r.said, local: true }); }
  } catch (e) { hint.value = e.message; }
  scroll();
}
const CHIPS = ["What's due this week?", "Show the latest minutes", "What did I decide last week?"];
function useChip(t) { if (busy.value) return; text.value = t; send(); }
function toggleVoice() {
  app.setVoiceMode(!app.voiceMode);
  if (!app.voiceMode) stopSpeaking();
  hint.value = app.voiceMode ? "Voice on: replies are read aloud." : "Voice off.";
}
watch(text, () => nextTick(grow));
const onKey = e => { if (e.key === "Enter" && !e.shiftKey && !matchMedia("(pointer: coarse)").matches) { e.preventDefault(); send(); } };

// New chat: the current conversation is saved as its own thread (nothing is deleted) and a fresh one starts.
async function newChat() {
  if (!msgs.value.length) { view.value = "chat"; hint.value = "This chat is already empty."; return; }
  try { await api("/api/quick/clear", {}); msgs.value = []; view.value = "chat"; hint.value = "Saved. Find it under History."; } catch (e) { hint.value = e.message; }
}
// History: the saved conversations. Tap one to read it, then continue it or delete it (delete moves it to a trash folder).
const view = ref("chat");        // chat | list | thread
const voiceShared = ref(true);   // typed chat and Talk share one history: no separate voice list
const topicChats = ref([]);       // every topic's conversations, listed under the saved Nox chats
async function loadTopicChats() {
  const all = await Promise.all(app.topics.map(async t => (await chat.loadConvs(t.name)).filter(c => c.count).map(c => ({ ...c, topic: t.name }))));
  topicChats.value = all.flat().sort((a, b) => (b.last || "").localeCompare(a.last || ""));
}
function openTopicChat(c) {
  app.chatTopic = c.topic; chat.switchConv(c.topic, c.id);
  if (!props.home) open.value = false;
  app.goTab("chat");
}
const threads = ref([]), voiceThreads = ref([]), voiceNow = ref(0), picked = ref(null), pickedMsgs = ref([]), pickedVoice = ref(false);
async function showHistory() {
  hint.value = "";
  try {
    threads.value = (await api("/api/quick/threads")).threads;
    const vt = await api("/api/talk/threads");
    voiceThreads.value = vt.threads; voiceShared.value = !!vt.shared;
    voiceNow.value = vt.shared ? 0 : (await api("/api/talk/history")).messages.length;
    await loadTopicChats();
    view.value = "list";
  } catch (e) { hint.value = e.message; }
}
async function openThread(t, voice = false) {
  try {
    pickedMsgs.value = (voice ? (t.id === "current" ? await api("/api/talk/history") : await api("/api/talk/thread?id=" + encodeURIComponent(t.id))) : await api("/api/quick/thread?id=" + encodeURIComponent(t.id))).messages;
    picked.value = t; pickedVoice.value = voice; view.value = "thread";
  } catch (e) { hint.value = e.message; }
}
async function continueThread() {
  try { await api("/api/quick/thread/open", { id: picked.value.id }); view.value = "chat"; await load(); } catch (e) { hint.value = e.message; }
}
async function deleteThread() {
  if (!await ask("Remove this saved chat from the list? It is moved to a trash folder on the laptop, not erased.")) return;
  try { await api("/api/quick/thread/delete", { id: picked.value.id }); await showHistory(); } catch (e) { hint.value = e.message; }
}
const fmtDate = ts => { const m = /^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})/.exec(ts || ""); return m ? m[3] + "/" + m[2] + "/" + m[1] + " " + m[4] + ":" + m[5] : ts; };

// Tap the mic, talk, tap again: the laptop transcribes it locally and the message is sent.
async function mic() {
  if (micState.value === "busy") return;
  if (micState.value === "rec") {
    micState.value = "busy"; hint.value = "Transcribing on the laptop…";
    try {
      const blob = await recorder.stop(); recorder = null;
      if (blob.size < 1500) { hint.value = "That was too short. Tap the mic and try again."; return; }
      const t = ((await uploadJob("/api/stt/transcribe", blob)).text || "").trim();
      hint.value = "";
      if (!t) { hint.value = "I didn't catch any speech."; return; }
      text.value = t; send();
    } catch (e) { hint.value = e.message; }
    finally { micState.value = "idle"; }
    return;
  }
  stopSpeaking();
  const v = app.voice || (await app.loadVoice());
  if (!v.available) { hint.value = "Speech-to-text isn't ready on the laptop."; return; }
  try { recorder = await startRecording(); micState.value = "rec"; hint.value = "Listening… tap the mic again to send."; }
  catch (e) { hint.value = friendlyMicError(e); }
}

// Long-press the floating button: open and start recording immediately. A short tap just opens the panel.
let pressTimer = null, longPressed = false;
function pressStart() {
  longPressed = false;
  pressTimer = setTimeout(() => { longPressed = true; open.value = true; nextTick(() => micOk && mic()); }, 500);
}
function pressEnd() { clearTimeout(pressTimer); }
function fabClick() { if (longPressed) { longPressed = false; return; } open.value = true; }
</script>

<template>
  <TalkScreen v-if="talking" :name="name" @close="talking = false; load()" />
  <template v-if="home || app.tab !== 'chat' || open">
    <button v-if="!open" class="noxfab" :title="'Talk to ' + name + ' (hold to speak)'" :aria-label="'Talk to ' + name" @click="fabClick"
            @pointerdown="pressStart" @pointerup="pressEnd" @pointerleave="pressEnd" @pointercancel="pressEnd" @contextmenu.prevent><NoxIcon :size="42" /></button>
    <div v-else-if="!home" class="noxdim" aria-hidden="true" @click="open = false"></div>
    <div v-if="open" class="noxsheet" :class="{ home }" :role="home ? 'region' : 'dialog'" :aria-label="'Quick chat with ' + name">
      <div class="noxhead">
        <span class="noxav"><NoxIcon :size="26" /></span><b>{{ name }}</b><span class="meta" style="margin:0">{{ app.cloudOn ? "cloud" : "local" }}</span>
        <button class="mini" title="Saves this conversation and starts a fresh one" aria-label="New chat" @click="newChat">＋ New chat</button>
        <button class="mini" title="Saved conversations" aria-label="History" @click="view === 'chat' ? showHistory() : (view = 'chat')">{{ view === 'chat' ? 'History' : 'Back' }}</button>
        <button v-if="!home" class="mini" title="Close" aria-label="Close" @click="open = false">✕</button>
      </div>
      <TopicScope v-if="home && view === 'chat'" class="noxscope" />
      <div v-if="view === 'list'" class="noxmsgs">
        <button v-if="msgs.length" class="noxthread" @click="view = 'chat'"><b>Current chat</b><span class="meta" style="margin:0">{{ msgs.length }} messages · tap to go back to it</span></button>
        <div class="meta" style="margin:0"><b>Saved chats</b> (this workspace)</div>
        <div v-if="!threads.length" class="meta">No saved chats yet. “New chat” saves the current conversation here.</div>
        <button v-for="t in threads" :key="t.id" class="noxthread" @click="openThread(t)"><b>{{ t.title }}</b><span class="meta" style="margin:0">{{ fmtDate(t.id) }} · {{ t.count }} messages</span></button>
        <div v-if="!voiceShared" class="meta" style="margin:8px 0 0"><b>Voice conversations</b> (Talk, kept apart from typed chats)</div>
        <button v-if="voiceNow && !voiceShared" class="noxthread" @click="openThread({ id: 'current', title: 'Current voice conversation', count: voiceNow }, true)"><b>Current voice conversation</b><span class="meta" style="margin:0">{{ voiceNow }} messages</span></button>
        <div v-if="!voiceShared && !voiceNow && !voiceThreads.length" class="meta">No voice conversations yet. Talk with the headphones button and they are saved here.</div>
        <button v-for="t in voiceThreads" :key="t.id" class="noxthread" @click="openThread(t, true)"><b>🎧 {{ t.title }}</b><span class="meta" style="margin:0">{{ fmtDate(t.id) }} · {{ t.count }} messages</span></button>
        <div v-if="topicChats.length" class="meta" style="margin:8px 0 0"><b>Topic conversations</b></div>
        <button v-for="c in topicChats" :key="c.topic + '|' + c.id" class="noxthread" @click="openTopicChat(c)"><b>{{ c.title }}</b><span class="meta" style="margin:0">{{ c.topic }} · {{ c.count }} messages</span></button>
      </div>
      <div v-else-if="view === 'thread'" class="noxmsgs">
        <div class="meta" style="margin:0">{{ picked.title }}{{ picked.id === "current" ? "" : " · " + fmtDate(picked.id) }} (read-only)</div>
        <div v-for="(m, i) in pickedMsgs" :key="i" class="noxrow" :class="m.role">
          <span v-if="m.role === 'assistant'" class="noxav sm"><NoxIcon :size="22" /></span>
          <div class="msg" :class="m.role">{{ m.content }}</div>
        </div>
        <div v-if="!pickedVoice" style="display:flex;gap:8px;margin-top:6px"><button class="pri" style="flex:1" @click="continueThread">Continue this chat</button><button class="mini" @click="deleteThread">Delete</button></div>
      </div>
      <div v-else ref="box" class="noxmsgs">
        <div v-if="!msgs.length && home" class="noxempty"><NoxIcon :size="64" /><b>Ask {{ name }}</b></div>
        <div v-else-if="!msgs.length" class="meta">Ask anything about your work. Tap the mic to talk instead.</div>
        <div v-for="(m, i) in msgs" :key="i" class="noxrow" :class="m.role">
          <span v-if="m.role === 'assistant'" class="noxav sm"><NoxIcon :size="22" /></span>
          <TaskProposals v-if="m.proposals" :items="m.proposals" style="margin:0;flex:1" @done="n => { m.proposals = null; m.content = n ? 'Added ' + n + ' task' + (n === 1 ? '' : 's') + ' to the tracker.' : 'OK, I left the tracker alone.'; m.local = true; }" />
          <ActionBatch v-else-if="m.batch" chat-answer :plan="m.batch" :skipped="m.skipped" :offers="m.offers" style="margin:0;flex:1" />
          <div v-else class="msg" :class="[m.role, { pending: m.pending, err: m.error }]"><span v-if="m.cloud && m.role === 'assistant' && !m.pending" title="Answered by Claude (cloud)">☁ </span><span v-if="m.voice && m.role === 'user'" title="Said out loud">🎙 </span>{{ m.content }}</div>
          <button v-if="m.role === 'assistant' && !m.pending && !m.error && !m.proposals && !m.batch && m.content" class="mini remb" title="Teach Nox from this reply" aria-label="Remember this" @click="openRemember(lastUser(i), m.content)">Remember</button>
        </div>
      </div>
      <div v-if="hint" class="noxhint">{{ hint }}</div>
      <div v-if="home && view === 'chat'" class="noxchips"><button v-for="c in CHIPS" :key="c" :disabled="busy" @click="useChip(c)">{{ c }}</button></div>
      <div v-if="view === 'chat'" class="noxbox">
        <div v-if="plusOpen" class="menu">
          <template v-if="!plusKind">
            <button @click="plusKind = 'upload'">Upload a file or photo…</button>
            <button @click="plusKind = 'doc'">Document: write or change one…</button>
            <button @click="plusKind = 'repo'">Code repository…</button>
            <button @click="plusKind = 'slash'">Slash commands…</button>
            <button @click="plusOpen = false; ui.meeting = true">Meeting: record or upload…</button>
            <button @click="plusOpen = false; ui.google = true">Google Drive and Calendar…</button>
            <button :aria-pressed="app.voiceMode" @click="plusOpen = false; toggleVoice()">Read replies aloud: {{ app.voiceMode ? "on" : "off" }}</button>
          </template>
          <template v-else>
            <div class="hint">Which topic is it for?</div>
            <button v-for="t in app.topics" :key="t.name" @click="openTopic(t.name)">{{ t.name }}</button>
            <div v-if="!app.topics.length" class="hint">Create a topic in the Tracker first.</div>
            <button class="back" @click="plusKind = ''">← Back</button>
          </template>
        </div>
        <textarea ref="ta" v-model="text" rows="1" :placeholder="app.cloudOn ? 'Message Claude (you see it before it is sent)…' : 'Message ' + name + '…'" @keydown="onKey" @input="grow" @focus="plusOpen = false"></textarea>
        <div class="crow">
          <button class="plus" title="Add" aria-label="Add" :aria-expanded="plusOpen" @click="togglePlus"><svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg></button>
          <CloudSwitch @say="m => hint = m" />
          <ModelPicker @say="m => hint = m" />
          <button v-if="micOk" class="talkbtn" title="Talk (hands-free)" aria-label="Talk (hands-free)" @click="plusOpen = false; stopSpeaking(); talking = true"><IconHeadset /></button>
          <button v-if="micOk" class="micbtn" :class="{ on: micState === 'rec', busy: micState === 'busy' }" :title="micState === 'rec' ? 'Tap to send' : 'Speak'" @click="mic">
            <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v4"/></svg>
          </button>
          <button class="go" title="Send" aria-label="Send" :disabled="busy || !text.trim()" @click="send"><IconSend /></button>
        </div>
      </div>
    </div>
  </template>
</template>

<style scoped>
.noxfab { position: fixed; right: 16px; bottom: calc(76px + env(safe-area-inset-bottom)); z-index: 30; width: 56px; height: 56px; border-radius: 50%; border: 0;
  background: var(--nox-tile); color: var(--card); font-weight: 700; font-size: 1.375rem; box-shadow: 0 4px 14px rgba(0,0,0,.3); touch-action: manipulation; user-select: none; -webkit-user-select: none; }
.noxsheet { position: fixed; right: 10px; left: 10px; bottom: calc(70px + env(safe-area-inset-bottom)); z-index: 30; max-width: 460px; margin-left: auto; max-height: 70vh;
  display: flex; flex-direction: column; background: var(--card); border: 1px solid var(--line); border-radius: 16px; box-shadow: 0 8px 28px rgba(0,0,0,.35); overflow: hidden; }
.noxav { display: grid; place-items: center; width: 32px; height: 32px; border-radius: 50%; background: var(--nox-tile); flex: none; }
.noxav.sm { width: 26px; height: 26px; margin-top: 2px; }
.noxthread { display: flex; flex-direction: column; gap: 2px; text-align: left; padding: 10px 12px; border: 1px solid var(--line); border-radius: 12px; background: var(--bg); color: var(--ink); }
.noxrow { display: flex; gap: 6px; align-items: flex-start; }
.noxrow.user { justify-content: flex-end; }
.noxrow .msg { max-width: 82%; }
.noxfab { display: grid; place-items: center; }
.noxsheet.home { position: fixed; top: var(--hh, 56px); left: 0; right: 0; bottom: auto; height: calc(100dvh - var(--hh, 56px)); max-width: 760px; margin: 0 auto; padding: 0 12px calc(8px + env(safe-area-inset-bottom)); box-sizing: border-box; max-height: none; border: 0; border-radius: 0; box-shadow: none; background: var(--bg); z-index: 4; }
.noxfoot { padding: 6px 4px; flex: none; }
.noxsheet.home .noxhead { border-bottom: 0; padding-left: 0; padding-right: 0; }
.noxempty { margin: auto; display: flex; flex-direction: column; align-items: center; gap: 10px; font-size: 1.375rem; opacity: .9; }
.noxchips { display: flex; gap: 8px; overflow-x: auto; padding: 6px 2px 2px; flex: none; }
.noxchips button { flex: none; white-space: nowrap; border: 1px solid var(--line); background: var(--card); color: var(--ink); border-radius: 99px; padding: 8px 14px; font: inherit; font-size: 0.875rem; }
.noxchips button:disabled { opacity: .5; }
.noxdim { display: none; }
@media (max-width: 700px) { .noxdim { display: block; position: fixed; inset: 0; z-index: 29; background: rgba(0, 0, 0, .55); } }
.noxhead { display: flex; align-items: center; gap: 8px; padding: 10px 12px; border-bottom: 1px solid var(--line); }
.noxhead .meta { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.noxmsgs { flex: 1; overflow-y: auto; padding: 10px; display: flex; flex-direction: column; gap: 8px; min-height: 120px; }
.noxhint { padding: 6px 14px; font-size: 0.75rem; text-align: center; opacity: .75; }
.noxscope { flex: none; margin: 0 0 6px; }
.noxbox { position: relative; flex: none; display: flex; flex-direction: column; gap: 8px; margin: 6px 0 0; padding: 10px 10px 8px; background: var(--card); border: 1px solid var(--line); border-radius: 22px; box-shadow: 0 2px 12px #0003; }
.noxbox textarea { width: 100%; box-sizing: border-box; resize: none; height: 44px; max-height: 150px; line-height: 1.3; border: 0; background: transparent; color: var(--ink); padding: 6px 8px; outline: none; }
.noxbox .go:disabled { opacity: .45; }
.noxbox .crow { gap: 8px; }
</style>
