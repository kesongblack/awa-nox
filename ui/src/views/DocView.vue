<script setup>
import { wsUrl } from "../lib/workspace";
import { notify, ask, askText } from "../lib/dialogs";
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { api, runJob } from "../api";
import { fmtVersion } from "../lib/diff";
import { useApp } from "../stores/app";

// One document stored by the app: read it, change its label, ask the assistant for a change (reviewed first),
// restore an earlier version, download or delete it.
const app = useApp();
const { topic, name } = app.docOpen;
const d = ref(null), err = ref(""), instruction = ref(""), version = ref("");
const player = ref(null), now = ref(0);

// Meeting transcripts: write the minutes or pull out the action items with the local model, and add the action items to the tracker.
const isMeeting = computed(() => /^Meeting - /.test(name));
const sumBusy = ref(""), sumErr = ref(""), sumDone = ref(null), picks = ref([]), added = ref("");
async function summarize(kind) {
  sumBusy.value = kind; sumErr.value = ""; sumDone.value = null; added.value = "";
  try {
    const r = await runJob("/api/meeting/summarize", { topic, name, kind, model: app.model });
    sumDone.value = r; picks.value = r.items.map(i => ({ ...i, on: true }));
  } catch (e) { sumErr.value = e.message; }
  sumBusy.value = "";
}
async function addToTracker() {
  const chosen = picks.value.filter(p => p.on && p.title.trim());
  try {
    for (const p of chosen) {
      await api("/api/task", { topic, task: { title: p.title.trim(), status: "todo", kind: "meeting", due: p.due || "",
        notes: (p.owner ? "Owner: " + p.owner + ". " : "") + "From " + name } });
    }
    await app.load();
    added.value = "Added " + chosen.length + " task" + (chosen.length === 1 ? "" : "s") + " to “" + topic + "”.";
    picks.value = [];
  } catch (e) { sumErr.value = e.message; }
}
const renaming = ref(false), names = ref({}), renameBusy = ref(false);

// Editing the words yourself. A meeting transcript is edited paragraph by paragraph (the time and speaker stay as they are, and the player
// stays on screen so you can listen while you fix a word). Any other document opens as plain text. The previous version is kept.
const editing = ref(false), draft = ref([]), raw = ref(""), saveBusy = ref(false);
const TIMED = /^(\*\*\[\d+(?::\d+){1,2}\](?: [^*\n]+?:)?\*\*)\s*([\s\S]*)$/;
function startEdit() {
  if (isMeeting.value) draft.value = d.value.body.split(/\n{2,}/).map(p => {
    const m = p.match(TIMED);
    if (!m) return { head: "", text: p };
    const tm = m[1].match(/\[([\d:]+)\]/)[1], who = (m[1].match(/\] ([^*]+?):/) || [])[1] || "";
    return { head: m[1], t: tm, who, sec: toSec(tm), text: m[2] };
  });
  else raw.value = d.value.body;
  editing.value = true;
}
async function saveEdit() {
  const body = isMeeting.value ? draft.value.map(p => (p.head ? headOf(p) + " " : "") + p.text.trim()).filter(x => x.trim()).join("\n\n") : raw.value;
  saveBusy.value = true;
  try { await api("/api/doc/save", { topic, name, label: d.value.label, body }); editing.value = false; await load(); }
  catch (e) { notify(e.message); }
  saveBusy.value = false;
}
// Who said each paragraph can be changed while editing: pick another speaker, or type a new name.
const headOf = p => "**[" + p.t + "]" + (p.who ? " " + p.who + ":" : "") + "**";
const speakerChoices = computed(() => { const l = speakerList.value.slice(); for (const p of draft.value) if (p.who && !l.includes(p.who)) l.push(p.who); return l.length ? l : ["Speaker 1", "Speaker 2"]; });
async function pickSpeaker(p, v) {
  if (v === "__new") { const n = ((await askText("Name of the speaker", "")) || "").replace(/[*:\n]/g, " ").trim().slice(0, 40); if (n) p.who = n; return; }
  p.who = v;
}
const onEditKey = e => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); saveEdit(); } };
let poll = null;

