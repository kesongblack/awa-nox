<script setup>
import { notify } from "../lib/dialogs";
import { computed, onMounted, ref } from "vue";
import { api, runJob } from "../api";
import { lineDiff } from "../lib/diff";
import { useApp } from "../stores/app";
import { useUi } from "../stores/ui";

// Google Drive, Docs, Sheets and Calendar. Reading happens on the laptop. Anything that changes Google is a proposal first:
// you see before and after, nothing is written until you tap Accept, and the previous version is kept. Proposals are written by the LOCAL model.
const ui = useUi(), app = useApp();
const dlg = ref(null);
const st = ref(null), err = ref(""), busy = ref("");
const acct = ref("");                                   // which connected Google account is being used
const cur = computed(() => (st.value && st.value.accounts.find(a => a.id === acct.value)) || {});
function resetFor() { list.value = []; sel.value = null; text.value = null; review.value = null; done.value = null; events.value = []; mail.value = []; msel.value = null; pv.value = null; err.value = ""; if (tab.value === "files") search(false); else if (tab.value === "calendar") loadCal(); else if (tab.value === "mail") mailSearch(false); }
const tab = ref("files");
const close = () => { ui.google = false; };

// ---- files ----
const q = ref(""), list = ref([]), next = ref("");
const sel = ref(null), text = ref(null), instruction = ref(""), topic = ref("");
async function search(more) {
  busy.value = "list"; err.value = "";
  try { const r = await api("/api/google/files", { account: acct.value, q: q.value, page: more ? next.value : "" }); list.value = more ? list.value.concat(r.files) : r.files; next.value = r.next; }
  catch (e) { err.value = e.message; }
  busy.value = "";
}
function pick(f) { sel.value = f; text.value = null; review.value = null; done.value = null; instruction.value = ""; err.value = ""; }
async function readIt() {
  busy.value = "read"; err.value = "";
  try { text.value = await api("/api/google/read", { account: acct.value, id: sel.value.id }); } catch (e) { err.value = e.message; }
  busy.value = "";
}
async function importIt() {
  if (!topic.value) { err.value = "Pick a topic for the copy first."; return; }
  busy.value = "import"; err.value = "";
  try {
    const r = await api("/api/google/import", { account: acct.value, id: sel.value.id, topic: topic.value });
    done.value = { note: "Saved a local-only copy as “" + r.name + "” in topic " + topic.value + (r.truncated ? " (long file: the first 60,000 characters)" : "") + "." };
  } catch (e) { err.value = e.message; }
  busy.value = "";
}

// ---- proposals ----
const review = ref(null), done = ref(null), allowFormulas = ref(false);
async function propose(kind) {
  if (!instruction.value.trim()) return;
  busy.value = "propose"; err.value = ""; done.value = null;
  try {
    review.value = kind === "event"
      ? await runJob("/api/google/propose_event", { account: acct.value, instruction: instruction.value, model: app.model })
      : await runJob("/api/google/propose", { account: acct.value, id: sel.value.id, instruction: instruction.value, model: app.model });
    allowFormulas.value = false;
  } catch (e) { err.value = e.message; }
  busy.value = "";
}
const diff = computed(() => {
  const r = review.value; if (!r) return [];
  const ops = lineDiff(r.before || "", r.after || "");
  return ops || (r.after || "").split("\n").map(s => ({ t: "plain", s }));
});
const prefix = t => t === "add" ? "+ " : t === "del" ? "− " : t === "same" ? "  " : "";
async function accept() {
  busy.value = "apply"; err.value = "";
  try {
    const r = await api("/api/google/apply", { account: acct.value, pid: review.value.pid, allow_formulas: allowFormulas.value });
    done.value = { note: r.note, link: r.link, backup: r.backup }; review.value = null; instruction.value = "";
    if (tab.value === "calendar") loadCal();
  } catch (e) { err.value = e.message; }
  busy.value = "";
}
async function reject() { try { await api("/api/google/discard", { pid: review.value.pid }); } catch (e) { /* nothing was written either way */ } review.value = null; }

// ---- calendar ----
const events = ref([]), tz = ref("");
async function loadCal() {
  busy.value = "cal"; err.value = "";
  try { const r = await api("/api/google/calendar", { account: acct.value, days: 14 }); events.value = r.events; tz.value = r.timezone; } catch (e) { err.value = e.message; }
  busy.value = "";
}
const fmt = s => s ? (s.length > 10 ? s.replace("T", " ").slice(0, 16) : s) : "";