// A meeting transcript keeps its recording: paragraphs that begin "**[m:ss]**" become buttons that jump to that moment.
const audioUrl = computed(() => d.value && d.value.audio ? wsUrl("/api/meeting/audio?topic=" + encodeURIComponent(topic) + "&id=" + d.value.audio.id) : "");
const toSec = t => t.split(":").map(Number).reduce((a, x) => a * 60 + x, 0);
// A transcript gets this layout with or without its recording; without one the times are just labels.
const parts = computed(() => {
  if (!d.value || !(d.value.audio || (isMeeting.value && /^\*\*\[\d+(?::\d+){1,2}\]/m.test(d.value.body)))) return null;
  return d.value.body.split(/\n{2,}/).map(p => {
    const m = p.match(/^\*\*\[(\d+(?::\d+){1,2})\](?: ([^*\n]+?):)?\*\*\s*([\s\S]*)$/);
    if (m) return { t: m[1], sec: toSec(m[1]), who: m[2] || "", text: m[3] };
    const h = p.match(/^#{1,6}\s+(.*)$/), note = p.match(/^\*([^*][\s\S]*)\*$/);
    return h ? { text: h[1], head: true } : note ? { text: note[1], note: true } : { text: p };
  });
});
const playing = i => {   // the paragraph being heard right now
  const ps = parts.value, p = ps[i];
  if (p.sec === undefined) return false;
  const next = ps.slice(i + 1).find(x => x.sec !== undefined);
  return now.value >= p.sec && (!next || now.value < next.sec);
};
// Speaker labels ("Speaker 1", or a name you gave them): a colour per person, and a form to rename them.
const speakerList = computed(() => (parts.value || []).reduce((a, p) => (p.who && !a.includes(p.who) ? [...a, p.who] : a), []));
const hue = who => (speakerList.value.indexOf(who) * 67 + 210) % 360;
// A long recording can come out with hundreds of "speakers": show a few until asked for the rest.
const FEW = 12, allSpeakers = ref(false);
const shownSpeakers = computed(() => allSpeakers.value ? speakerList.value : speakerList.value.slice(0, FEW));
const speakerState = computed(() => d.value && d.value.audio ? d.value.audio.speakers : "");
function startRename() { names.value = Object.fromEntries(speakerList.value.map(w => [w, w])); renaming.value = true; }
async function saveNames() {
  const map = {};
  for (const [from, to] of Object.entries(names.value)) if (to.trim() && to.trim() !== from) map[from] = to.trim();
  renameBusy.value = true;
  try { if (Object.keys(map).length) await api("/api/meeting/speakers", { topic, name, map }); renaming.value = false; await load(); }
  catch (e) { notify(e.message); }
  finally { renameBusy.value = false; }
}
function jump(sec) {
  const a = player.value;
  if (!a) return;
  a.currentTime = Math.max(0, sec - 1);   // a second early, so the first word isn't cut off
  a.play().catch(() => {});
}

async function load() {
  try {
    d.value = await api("/api/doc?topic=" + encodeURIComponent(topic) + "&name=" + encodeURIComponent(name));
    version.value = d.value.versions.length ? d.value.versions[d.value.versions.length - 1] : "";
    if (app.editOnOpen) { app.editOnOpen = false; startEdit(); }
  } catch (e) { err.value = e.message === "document not found" ? 'There is no document called "' + name + '" in ' + topic + " yet." : e.message; }
}
onMounted(() => {
  app.ensureModels(); load();
  // while the speaker labels are still being added in the background, check back
  poll = setInterval(() => { if (speakerState.value === "working") load(); }, 5000);
});
onBeforeUnmount(() => clearInterval(poll));

const versions = computed(() => d.value ? d.value.versions.slice().reverse() : []);
const download = computed(() => "/api/doc/download?topic=" + encodeURIComponent(topic) + "&name=" + encodeURIComponent(name));

async function setLabel(e) {
  const label = e.target.value;
  if (label === "cloud-allowed" && !await ask("Mark this document as cloud-allowed? Nothing is sent anywhere yet. It only allows sending later, after you approve each send.")) { e.target.value = d.value.label; return; }
  try { d.value = await api("/api/doc/label", { topic, name, label }); } catch (er) { notify(er.message); }
}
function propose() {
  if (!instruction.value.trim()) return;
  app.docMode = { kind: "review", topic, name, label: d.value.label, instruction: instruction.value.trim(), status: "new", result: null, error: "" };
}
async function restore() {
  if (!await ask("Restore the version from " + fmtVersion(version.value) + "? The current text is kept as an earlier version.")) return;
  try { await api("/api/doc/restore", { topic, name, version: version.value }); await load(); } catch (e) { notify(e.message); }
}
async function del() {
  if (!await ask('Delete "' + d.value.name + '"? It is moved to a trash folder on the laptop, not erased.')) return;
  try { await api("/api/doc/delete", { topic, name }); app.leaveDoc(); } catch (e) { notify(e.message); }
}
</script>

<template>
  <button class="ghost" style="margin-bottom:10px" @click="app.leaveDoc()">← {{ app.docBack === "tracker" ? "Tracker" : app.docBack === "today" ? "Today" : app.docBack === "search" ? "Search" : app.docBack === "files" ? "Files" : "Chat" }}</button>
  <div v-if="err" class="err">{{ err }}</div>
  <template v-else-if="d">
    <div class="flex gap-2 items-center mb-2">
      <b class="flex-1" style="font-size:1.125rem;word-break:break-word">{{ d.name }}</b>
      <button v-if="!editing" class="mini" title="Change the words yourself" @click="startEdit">✎ Edit text</button>
      <select :value="d.label" @change="setLabel"><option>local-only</option><option>cloud-allowed</option></select>
    </div>
    <div v-if="editing" class="topic" style="padding:10px 12px;margin-bottom:10px" @keydown="onEditKey">
      <div class="meta" style="margin-bottom:6px">Editing. {{ isMeeting ? "Fix the words under each time, and change who said it with the name box. Use the ▶ times to listen." : "" }} Your earlier version is kept (see “Earlier versions” below). Ctrl+Enter saves.</div>
      <template v-if="isMeeting">
        <div v-for="(p, i) in draft" :key="i" style="margin-bottom:8px">
          <div v-if="p.head" class="flex items-center gap-1.5" style="margin-bottom:2px">
            <button v-if="d.audio" class="ts" @click="jump(p.sec)">▶ {{ p.head.match(/\[([\d:]+)\]/)[1] }}</button><span v-else class="meta" style="display:inline">{{ p.head.match(/\[([\d:]+)\]/)[1] }}</span>
            <select class="mini spkpick" :value="p.who" title="Who said this" @change="pickSpeaker(p, $event.target.value); $event.target.value = p.who">
              <option value="">(nobody)</option>
              <option v-for="w in speakerChoices" :key="w" :value="w">{{ w }}</option>
              <option value="__new">New name…</option>
            </select>
          </div>
          <textarea v-model="p.text" :rows="Math.max(2, Math.ceil(p.text.length / 60))" style="width:100%"></textarea>
        </div>
      </template>
      <textarea v-else v-model="raw" rows="18" style="width:100%;font:0.8125rem/1.5 ui-monospace,monospace"></textarea>
      <div class="flex gap-2" style="margin-top:8px"><button class="pri" :disabled="saveBusy" @click="saveEdit">Save changes</button><button class="ghost" @click="editing = false">Cancel</button></div>
    </div>
    <div v-if="isMeeting" class="mb-2">
      <div class="flex gap-2 flex-wrap">
        <button class="ghost" :disabled="!!sumBusy" @click="summarize('minutes')">{{ sumBusy === "minutes" ? "⏳ Writing minutes…" : "📝 Minutes" }}</button>
        <button class="ghost" :disabled="!!sumBusy" @click="summarize('actions')">{{ sumBusy === "actions" ? "⏳ Finding action items…" : "✅ Action items" }}</button>
      </div>
      <div class="meta" style="margin-top:4px">Written on this laptop by the local model and saved as a new document. Check it before sharing.</div>
      <div v-if="sumErr" class="err" style="margin-top:6px">{{ sumErr }}</div>
      <div v-if="sumDone" class="topic" style="padding:10px 12px;margin-top:8px">
        <a href="#" style="color:var(--accent);font-weight:600" @click.prevent="app.openDocFromTask(topic, sumDone.doc, app.docBack)">📄 {{ sumDone.doc }}</a>
        <template v-if="sumDone.kind === 'actions'">
          <div v-if="!sumDone.items.length && !added" class="meta" style="margin-top:4px">No action items were found.</div>
          <div v-if="picks.length" style="margin-top:8px">
            <div class="meta">Add these to the tracker (change or untick anything first):</div>
            <div v-for="(p, i) in picks" :key="i" class="flex gap-2 items-center" style="margin-top:6px">
              <input v-model="p.on" type="checkbox" style="width:20px;height:20px;flex:none" />
              <input v-model="p.title" style="flex:1;min-width:0" />
              <input v-model="p.due" type="date" style="width:9.5em" title="Due date (only if it was said)" />
            </div>
            <div class="meta" style="margin-top:4px">Owners named in the meeting are kept in each task's notes.</div>
            <button class="pri" style="margin-top:8px" @click="addToTracker">Add {{ picks.filter(p => p.on).length }} to the tracker</button>
          </div>
          <div v-if="added" class="meta" style="margin-top:6px">✅ {{ added }}</div>
        </template>
      </div>
    </div>

    <div v-if="parts && !audioUrl" class="meta" style="margin:0 0 8px">No recording is kept with this transcript, so there is nothing to play.</div>
    <div v-if="audioUrl" class="audiobar">
      <audio ref="player" :src="audioUrl" controls preload="metadata" @timeupdate="now = $event.target.currentTime"></audio>
      <a :href="audioUrl" download class="meta" style="white-space:nowrap">⬇ audio</a>
    </div>
    <div v-if="speakerState === 'working'" class="meta" style="margin:0 0 8px">⏳ Working out who is speaking… the transcript will update by itself.</div>
    <div v-else-if="speakerState === 'error'" class="meta" style="margin:0 0 8px">Couldn't add speaker labels to this meeting.</div>
    <div v-else-if="speakerState === 'skipped'" class="meta" style="margin:0 0 8px">Speaker labels weren't added because the transcript was edited first.</div>
    <div v-else-if="speakerState === 'single'" class="meta" style="margin:0 0 8px">Only one voice was found, so there are no speaker labels.</div>
    <div v-if="speakerList.length" class="meta" style="margin:0 0 8px">
      <template v-if="!renaming">
        <span v-for="w in shownSpeakers" :key="w" class="spk" :style="{ '--h': hue(w) }">{{ w }}</span>
        <button v-if="speakerList.length > FEW" class="mini" style="margin-left:6px" @click="allSpeakers = !allSpeakers">{{ allSpeakers ? "Show fewer" : "Show all " + speakerList.length }}</button>
        <button class="mini" style="margin-left:6px" @click="startRename">✎ Rename speakers</button>
        <div style="margin-top:4px">Labels are a best guess from the voices; they can be wrong when people talk over each other or sound alike.</div>
      </template>
      <form v-else @submit.prevent="saveNames">
        <div class="flex gap-1.5 items-center flex-wrap" style="max-height:40vh;overflow-y:auto;margin-bottom:6px">
          <label v-for="w in speakerList" :key="w" class="flex items-center gap-1.5" style="font-size:0.75rem">{{ w }} →
            <input v-model="names[w]" style="width:9em" maxlength="40" /></label>
        </div>
        <div class="flex gap-1.5"><button class="pri" :disabled="renameBusy">Save</button><button type="button" class="ghost" @click="renaming = false">Cancel</button></div>
      </form>
    </div>
    <div v-if="parts && !editing" class="docbody tx">
      <template v-for="(p, i) in parts" :key="i">
        <p v-if="p.sec !== undefined" class="txp" :class="{ now: audioUrl && playing(i) }"><button v-if="audioUrl" class="ts" :title="'Play from ' + p.t" @click="jump(p.sec)">▶ {{ p.t }}</button><span v-else class="meta" style="display:inline">{{ p.t }}</span> <b v-if="p.who" class="spk" :style="{ '--h': hue(p.who) }">{{ p.who }}</b> {{ p.text }}</p>
        <p v-else-if="p.head" class="txp"><b>{{ p.text }}</b></p>
        <p v-else-if="p.note" class="txp meta">{{ p.text }}</p>
        <p v-else class="txp plain">{{ p.text }}</p>
      </template>
    </div>
    <div v-else-if="!editing" class="docbody">{{ d.body || "(empty)" }}</div>

    <label class="lbl">Change this document with the assistant</label>
    <textarea v-model="instruction" rows="3" style="width:100%" placeholder='Ask for a change, e.g. "Make the second paragraph shorter". You will see before and after first.'></textarea>
    <div class="ctl">
      <select :value="app.model" @change="app.pickModel($event.target.value)"><option v-for="m in app.models || []" :key="m.id" :value="m.id">{{ m.label }}</option></select>
      <button class="pri" @click="propose">Propose change</button>
    </div>

    <template v-if="versions.length">
      <label class="lbl">Earlier versions (kept automatically)</label>
      <div class="ctl">
        <select v-model="version" style="flex:1;min-width:0"><option v-for="v in versions" :key="v" :value="v">{{ fmtVersion(v) }}</option></select>
        <button class="ghost" @click="restore">Restore</button>
      </div>
    </template>

    <a :href="download" class="ghost dl" style="margin-top:16px">⬇ Download a copy (.md)</a>
    <button class="ghost" style="color:var(--hi);margin-top:12px;display:block" @click="del">🗑 Delete document</button>
  </template>
</template>