// ---- mail (read only) ----
const mq = ref(""), mail = ref([]), mnext = ref(""), msel = ref(null), mtext = ref(null);
async function mailSearch(more) {
  busy.value = "mail"; err.value = "";
  try { const r = await api("/api/google/mail", { account: acct.value, q: mq.value, page: more ? mnext.value : "" }); mail.value = more ? mail.value.concat(r.mail) : r.mail; mnext.value = r.next; }
  catch (e) { err.value = e.message; }
  busy.value = "";
}
async function mailRead(m) {
  msel.value = m; mtext.value = null; done.value = null; busy.value = "mread"; err.value = "";
  try { mtext.value = await api("/api/google/mail_read", { account: acct.value, id: m.id }); } catch (e) { err.value = e.message; }
  busy.value = "";
}
async function mailImport() {
  if (!topic.value) { err.value = "Pick a topic for the copy first."; return; }
  busy.value = "import"; err.value = "";
  try { const r = await api("/api/google/import", { account: acct.value, id: msel.value.id, mail: true, topic: topic.value }); done.value = { note: "Saved a local-only copy as “" + r.name + "” in topic " + topic.value + "." }; }
  catch (e) { err.value = e.message; }
  busy.value = "";
}

// ---- upload ----
const upTopic = ref(""), upName = ref(""), docs = ref([]), pv = ref(null);
async function loadDocs() {
  docs.value = []; upName.value = ""; pv.value = null;
  if (!upTopic.value) return;
  try { docs.value = (await api("/api/docs?topic=" + encodeURIComponent(upTopic.value))).docs; } catch (e) { err.value = e.message; }
}
async function preview() {
  busy.value = "pv"; err.value = ""; done.value = null;
  try { pv.value = await api("/api/google/upload_preview", { account: acct.value, topic: upTopic.value, name: upName.value }); } catch (e) { err.value = e.message; }
  busy.value = "";
}
async function upload() {
  busy.value = "up"; err.value = "";
  try {
    const r = await api("/api/google/upload", { account: acct.value, topic: upTopic.value, name: upName.value, hash: pv.value.hash });
    done.value = { note: "Uploaded as a new Google Doc: " + r.name + ". Nothing in Google was overwritten.", link: r.link }; pv.value = null;
  } catch (e) { err.value = e.message; }
  busy.value = "";
}

function setTab(t) { tab.value = t; err.value = ""; done.value = null; review.value = null; instruction.value = ""; if (t === "calendar" && !events.value.length) loadCal(); if (t === "mail" && !mail.value.length) mailSearch(false); }
const canEdit = computed(() => !!cur.value.edits_on);
const isEditable = computed(() => sel.value && (sel.value.kind === "doc" || sel.value.kind === "sheet"));
onMounted(async () => {
  dlg.value.showModal();
  try { st.value = await api("/api/google/status"); } catch (e) { err.value = e.message; }
  topic.value = app.chatTopic || (app.topics[0] && app.topics[0].name) || "";
  upTopic.value = topic.value; loadDocs();
  const first = st.value && st.value.accounts.find(a => a.connected);
  if (first) { acct.value = first.id; search(false); }
});
</script>

<template>
  <dialog ref="dlg" class="hist" @close="close" @cancel="close">
    <b>Google: Drive, Docs, Sheets, Calendar</b>
    <div class="meta" style="margin:6px 0">Reading happens on the laptop and is answered by the local model. Changes are proposals: you see before and after, nothing is written until you tap Accept, and the old version is kept. Everything written to Google is in the cloud log.</div>
    <div v-if="!st" class="empty">Loading…</div>
    <template v-else-if="!st.accounts.some(a => a.connected)">
      <div class="empty">Google isn't connected yet.</div>
      <div style="margin-top:8px"><button class="pri w-full" @click="close(); app.openSettings('cloud')">Open Settings to connect</button></div>
    </template>
    <template v-else>
      <select v-if="st.accounts.length > 1" v-model="acct" style="width:100%;margin-top:8px" @change="resetFor"><option v-for="a in st.accounts.filter(x => x.connected)" :key="a.id" :value="a.id">{{ a.label }} ({{ a.email }})</option></select>
      <div class="flex gap-2" style="margin:8px 0">
        <button class="mini" :class="{ pri: tab === 'files' }" @click="setTab('files')">Files</button>
        <button class="mini" :class="{ pri: tab === 'calendar' }" @click="setTab('calendar')">Calendar</button>
        <button v-if="cur.can_mail" class="mini" :class="{ pri: tab === 'mail' }" @click="setTab('mail')">Mail</button>
        <button class="mini" :class="{ pri: tab === 'upload' }" @click="setTab('upload')">Upload</button>
      </div>
      <div v-if="!canEdit" class="meta" style="margin-bottom:6px">Read only for this account. To let Nox propose changes, turn on “Allow edits” for it in Settings > Google.</div>

      <template v-if="tab === 'files'">
        <template v-if="!sel">
          <div class="flex gap-2" style="margin-bottom:6px"><input v-model="q" placeholder="Search your Drive…" style="flex:1;min-width:0" @keydown.enter="search(false)" /><button class="pri" :disabled="!!busy" @click="search(false)">Search</button></div>
          <div v-if="busy === 'list'" class="empty">Loading…</div>
          <div v-for="f in list" :key="f.id" class="hrow"><div class="hmain" @click="pick(f)">
            <b>{{ { doc: "📝", sheet: "📊", slides: "📽", folder: "📁", pdf: "📕" }[f.kind] || "📄" }} {{ f.name }}</b>
            <div class="meta">{{ f.kind }} · changed {{ f.modified }}{{ f.owner ? " · " + f.owner : "" }}</div></div></div>
          <button v-if="next" class="mini" style="margin-top:6px" @click="search(true)">More</button>
        </template>
        <template v-else>
          <div class="flex gap-2" style="align-items:center"><button class="mini" @click="sel = null; text = null; review = null; done = null">← Back</button><b style="word-break:break-word">{{ sel.name }}</b></div>
          <div class="flex gap-2" style="margin:8px 0;flex-wrap:wrap">
            <button class="mini" :disabled="!!busy" @click="readIt">{{ busy === "read" ? "Reading…" : "Read it here" }}</button>
            <a v-if="sel.link" class="mini" :href="sel.link" target="_blank" rel="noopener" style="text-decoration:none">Open in Google ↗</a>
          </div>
          <pre v-if="text" style="white-space:pre-wrap;word-break:break-word;max-height:30vh;overflow:auto;font:0.8125rem/1.4 ui-monospace,monospace;background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:8px">{{ text.text || "(empty)" }}</pre>
          <div class="flex gap-2" style="margin:8px 0;align-items:center">
            <select v-model="topic" style="flex:1;min-width:0"><option v-for="t in app.topics" :key="t.name" :value="t.name">{{ t.name }}</option></select>
            <button class="mini" :disabled="!!busy" title="Saves a local-only copy in this topic so you can ask Nox about it. Nothing is changed in Google." @click="importIt">Save a copy in this topic</button>
          </div>
          <template v-if="isEditable && canEdit && !review">
            <textarea v-model="instruction" rows="3" placeholder="What should change? e.g. Change the deadline in the second paragraph to 12 December" style="width:100%"></textarea>
            <button class="pri w-full" style="margin-top:6px" :disabled="!!busy || !instruction.trim()" @click="propose('file')">{{ busy === "propose" ? "Writing the proposal…" : "Suggest a change" }}</button>
          </template>
        </template>
      </template>

      <template v-if="tab === 'calendar'">
        <div v-if="busy === 'cal'" class="empty">Loading…</div>
        <div v-if="!busy && !events.length && !err" class="empty">Nothing in the next 14 days.</div>
        <div v-for="e in events" :key="e.id" class="hrow"><div class="hmain"><b>{{ e.title }}</b>
          <div class="meta">{{ fmt(e.start) }} → {{ fmt(e.end) }}{{ e.location ? " · " + e.location : "" }}{{ e.guests ? " · " + e.guests + " guest(s)" : "" }}</div></div></div>
        <div v-if="tz" class="meta" style="margin-top:4px">Calendar time zone: {{ tz }}</div>
        <template v-if="canEdit && !review">
          <textarea v-model="instruction" rows="3" placeholder="e.g. Add dentist on 5 December at 2pm for an hour, or move the team sync to 4pm" style="width:100%;margin-top:8px"></textarea>
          <button class="pri w-full" style="margin-top:6px" :disabled="!!busy || !instruction.trim()" @click="propose('event')">{{ busy === "propose" ? "Writing the proposal…" : "Suggest a calendar change" }}</button>
        </template>
      </template>

      <template v-if="tab === 'mail'">
        <div class="meta" style="margin-bottom:6px">Read only: Nox can't send, draft, delete or label mail. Reading is done by the local model. A saved copy is a local-only document.</div>
        <template v-if="!msel">
          <div class="flex gap-2" style="margin-bottom:6px"><input v-model="mq" placeholder="Search mail (e.g. from:alex newer_than:7d)" style="flex:1;min-width:0" @keydown.enter="mailSearch(false)" /><button class="pri" :disabled="!!busy" @click="mailSearch(false)">Search</button></div>
          <div v-if="busy === 'mail'" class="empty">Loading…</div>
          <div v-for="m in mail" :key="m.id" class="hrow"><div class="hmain" @click="mailRead(m)"><b>✉ {{ m.subject }}</b><div class="meta">{{ m.from }} · {{ m.date }}</div><div class="meta">{{ m.snippet }}</div></div></div>
          <button v-if="mnext" class="mini" style="margin-top:6px" @click="mailSearch(true)">More</button>
        </template>
        <template v-else>
          <button class="mini" @click="msel = null; mtext = null; done = null">← Back</button>
          <div v-if="busy === 'mread'" class="empty">Reading…</div>
          <pre v-if="mtext" style="white-space:pre-wrap;word-break:break-word;max-height:40vh;overflow:auto;font:0.8125rem/1.4 ui-monospace,monospace;background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:8px;margin-top:6px">{{ mtext.text }}</pre>
          <div class="flex gap-2" style="margin:8px 0;align-items:center">
            <select v-model="topic" style="flex:1;min-width:0"><option v-for="t in app.topics" :key="t.name" :value="t.name">{{ t.name }}</option></select>
            <button class="mini" :disabled="!!busy || !mtext" @click="mailImport">Save a copy in this topic</button>
          </div>
        </template>
      </template>

      <template v-if="tab === 'upload'">
        <div class="meta" style="margin-bottom:6px">Makes a NEW Google Doc from one of your Nox documents. It never overwrites anything in Google. Only documents (and topics) marked cloud-allowed can be uploaded, and you see the exact text first.</div>
        <div class="flex gap-2" style="margin-bottom:6px">
          <select v-model="upTopic" style="flex:1;min-width:0" @change="loadDocs"><option v-for="t in app.topics" :key="t.name" :value="t.name">{{ t.name }}</option></select>
          <select v-model="upName" style="flex:1;min-width:0" @change="pv = null"><option value="">Document…</option><option v-for="d in docs" :key="d.name" :value="d.name">{{ d.name }} ({{ d.label }})</option></select>
        </div>
        <button class="mini" :disabled="!upName || !!busy || !canEdit" @click="preview">Preview what would be uploaded</button>
        <template v-if="pv">
          <div v-if="pv.blocked" class="err" style="margin-top:6px"><div v-for="r in pv.reasons" :key="r">{{ r }}</div></div>
          <div v-if="pv.warnings.length" class="err" style="margin-top:6px">This text seems to contain {{ pv.warnings.join(", ") }}. Check it before uploading.</div>
          <pre style="white-space:pre-wrap;word-break:break-word;max-height:30vh;overflow:auto;font:0.8125rem/1.4 ui-monospace,monospace;background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:8px;margin-top:6px">{{ pv.text || "(empty)" }}</pre>
          <button class="pri w-full" style="margin-top:6px" :disabled="pv.blocked || !!busy" @click="upload">{{ busy === "up" ? "Uploading…" : "Upload as a new Google Doc (" + pv.chars + " characters)" }}</button>
        </template>
      </template>

      <div v-if="review" class="topic" style="padding:10px 12px;margin-top:10px">
        <div style="font-weight:600">{{ review.name }}<span class="meta">  proposed change</span></div>
        <div class="diff" style="margin-top:8px">
          <div v-if="diff.every(l => l.t === 'same')" class="meta" style="padding:4px 12px">The assistant proposed no changes.</div>
          <div v-for="(l, i) in diff" :key="i" class="dl" :class="l.t">{{ prefix(l.t) + l.s }}</div>
        </div>
        <div v-if="review.note" class="meta" style="margin-top:6px">{{ review.note }}</div>
        <label v-if="review.formula_cells && review.formula_cells.length" class="chk" style="margin-top:6px"><input v-model="allowFormulas" type="checkbox" /> Also overwrite the formulas listed above</label>
        <div class="flex gap-2 mt-2.5">
          <button class="ghost" :disabled="!!busy" @click="reject">Reject</button><span class="flex-1"></span>
          <button class="pri" :disabled="!!busy" @click="accept">{{ busy === "apply" ? "Saving…" : "Accept and save to Google" }}</button>
        </div>
      </div>
      <div v-if="done" class="meta" style="margin-top:8px">✅ {{ done.note }}<template v-if="done.link"> <a :href="done.link" target="_blank" rel="noopener" style="color:var(--accent)">Open ↗</a></template>
        <div v-if="done.backup" style="word-break:break-all">Previous version kept at {{ done.backup }}</div></div>
    </template>
    <div v-if="err" class="err" style="margin-top:8px">{{ err }}</div>
    <div style="margin-top:12px;text-align:right"><button class="ghost" @click="dlg.close()">Close</button></div>
  </dialog>
</template>
