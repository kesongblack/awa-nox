<script setup>
import { notify, ask, askText } from "../lib/dialogs";
import { computed, nextTick, onMounted, ref, watch } from "vue";
import { api } from "../api";
import { useApp } from "../stores/app";
import { useUi } from "../stores/ui";
import { speak } from "../lib/tts";
import { addPasskey, passkeySupported } from "../lib/passkey";
import { getTheme, setTheme } from "../lib/theme";
import { SIZES, getTextSize, setTextSize } from "../lib/textsize";
import { getBarge, setBarge, getTimings, setTimings } from "../lib/talkprefs";
import TeachNox from "../components/TeachNox.vue";
import { cameo, setCameo } from "../lib/vesper";
import { useWorkspaces } from "../stores/workspace";
const wsx = useWorkspaces();
import WorkspaceSettings from "../components/WorkspaceSettings.vue";
import { remember } from "../lib/viewcache";

const textSize = ref(getTextSize());
function pickTextSize(n) { textSize.value = n; setTextSize(n); }
const theme = ref(getTheme());
function pickTheme(t) { theme.value = t; setTheme(t); }
const barge = ref(getBarge()), timings = ref(getTimings());

const app = useApp();
function showCameo() { cameo.preview = true; app.setLayout("nox"); app.goTab("home"); }
const ui = useUi();
const s = remember("settings", ref(app.settings || null)), err = ref("");
const path = ref("");

async function reload() { try { s.value = await app.loadSettings(); } catch (e) { err.value = e.message; } }
onMounted(reload);

async function add(p) {
  if (!p || !p.trim()) return;
  try { await api("/api/settings/folder/add", { path: p.trim() }); path.value = ""; await reload(); } catch (e) { notify(e.message); }
}
async function remove(f) {
  if (!await ask('Stop using "' + f.label + '"? Your files stay where they are.')) return;
  try { await api("/api/settings/folder/remove", { path: f.path }); await reload(); } catch (e) { notify(e.message); }
}
const claude = remember("claude", ref(app.claudeStatus || null)), logText = ref(null);

// ---- Google Workspace ----
const gs = remember("google", ref(null)), gId = ref(""), gSecret = ref(""), gBusy = ref(""), gLabel = ref("");
const gRedirect = location.origin + "/api/google/callback";
async function gLoad() { try { gs.value = await api("/api/google/status"); } catch (e) { /* shown next time */ } }
onMounted(gLoad);
async function gCall(path, body, busyName) {
  gBusy.value = busyName || path;
  try { const r = await api(path, body || {}); return r; } catch (e) { notify(e.message); return null; } finally { gBusy.value = ""; }
}
async function gSave() { const r = await gCall("/api/google/client", { client_id: gId.value, client_secret: gSecret.value }); if (r) { gs.value = r; gSecret.value = ""; } }
async function gConnect(edits, account, label) {
  const r = await gCall("/api/google/connect", { edits, account: account || "", label: label || "" }); if (r) location.assign(r.url);     // Google's own page asks for your OK, then sends you back here
}
async function gDisconnect(a) {
  if (!await ask("Disconnect " + a.label + "? The saved sign-in is deleted from this laptop and revoked at Google. Your files in Google are not touched.")) return;
  const r = await gCall("/api/google/disconnect", { account: a.id }); if (r) gs.value = r;
}
async function gForget() {
  if (!await ask("Remove the saved Google client ID and secret too? You would need to enter them again to reconnect.")) return;
  const r = await gCall("/api/google/forget"); if (r) gs.value = r;
}
async function gEdits(on, account) { const r = await gCall("/api/google/edits", { on, account }); if (r) gs.value = r; }
async function gRename(a) {
  const n = await askText("Name for this Google account", a.label); if (n === null || n === undefined) return;
  const r = await gCall("/api/google/label", { account: a.id, label: n }); if (r) gs.value = r;
}
onMounted(async () => { claude.value = await app.checkClaude(); });
async function toggleLog() {
  if (logText.value !== null) { logText.value = null; return; }
  try { logText.value = (await api("/api/cloud/log")).text; } catch (e) { notify(e.message); }
}
const pinCur = ref(""), pinNew = ref(""), pinNew2 = ref(""), pinMsg = ref(""), pinBad = ref(false), pinBusy = ref(false);
async function pinDo(fn, done) {
  pinBusy.value = true; pinMsg.value = ""; pinBad.value = false;
  try { await fn(); pinMsg.value = done; pinCur.value = pinNew.value = pinNew2.value = ""; await app.checkAuth(); }
  catch (e) { pinMsg.value = e.message; pinBad.value = true; }
  pinBusy.value = false;
}
const passkeys = remember("passkeys", ref([])), pkName = ref(""), pkBusy = ref(false), pkOk = passkeySupported();
async function loadPasskeys() { try { passkeys.value = (await api("/api/auth/passkeys")).passkeys; } catch (e) { /* shown next time */ } }
onMounted(loadPasskeys);
async function addPk() {
  pkBusy.value = true; pinMsg.value = ""; pinBad.value = false;
  try { await addPasskey(pkName.value.trim() || "This device"); pkName.value = ""; await loadPasskeys(); await app.checkAuth(); pinMsg.value = "Passkey added. Next time the lock screen offers “Sign in with passkey”."; }
  catch (e) { pinMsg.value = e.message; pinBad.value = true; }
  pkBusy.value = false;
}
async function removePasskey(k) {
  if (!await ask("Remove the passkey “" + k.name + "”? That device will need the PIN again.")) return;
  try { await api("/api/auth/passkey/remove", { id: k.id }); await loadPasskeys(); await app.checkAuth(); } catch (e) { pinMsg.value = e.message; pinBad.value = true; }
}
const idleLabel = m => m === 0 ? "Never (only after 30 days)" : m === 1 ? "1 minute" : m < 60 ? m + " minutes" : m === 60 ? "1 hour" : m < 1440 ? (m / 60) + " hours" : "1 day";
async function setIdle(m) { try { await api("/api/auth/idle", { minutes: m }); await app.checkAuth(); pinMsg.value = "Auto-lock: " + idleLabel(m).toLowerCase() + "."; pinBad.value = false; } catch (e) { pinMsg.value = e.message; pinBad.value = true; } }
const pinSetNew = () => pinNew.value !== pinNew2.value ? (pinMsg.value = "The two entries are different.", pinBad.value = true)
  : pinDo(() => api("/api/auth/set", { pin: pinNew.value }), "The PIN is set. This device stays signed in; others will ask for it.");
const pinChange = () => pinDo(() => api("/api/auth/set", { pin: pinNew.value, current: pinCur.value }), "The PIN is changed. Other devices were signed out.");
const pinRemove = async () => await ask("Remove the PIN? Anyone on your network could then open the app.") && pinDo(() => api("/api/auth/remove", { current: pinCur.value }), "The PIN is removed.");
const pinSignOutAll = () => pinDo(() => api("/api/auth/logout_all", {}), "All other devices are signed out.");
async function pinLockNow() { await api("/api/auth/logout", {}).catch(() => {}); location.reload(); }
const bk = remember("backup", ref(null));
const noxLog = ref(null), noxLogBusy = ref(false);
async function showNoxLog() { noxLogBusy.value = true; try { noxLog.value = (await api("/api/nox/actions/log")).text || "(nothing yet)"; } catch (e) { noxLog.value = e.message; } noxLogBusy.value = false; }
async function loadBackup() { try { bk.value = await api("/api/backup/status"); } catch (e) { /* shown next time */ } }
async function backupNow() {
  try { bk.value = await api("/api/backup/run", {}); } catch (e) { notify(e.message); return; }
  while (bk.value && bk.value.running) { await new Promise(r => setTimeout(r, 2000)); await loadBackup(); }
}
onMounted(loadBackup);
const uploadPath = ref("");
async function moveUploads(p) {
  const target = (p || "").trim() || "the default folder";
  if (!await ask("Use " + target + " for uploads? Files already uploaded are moved there too, and nothing is overwritten.")) return;
  try {
    const r = await api("/api/settings/upload_dir", { path: (p || "").trim(), move: true });
    uploadPath.value = ""; await reload();
    notify("Uploads now go to " + r.upload_dir + (r.moved ? ". Moved " + r.moved + " existing item(s)." : "."));
  } catch (e) { notify(e.message); }
}
onMounted(() => app.loadVoice());
async function setVoice(key, value) {
  try { await api("/api/settings/set", { [key]: value }); await app.loadVoice(); } catch (e) { notify(e.message); }
}
async function testVoice() {
  try { await speak("This is how replies will sound on this laptop.", { voice: app.voice.voice, speed: app.voice.speed }); } catch (e) { notify(e.message); }
}
// Nox's attitude: the built-in one always stays (read-only); Kris adds to it, everywhere or per place (3 Dec: "rather than removing the default, allow to append").
const ADD_PLACES = [
  { id: "", key: "persona_add", label: "Everywhere", hint: "Added in the Nox chat, Talk and topic chats." },
  { id: "nox", key: "persona_add_nox", label: "Nox chat", hint: "Added only in the typed Nox chat." },
  { id: "talk", key: "persona_add_talk", label: "Talk", hint: "Added only in hands-free Talk." },
  { id: "topics", key: "persona_add_topics", label: "Topic chats", hint: "Added only in chats inside a topic." },
];
const addPlace = ref("");
const addCur = computed(() => ADD_PLACES.find(p => p.id === addPlace.value));
const addText = ref(""), addErr = ref(""), addSaved = ref("");
watch([addPlace, s], () => { addText.value = (s.value && s.value[addCur.value.key]) || ""; addErr.value = ""; }, { immediate: true });
const addDirty = computed(() => s.value && addText.value.trim() !== ((s.value[addCur.value.key]) || "").trim());
const hasAdds = computed(() => s.value && ADD_PLACES.some(p => (s.value[p.key] || "").trim()));
async function saveAdd() {
  addErr.value = ""; addSaved.value = "";
  try { await api("/api/settings/set", { [addCur.value.key]: addText.value }); await reload(); addSaved.value = "Saved. Nox uses it from her next reply."; setTimeout(() => { addSaved.value = ""; }, 3000); }
  catch (e) { addErr.value = e.message; }
}
async function resetAttitude() {
  if (!await ask("Go back to Nox's built-in attitude? All your additions (everywhere, Nox chat, Talk, topic chats) are cleared. Her name, how she addresses you and your notes stay.")) return;
  try { await api("/api/settings/set", { persona_reset: true }); await reload(); } catch (e) { notify(e.message); }
}
const rulesCount = remember("rules", ref([]));
onMounted(() => api("/api/nox/rules").then(r => { rulesCount.value = r.rules; }).catch(() => {}));
async function savePersona(key, value) {
  try { await api("/api/settings/set", { [key]: value }); await reload(); } catch (e) { notify(e.message); }
}
const cloudAutoEnds = computed(() => new Date(Date.now() + ((s.value && s.value.cloud_auto_left) || 0) * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }));
async function set(key, value, el) {
  try { await api("/api/settings/set", { [key]: value }); await reload(); } catch (e) { notify(e.message); if (el) el.checked = !el.checked; }
}

// ---- Settings home: a short list of categories, each opening its own page (Kris, 3 Dec: "Settings is getting too long") ----
// To move a section to another category, change its `page` in SECTIONS below and move its block in the template to that page's <template>.
const PAGES = [
  { id: "workspaces", icon: "🗂", title: "Workspaces", blurb: "Current job, side projects, personal: names, default label, archive" },
  { id: "appearance", icon: "🎨", title: "Appearance", blurb: "Layout, light or dark" },
  { id: "nox", icon: "🦉", title: "Nox", blurb: "Personality and attitude, how she handles tasks, actions log" },
  { id: "rules", icon: "📋", title: "Teach Nox", blurb: "Rules (everywhere, workspace, topic), routing, test box" },
  { id: "voice", icon: "🎙", title: "Voice and meetings", blurb: "Talk, speech recognition, read-aloud voice, recordings" },
  { id: "security", icon: "🔒", title: "Security", blurb: "PIN, passkeys, auto-lock" },
  { id: "files", icon: "📁", title: "Files and documents", blurb: "Folders, uploads, saving changes, Word" },
  { id: "cloud", icon: "☁", title: "Cloud and accounts", blurb: "Cloud log, Claude model, Google" },
  { id: "backup", icon: "💾", title: "Backup and about", blurb: "Nightly backup, where data is kept" },
];
// Every section, for the search box. `id` is the heading's id on its page; `words` are extra search terms.
const SECTIONS = [
  { page: "workspaces", id: "set-workspaces", title: "Workspaces", words: "workspace current job side projects personal switch default label archive folder" },
  { page: "appearance", id: "set-layout", title: "Layout (Classic or Nox first)", words: "layout classic nox first home menu tabs navigation switch compare" },
  { page: "appearance", id: "set-textsize", title: "Text size", words: "font text size smaller bigger zoom read" },
  { page: "appearance", id: "set-theme", title: "Theme (light or dark)", words: "dark light auto colour color mode" },
  { page: "nox", id: "set-persona", title: "Personality and attitude", words: "name address attitude add append default reset snark style tone talk notes about you persona" },
  { page: "nox", id: "set-noxchat", title: "Tasks in chat", words: "notices tasks auto add tracker change request reply wording describe short card accept" },
  { page: "rules", id: "nox-rules", title: "Nox's rules", words: "rules list add where everywhere talk topic on off switch search order correction" },
  { page: "rules", id: "nox-review", title: "Nox's weekly review", words: "weekly review suggestions corrections schedule" },
  { page: "rules", id: "nox-suggest", title: "Suggest rules from my chats", words: "suggest rules chats corrections" },
  { page: "rules", id: "nox-routing", title: "Routing", words: "routing words phrases add block send message task action test sentence route" },
  { page: "rules", id: "nox-told", title: "What Nox is told", words: "instructions prompt built-in fixed checks safety" },
  { page: "nox", id: "set-cameo", title: "Little sister's visits", words: "cameo owl sister peek visit sound effects sfx" },
  { page: "nox", id: "set-noxlog", title: "Nox actions log", words: "log accept decline history changes" },
  { page: "voice", id: "set-talk", title: "Talk (hands-free)", words: "interrupt barge timings push to talk headphones" },
  { page: "voice", id: "set-speech", title: "Speech recognition", words: "language tagalog english whisper model large turbo graphics card gpu processor cpu transcribe" },
  { page: "voice", id: "set-readaloud", title: "Read-aloud voice", words: "voice speed tts speak test" },
  { page: "voice", id: "set-meetings", title: "Meetings", words: "recordings keep live transcript speaker labels who is speaking" },
  { page: "security", id: "set-pin", title: "App lock (PIN)", words: "pin password lock auto-lock idle minutes sign out devices forgot reset" },
  { page: "security", id: "set-passkeys", title: "Passkeys", words: "passkey fingerprint face screen lock biometric" },
  { page: "files", id: "set-folders", title: "Folders the assistant may use", words: "folder path allowed access" },
  { page: "files", id: "set-uploads", title: "Uploads", words: "upload inbox move folder phone" },
  { page: "files", id: "set-saving", title: "Saving changes to your files", words: "overwrite copy versions replace ask" },
  { page: "files", id: "set-word", title: "Word documents", words: "word docx tracked changes show my changes excel powerpoint marked" },
  { page: "cloud", id: "set-cloudlog", title: "Cloud: what has left this laptop", words: "cloud log sent privacy" },
  { page: "cloud", id: "set-claude", title: "Claude model and effort", words: "claude model effort sonnet opus haiku fable cloud code" },
  { page: "cloud", id: "set-google", title: "Google (Drive, Docs, Sheets, Calendar, Gmail)", words: "google drive docs sheets calendar gmail account connect oauth client" },
  { page: "backup", id: "set-backup", title: "Backup", words: "backup restore nightly usb" },
  { page: "backup", id: "set-about", title: "About", words: "data folder where stored about" },
];
const page = computed(() => PAGES.find(x => x.id === app.settingsPage) || null);
const q = ref("");
const hits = computed(() => {
  const words = q.value.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return [];
  return SECTIONS.filter(x => { const hay = (x.title + " " + x.words + " " + PAGES.find(p => p.id === x.page).title).toLowerCase(); return words.every(w => hay.includes(w)); });
});
const pageTitle = id => PAGES.find(p => p.id === id).title;
function openPage(id, anchor) {
  app.settingsPage = id; q.value = "";
  nextTick(() => { const el = anchor && document.getElementById(anchor); if (el) el.scrollIntoView({ block: "start" }); else window.scrollTo(0, 0); });
}
watch(() => app.settingsPage, () => window.scrollTo(0, 0));
// Live one-line status under some categories on the home list
const status = computed(() => ({
  appearance: { auto: "Auto (follows this device)", light: "Light", dark: "Dark" }[theme.value],
  security: app.pinSet ? "PIN on · locks after " + idleLabel(app.idleMinutes).toLowerCase() + (passkeys.value.length ? " · " + passkeys.value.length + " passkey" + (passkeys.value.length === 1 ? "" : "s") : "") : "⚠ No PIN set",
  backup: bk.value ? (bk.value.never ? "No backup yet" : bk.value.ok ? "Last backup " + (bk.value.time || "").replace("T", " ").slice(0, 16) : "⚠ Last backup failed") : "",
}));
</script>

<template>
  <!-- ===== Settings home: search + one row per category ===== -->
  <template v-if="!page">
    <button class="ghost" style="margin-bottom:10px" @click="app.leaveSettings()">← Back</button>
    <input v-model="q" type="search" class="setsearch" placeholder="Search settings, e.g. PIN, Tagalog, dark" aria-label="Search settings" />
    <template v-if="q.trim()">
      <div v-if="!hits.length" class="meta" style="padding:10px 2px">Nothing matches “{{ q.trim() }}”.</div>
      <div v-else class="topic" style="padding:0">
        <button v-for="h in hits" :key="h.id" class="setrow" @click="openPage(h.page, h.id)">
          <span class="setmain"><b>{{ h.title }}</b><span class="meta">in {{ pageTitle(h.page) }}</span></span><span class="setgo" aria-hidden="true">›</span>
        </button>
      </div>
    </template>
    <div v-else class="topic" style="padding:0">
      <button v-for="p in PAGES" :key="p.id" class="setrow" @click="openPage(p.id)">
        <span class="seticon" aria-hidden="true">{{ p.icon }}</span>
        <span class="setmain"><b>{{ p.title }}</b><span class="meta">{{ status[p.id] || p.blurb }}</span></span>
        <span class="setgo" aria-hidden="true">›</span>
      </button>
    </div>
  </template>

  <!-- ===== A category page ===== -->
  <template v-else>
    <div class="sethead">
      <button class="ghost" @click="app.settingsPage = ''">← Settings</button>
      <h2>{{ page.icon }} {{ page.title }}</h2>
    </div>
    <div v-if="err" class="err">{{ err }}</div>

    <WorkspaceSettings v-if="page.id === 'workspaces'" />

    <!-- Appearance -->
    <template v-else-if="page.id === 'appearance'">
      <h3 id="set-layout" class="sh">Layout (temporary)</h3>
      <div class="topic" style="padding:12px 14px">
        <div class="meta" style="margin:0 0 8px">Two layouts are being compared on this device. <b>Classic</b> has the Today, Tracker, Chat and Files tabs. <b>Nox first</b> opens on Nox's chat, with Tracker, History, Files, Search and Settings in the menu at the top right. Switch back any time; nothing is lost. The one you don't pick will be removed later.</div>
        <div class="seg" role="radiogroup" aria-label="Layout">
          <button v-for="o in [['classic', 'Classic'], ['nox', 'Nox first']]" :key="o[0]" :class="{ on: app.layout === o[0] }" role="radio" :aria-checked="app.layout === o[0]" @click="app.setLayout(o[0])">{{ o[1] }}</button>
        </div>
      </div>

      <h3 id="set-textsize" class="sh">Text size</h3>
      <div class="topic" style="padding:12px 14px">
        <div class="flex gap-2" style="align-items:center">
          <span style="font-size:0.75rem">A</span>
          <input type="range" :min="SIZES.min" :max="SIZES.max" step="1" :value="textSize" aria-label="Text size" style="flex:1;min-width:0;padding:0" @input="pickTextSize(Number($event.target.value))" />
          <span style="font-size:1.25rem">A</span>
          <button class="mini" :disabled="textSize === SIZES.normal" @click="pickTextSize(SIZES.normal)">Reset</button>
        </div>
        <div class="msg assistant" style="margin:10px 0 0">This is how text will look across the app.</div>
        <div class="meta" style="margin-top:6px">Saved on this device only.</div>
      </div>

      <h3 id="set-theme" class="sh">Theme</h3>
      <div class="topic" style="padding:12px 14px">
        <div class="meta" style="margin:0 0 8px">Auto follows the device's light or dark setting. The choice is shared by all your devices.</div>
        <div class="seg" role="radiogroup" aria-label="Theme">
          <button v-for="o in [['auto', 'Auto'], ['light', 'Light'], ['dark', 'Dark']]" :key="o[0]" :class="{ on: theme === o[0] }" role="radio" :aria-checked="theme === o[0]" @click="pickTheme(o[0])">{{ o[1] }}</button>
        </div>
      </div>
    </template>

    <!-- Nox -->
    <template v-else-if="page.id === 'nox'">
      <h3 id="set-cameo" class="sh">Little sister's visits</h3>
      <div class="topic" style="padding:12px 14px">
        <label class="flex gap-3 items-start cursor-pointer">
          <input type="checkbox" :checked="cameo.on" style="width:22px;height:22px;flex:none" @change="setCameo('on', $event.target.checked)" />
          <div>
            <b style="font-weight:600">Let her peek in</b>
            <div class="meta">About once a day, on Nox's home screen (Nox first layout). Tap her to shoo her away.</div>
          </div>
        </label>
        <label class="flex gap-3 items-center cursor-pointer" style="margin-top:12px">
          <input type="checkbox" :checked="cameo.sound" style="width:22px;height:22px;flex:none" @change="setCameo('sound', $event.target.checked)" />
          <b style="font-weight:600">Sound effects</b>
        </label>
        <button class="mini" style="margin-top:12px" @click="showCameo">Show me now</button>
        <div class="meta" style="margin-top:6px">Saved on this device only.</div>
      </div>

      <h3 id="set-persona" class="sh">Personality</h3>
      <div v-if="!s" class="meta">Loading…</div>
      <div v-else class="topic" style="padding:12px 14px">
        <label class="flex gap-3 items-start cursor-pointer">
          <input type="checkbox" :checked="s.persona_enabled" style="width:22px;height:22px;flex:none" @change="savePersona('persona_enabled', $event.target.checked)" />
          <div>
            <b style="font-weight:600">Give the assistant a personality</b>
            <div class="meta">Used in chat only (local model). Documents, reports, meeting minutes and anything sent to the cloud stay plain and exact.</div>
          </div>
        </label>
        <div v-if="s.persona_enabled">
          <label style="display:block;font-size:0.75rem;color:var(--mute);margin-top:10px">Name
            <input style="width:100%;margin-top:4px" :value="s.persona_name" maxlength="40" @change="savePersona('persona_name', $event.target.value)" />
          </label>
          <label style="display:block;font-size:0.75rem;color:var(--mute);margin-top:10px">How it addresses you (optional)
            <input style="width:100%;margin-top:4px" :value="s.persona_address" maxlength="60" placeholder="e.g. Kris, boss" @change="savePersona('persona_address', $event.target.value)" />
          </label>
          <div class="lbl">Her attitude (built in, always used)</div>
          <div class="pdefault">{{ s.persona_default || "…" }}</div>
          <div class="lbl" style="display:flex;align-items:baseline;gap:8px"><span style="flex:1">Add to her attitude</span>
            <a v-if="hasAdds" href="#" style="color:var(--accent);font-size:0.75rem" @click.prevent="resetAttitude">Reset to default</a></div>
          <div class="seg addseg" role="tablist" aria-label="Where the addition applies">
            <button v-for="p in ADD_PLACES" :key="p.id" role="tab" :aria-selected="addPlace === p.id" :class="{ on: addPlace === p.id }" @click="addPlace = p.id">{{ p.label }}<i v-if="(s[p.key] || '').trim()" class="dot" aria-label="(has text)"></i></button>
          </div>
          <textarea v-model="addText" rows="3" style="width:100%;margin-top:6px" maxlength="600" :placeholder="addPlace === 'talk' ? 'e.g. Keep spoken answers to one or two sentences. Mix in a little Taglish.' : 'e.g. Call my workload what it is. A bit more banter on Fridays.'"></textarea>
          <div class="meta" style="margin:2px 0 0">{{ addCur.hint }} Added on top of the built-in attitude in everyday replies (not in drafts, summaries, or when you sound stressed). {{ addText.length }}/600</div>
          <div class="flex gap-2 items-center" style="margin-top:6px">
            <button class="mini pri" :disabled="!addDirty" @click="saveAdd">Save</button>
            <button v-if="addDirty" class="mini ghost" @click="addText = s[addCur.key] || ''">Undo</button>
            <span v-if="addSaved" class="meta" style="margin:0">{{ addSaved }}</span>
          </div>
          <div v-if="addErr" class="err" style="margin-top:6px">{{ addErr }}</div>
          <div v-if="s.persona_style_old" class="meta" style="margin-top:6px">Your earlier attitude text was kept and moved to “Everywhere” as an addition.</div>
          <div class="meta" style="margin-top:6px">Additions change her tone only. They can't make her skip the card and your Accept, or say a change happened when it didn't; text asking for that is refused. See exactly what she gets under Nox's rules › What Nox is told.</div>
          <label style="display:block;font-size:0.75rem;color:var(--mute);margin-top:10px">Standing notes about you (optional)
            <textarea rows="3" style="width:100%;margin-top:4px" :value="s.persona_notes" maxlength="800" placeholder="e.g. I'm a manager in compliance; keep answers short." @change="savePersona('persona_notes', $event.target.value)"></textarea>
          </label>
        </div>
      </div>

      <h3 id="set-noxchat" class="sh">Tasks in chat</h3>
      <div v-if="!app.voice" class="meta">Loading…</div>
      <div v-else class="topic" style="padding:12px 14px">
        <label class="flex gap-3 items-start cursor-pointer">
          <input type="checkbox" :checked="app.voice.auto_tasks" style="width:22px;height:22px;flex:none" @change="setVoice('auto_tasks', $event.target.checked)" />
          <div>
            <b style="font-weight:600">Nox notices tasks in chat</b>
            <div class="meta">When you mention something you need to do (even without saying “add a task”), or paste notes with action items, Nox offers to add it to the Tracker. It is always a card you accept or dismiss, runs on the laptop's local model only, and stays silent when there is nothing to add.</div>
          </div>
        </label>
        <label style="display:block;margin-top:12px">
          <b style="font-weight:600">When you ask Nox to change something</b>
          <select style="width:100%;margin-top:4px" :value="app.voice.change_intro || 'describe'" @change="setVoice('nox_change_intro', $event.target.value)">
            <option value="describe">She says what she'll change, e.g. I'll move “Finalize presentation” to Friday once you tap Accept.</option>
            <option value="short">One short line, e.g. The changes are on the card below. Your call.</option>
          </select>
          <div class="meta">Either way the changes only happen when you tap Accept on the card.</div>
        </label>
      </div>

      <h3 class="sh">Nox's rules</h3>
      <div class="topic" style="padding:0">
        <button class="setrow" @click="openPage('rules')">
          <span class="seticon" aria-hidden="true">📋</span>
          <span class="setmain"><b>Rules list</b><span class="meta">{{ rulesCount.length ? rulesCount.filter(r => r.on !== false).length + " on" + (rulesCount.some(r => r.on === false) ? " · " + rulesCount.filter(r => r.on === false).length + " off" : "") + " · weekly review, what Nox is told" : "Add rules, weekly review, what Nox is told" }}</span></span>
          <span class="setgo" aria-hidden="true">›</span>
        </button>
      </div>

      <h3 id="set-noxlog" class="sh">Nox actions log</h3>
      <div class="topic" style="padding:12px 14px">
        <div class="meta" style="margin:0 0 8px">When Nox proposes changes to your files or tasks, nothing happens until you tap Accept. Every proposal, Accept, Decline and result (including anything that failed or was skipped) is written to <b>nox-actions-log.md</b> in the AWA data folder. Deleted files only ever go to the hidden trash inside the Files folder.</div>
        <button class="mini" :disabled="noxLogBusy" @click="showNoxLog">{{ noxLog === null ? "Show the log" : "Refresh" }}</button>
        <pre v-if="noxLog !== null" class="meta" style="white-space:pre-wrap;max-height:300px;overflow:auto;margin:8px 0 0;user-select:text">{{ noxLog }}</pre>
      </div>
    </template>

    <!-- Nox's rules (its own page) -->
    <template v-else-if="page.id === 'rules'">
      <div v-if="wsx.all" class="meta">You are in the All view, which is read-only. Pick a workspace from the header to teach Nox.</div>
      <TeachNox v-else />
    </template>

    <!-- Voice and meetings -->
    <template v-else-if="page.id === 'voice'">
      <div class="meta" style="margin:0 0 4px">
        Speech-to-text: {{ app.voice ? (app.voice.available ? "Whisper is ready" : "the Whisper model is missing") : "checking…" }}.
        Read-aloud voice: {{ app.voice ? (app.voice.tts ? "ready" : "the voice service isn't running") : "checking…" }}.
        Recordings and transcripts never leave the laptop.
      </div>

      <h3 id="set-talk" class="sh">Talk (hands-free)</h3>
      <div class="topic" style="padding:12px 14px">
        <div class="meta" style="margin:0 0 8px">Open it from the 🎧 Talk button in the Nox panel. These two choices are kept on this device only.</div>
        <label class="flex gap-3 items-start cursor-pointer">
          <input v-model="barge" type="checkbox" style="width:22px;height:22px;flex:none" @change="setBarge(barge)" />
          <div><div>Allow interrupting by voice</div><div class="meta">While Nox is speaking, the microphone stays open so you can cut in. Without headphones, Nox's own voice can leak into the microphone; switch this off if it keeps interrupting itself. Then the microphone is off while Nox speaks.</div></div>
        </label>
        <label class="flex gap-3 items-start cursor-pointer" style="margin-top:12px">
          <input v-model="timings" type="checkbox" style="width:22px;height:22px;flex:none" @change="setTimings(timings)" />
          <div><div>Show timings</div><div class="meta">A small line on the Talk screen showing how long each step took.</div></div>
        </label>
      </div>

      <template v-if="app.voice">
        <h3 id="set-speech" class="sh">Speech recognition</h3>
        <div class="topic" style="padding:12px 14px">
          <div class="row2">
            <label style="display:block;font-size:0.75rem;color:var(--mute)">Spoken language
              <select style="width:100%;margin-top:4px" :value="app.voice.language" @change="setVoice('stt_language', $event.target.value)">
                <option value="">Detect (English or Tagalog)</option>
                <option value="en">English</option>
                <option value="tl">Tagalog</option>
                <option value="any">Detect (any language)</option>
              </select>
              <span>The default only chooses between English and Tagalog, so Tagalog isn't mistaken for Indonesian. If it is still misheard, pick Tagalog here.</span>
            </label>
            <label v-if="app.voice.large_available" style="display:block;font-size:0.75rem;color:var(--mute)">Speech model
              <select style="width:100%;margin-top:4px" :value="app.voice.model_choice" @change="setVoice('stt_model', $event.target.value)">
                <option value="turbo">Fast (Whisper large-v3-turbo)</option>
                <option value="large-v3">More accurate (Whisper large-v3): better for Tagalog, slower</option>
              </select>
            </label>
            <label style="display:block;font-size:0.75rem;color:var(--mute)">Transcribe with
              <select style="width:100%;margin-top:4px" :value="app.voice.device" @change="setVoice('stt_device', $event.target.value)">
                <option value="cpu">Processor (works everywhere)</option>
                <option value="cuda">Graphics card (falls back to the processor if unavailable)</option>
              </select>
            </label>
          </div>
        </div>

        <h3 id="set-readaloud" class="sh">Read-aloud voice</h3>
        <div class="topic" style="padding:12px 14px">
          <div class="row2">
            <label style="display:block;font-size:0.75rem;color:var(--mute)">Voice
              <select style="width:100%;margin-top:4px" :value="app.voice.voice" @change="setVoice('tts_voice', $event.target.value)">
                <option v-for="v in app.voice.voices" :key="v" :value="v">{{ v }}</option>
              </select>
            </label>
            <label style="display:block;font-size:0.75rem;color:var(--mute)">Speed
              <select style="width:100%;margin-top:4px" :value="String(app.voice.speed)" @change="setVoice('tts_speed', Number($event.target.value))">
                <option v-for="x in [0.8, 0.9, 1, 1.1, 1.2, 1.3, 1.5]" :key="x" :value="String(x)">{{ x }}×</option>
              </select>
            </label>
          </div>
          <button class="mini" style="margin-top:10px" @click="testVoice">🔊 Test the voice</button>
        </div>

        <h3 id="set-meetings" class="sh">Meetings</h3>
        <div class="topic" style="padding:12px 14px">
          <label class="flex gap-3 items-start cursor-pointer">
            <input type="checkbox" :checked="app.voice.keep_recordings" style="width:22px;height:22px;flex:none" @change="setVoice('keep_recordings', $event.target.checked)" />
            <div>
              <b style="font-weight:600">Keep meeting recordings</b>
              <div class="meta">The audio stays beside the transcript in the topic's folder. Turn off to delete each recording once it has been transcribed.</div>
            </div>
          </label>
          <label class="flex gap-3 items-start cursor-pointer" style="margin-top:12px">
            <input type="checkbox" :checked="app.voice.live" style="width:22px;height:22px;flex:none" @change="setVoice('live_transcribe', $event.target.checked)" />
            <div>
              <b style="font-weight:600">Show the transcript live while recording</b>
              <div class="meta">The laptop transcribes as you go, a few seconds behind the meeting, using the graphics card. It is off automatically when “Transcribe with” is the processor, and the recording is then transcribed after you stop.</div>
            </div>
          </label>
          <label class="flex gap-3 items-start cursor-pointer" style="margin-top:12px">
            <input type="checkbox" :checked="app.voice.speaker_labels && app.voice.speakers_available" :disabled="!app.voice.speakers_available" style="width:22px;height:22px;flex:none" @change="setVoice('speaker_labels', $event.target.checked)" />
            <div>
              <b style="font-weight:600">Label who is speaking (Speaker 1, Speaker 2…)</b>
              <div class="meta">{{ app.voice.speakers_available ? "Added in the background after the transcript is ready, using a small speaker model on this laptop. A best guess: it can be wrong when voices are alike or people talk over each other. You can rename the speakers afterwards." : "The speaker models aren't installed on the laptop." }}</div>
            </div>
          </label>
        </div>
      </template>
      <div v-else class="meta" style="margin-top:12px">Loading…</div>
    </template>

    <!-- Security -->
    <template v-else-if="page.id === 'security'">
      <h3 id="set-pin" class="sh">App lock (PIN)</h3>
      <div class="topic" style="padding:12px 14px">
        <div class="meta" style="margin:0 0 8px">{{ app.pinSet ? "🔒 A PIN is set. A device signs in once and stays signed in until it has not been used for the auto-lock time below (30 days at most)." : "🔓 No PIN is set: anyone who can reach your laptop on Tailscale can open the app. Choose a PIN (4 or more characters; longer is safer)." }}</div>
        <template v-if="!app.pinSet">
          <input v-model="pinNew" type="password" autocomplete="new-password" placeholder="New PIN" style="width:100%;margin-bottom:6px" />
          <input v-model="pinNew2" type="password" autocomplete="new-password" placeholder="New PIN again" style="width:100%;margin-bottom:8px" />
          <button class="pri" :disabled="pinBusy" @click="pinSetNew">Set the PIN</button>
        </template>
        <template v-else>
          <label style="display:block;font-size:0.75rem;color:var(--mute);margin-bottom:12px">Lock automatically after
            <select style="width:100%;margin-top:4px" :value="app.idleMinutes" @change="setIdle(Number($event.target.value))">
              <option v-for="m in app.idleChoices" :key="m" :value="m">{{ idleLabel(m) }}</option>
            </select>
            <span>Counted from the last time you used the app. A phone left open on this page locks itself too.</span>
          </label>
          <input v-model="pinCur" type="password" autocomplete="current-password" placeholder="Current PIN" style="width:100%;margin-bottom:6px" />
          <input v-model="pinNew" type="password" autocomplete="new-password" placeholder="New PIN (to change it)" style="width:100%;margin-bottom:8px" />
          <div class="flex gap-2 flex-wrap">
            <button class="pri" :disabled="pinBusy || !pinNew" @click="pinChange">Change PIN</button>
            <button class="ghost" :disabled="pinBusy" @click="pinRemove">Remove the PIN</button>
            <button class="ghost" :disabled="pinBusy" @click="pinSignOutAll">Sign out other devices</button>
            <button class="ghost" @click="pinLockNow">Lock this device now</button>
          </div>
        </template>
        <div v-if="pinMsg" class="meta" style="margin-top:8px" :class="{ 'due-over': pinBad }">{{ pinMsg }}</div>
        <div class="meta" style="margin-top:8px">Forgotten PIN? In an Ubuntu terminal run <code>python3 ~/awa/awa_pin.py reset</code>.</div>
      </div>

      <h3 id="set-passkeys" class="sh">Passkeys</h3>
      <div v-if="!app.pinSet" class="meta">Passkeys sign you in instead of typing the PIN, so set a PIN above first.</div>
      <template v-else>
        <div class="topic" style="padding:12px 14px">
          <div class="meta" style="margin:0 0 6px">Sign in with your fingerprint, face or screen lock instead of typing the PIN. The PIN stays as the backup. A passkey works only at this app's web address; if that ever changes, use the PIN and add new ones.</div>
          <div v-for="k in passkeys" :key="k.id" class="frow" style="padding:6px 0">
            <div style="flex:1;min-width:0"><b style="font-weight:600">🔑 {{ k.name }}</b><div class="meta">added {{ k.created }}<template v-if="k.last_used"> · last used {{ k.last_used }}</template></div></div>
            <button class="mini del" @click="removePasskey(k)">Remove</button>
          </div>
          <div v-if="!passkeys.length" class="meta">No passkeys yet.</div>
          <div v-if="!app.passkeyReady" class="meta" style="margin-top:6px">Passkey support isn't installed on the laptop.</div>
          <div v-else-if="!pkOk" class="meta" style="margin-top:6px">This browser can't make passkeys here. Passkeys need the secure (https) address.</div>
          <div v-else class="flex gap-2 items-center flex-wrap" style="margin-top:8px">
            <input v-model="pkName" placeholder="Name, e.g. My phone" maxlength="40" style="flex:1;min-width:140px" />
            <button class="pri" :disabled="pkBusy" @click="addPk">Add a passkey on this device</button>
          </div>
        </div>
      </template>
    </template>

    <!-- Files and documents -->
    <template v-else-if="page.id === 'files'">
      <div v-if="!s" class="meta">Loading…</div>
      <template v-else>
        <h3 id="set-folders" class="sh">Folders the assistant may use</h3>
        <div class="meta">The assistant can only open and change files inside these folders (and their subfolders). Nothing else on the laptop is reachable from the app. Supported files: .docx, .xlsx, .pptx, .md, .txt.</div>
        <div class="topic" style="padding:4px 0">
          <div v-if="!s.folders.length" class="meta" style="padding:10px 14px">No folders yet. Add one below to let the assistant open and change files there.</div>
          <div v-for="f in s.folders" :key="f.path" class="frow">
            <div style="flex:1;min-width:0"><b style="font-weight:600">📁 {{ f.label }}</b><div class="meta" style="word-break:break-all">{{ f.path }}</div></div>
            <button class="mini del" @click="remove(f)">Remove</button>
          </div>
        </div>
        <div class="add" style="border:0;padding:10px 0 0">
          <input v-model="path" style="flex:1;min-width:0" placeholder="Folder path, e.g. C:\Users\you\Documents\Work" @keydown.enter="add(path)" />
          <button class="pri" @click="add(path)">Add</button>
        </div>
        <div v-if="s.suggestions.length" style="margin-top:8px">
          <div class="meta">Quick add:</div>
          <div class="flex gap-1.5 flex-wrap mt-1.5">
            <button v-for="p in s.suggestions" :key="p" class="mini" @click="add(p)">+ {{ p.replace(/^\/mnt\/c\/Users\//, "") }}</button>
          </div>
        </div>

        <h3 id="set-uploads" class="sh">Uploads</h3>
        <div class="topic" style="padding:12px 14px">
          <div class="meta" style="margin:0 0 4px">Files you upload from your phone are stored here, and are always available to the assistant:</div>
          <b style="font-weight:600;word-break:break-all">📥 {{ s.upload_dir }}</b>
          <div class="meta">{{ s.upload_dir === s.upload_default ? "This is the default folder." : "Custom folder. Default would be " + s.upload_default }}</div>
          <div class="add" style="border:0;padding:10px 0 0">
            <input v-model="uploadPath" style="flex:1;min-width:0" placeholder="Move uploads to… e.g. C:\Users\you\Documents\Inbox" @keydown.enter="moveUploads(uploadPath)" />
            <button class="pri" @click="moveUploads(uploadPath)">Move</button>
          </div>
          <button v-if="s.upload_dir !== s.upload_default" class="mini" style="margin-top:8px" @click="moveUploads('')">Back to the default folder</button>
        </div>

        <h3 id="set-saving" class="sh">Saving changes to your files</h3>
        <label class="topic flex gap-3 items-start cursor-pointer" style="padding:12px 14px">
          <input type="checkbox" :checked="s.ask_overwrite" style="width:22px;height:22px;flex:none" @change="set('ask_overwrite', $event.target.checked, $event.target)" />
          <div>
            <b style="font-weight:600">Ask before overwriting a file</b>
            <div class="meta">When you accept a change you choose: overwrite the original, or save the change as a new copy beside it. If your request says “replace” or “overwrite”, the original is overwritten without asking. Either way the previous version is kept in a hidden .awa-versions folder next to the file.</div>
          </div>
        </label>

        <h3 id="set-word" class="sh">Word documents</h3>
        <div v-if="s.word_available">
          <label class="topic flex gap-3 items-start cursor-pointer mb-2" style="padding:12px 14px">
            <input type="checkbox" :checked="s.docx_engine !== 'xml'" style="width:22px;height:22px;flex:none" @change="set('docx_engine', $event.target.checked ? 'auto' : 'xml', $event.target)" />
            <div>
              <b style="font-weight:600">Edit .docx files through Microsoft Word</b>
              <div class="meta">Word makes the changes itself, so formatting, tables, fields and page setup stay exactly as they are. Needs Word on this laptop; files open in Word must be closed first.</div>
            </div>
          </label>
          <label class="topic flex gap-3 items-start cursor-pointer mb-2" style="padding:12px 14px">
            <input type="checkbox" :checked="s.track_changes" style="width:22px;height:22px;flex:none" @change="set('track_changes', $event.target.checked, $event.target)" />
            <div>
              <b style="font-weight:600">Show my changes by default</b>
              <div class="meta">Pre-selected when you save a change to a Word, Excel or PowerPoint file: tracked changes in Word, highlighted cells with a was → now note in Excel, and a comment per changed slide in PowerPoint. You can still choose clean or marked each time you save.</div>
            </div>
          </label>
        </div>
        <div v-else class="meta">Microsoft Word wasn't found on this laptop, so Word files are edited directly in the file (formatting of changed paragraphs may be simplified).</div>
      </template>
    </template>

    <!-- Cloud and accounts -->
    <template v-else-if="page.id === 'cloud'">
      <h3 id="set-cloudlog" class="sh">Cloud: what has left this laptop</h3>
      <div class="topic" style="padding:12px 14px">
        <div class="meta" style="margin:0 0 6px">The Cloud switch in the message box is off by default. With it on, every send shows you the exact text first and needs your approval (unless you allow sending without asking for a while, below), and is only possible for topics and documents marked cloud-allowed. Every send is written to a log, with a copy of the exact text.</div>
        <div class="meta" style="margin:0 0 6px">Claude: {{ claude ? (claude.logged_in ? "signed in" : claude.installed ? "not signed in (run `claude auth login` in Ubuntu)" : "not installed") : "checking…" }}</div>
        <button class="mini" @click="toggleLog">{{ logText === null ? "Show the cloud log" : "Hide the cloud log" }}</button>
        <pre v-if="logText !== null" style="white-space:pre-wrap;word-break:break-word;max-height:40vh;overflow:auto;font:0.75rem/1.4 ui-monospace,monospace;background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:8px;margin:8px 0 0">{{ logText || "Nothing has been sent yet." }}</pre>
      </div>

      <h3 id="set-claude" class="sh">Claude (cloud)</h3>
      <div v-if="!s" class="meta">Loading…</div>
      <div v-else class="topic" style="padding:12px 14px">
        <div class="meta" style="margin:0 0 8px">Used for cloud sends (the Cloud switch) and for “Ask Claude Code instead”. These choices set the model and how hard it thinks.</div>
        <label style="display:block;margin:0 0 4px">Send to Claude without asking
          <select style="width:100%;margin-top:4px" :value="s.cloud_auto_left > 0 ? 'on' : 0" @change="set('cloud_auto_minutes', Number($event.target.value))">
            <option v-if="s.cloud_auto_left > 0" value="on" disabled>On until {{ cloudAutoEnds }}</option>
            <option :value="0">Off (ask every time)</option>
            <option :value="15">For 15 minutes</option>
            <option :value="60">For 1 hour</option>
            <option :value="480">For 8 hours</option>
          </select>
        </label>
        <div class="meta" style="margin:0 0 10px">Until the time is up, with the Cloud switch on, messages go straight to Claude with no preview. Local-only topics and documents are still never sent, you are still asked if the text looks like it holds a password or key, and every send is still logged.</div>
        <div class="row2">
          <label style="display:block;font-size:0.75rem;color:var(--mute)">Model
            <select style="width:100%;margin-top:4px" :value="s.claude_model" @change="set('claude_model', $event.target.value)">
              <option v-for="m in s.claude_models" :key="m.id" :value="m.id">{{ m.label }}</option>
            </select>
          </label>
          <label style="display:block;font-size:0.75rem;color:var(--mute)">Effort
            <select style="width:100%;margin-top:4px" :value="s.claude_effort" @change="set('claude_effort', $event.target.value)">
              <option v-for="e in s.claude_efforts" :key="e" :value="e">{{ e }}</option>
            </select>
          </label>
        </div>
      </div>

      <h3 id="set-google" class="sh">Google (Drive, Docs, Sheets, Calendar)</h3>
      <div class="topic" style="padding:12px 14px">
        <div class="meta" style="margin:0 0 8px">Nox can read your Google files and calendar, and propose changes that only happen after you tap Accept (the old version is kept). Files you read here are handled by the local model on this laptop. Uploads only come from documents marked cloud-allowed, after you see the exact text. Every change or upload is written to the cloud log. Setup steps: google-workspace-setup.md in the project files.</div>
        <div v-if="!gs" class="meta">Checking…</div>
        <template v-else-if="!gs.configured">
          <div class="meta" style="margin:0 0 6px">Paste the OAuth client you made in the Google Cloud console. Register this redirect address there: <b style="word-break:break-all">{{ gRedirect }}</b></div>
          <input v-model="gId" autocomplete="off" placeholder="Client ID (…apps.googleusercontent.com)" style="width:100%;margin-bottom:6px" />
          <input v-model="gSecret" type="password" autocomplete="off" placeholder="Client secret" style="width:100%;margin-bottom:6px" />
          <button class="pri w-full" :disabled="!gId.trim() || !gSecret.trim() || !!gBusy" @click="gSave">Save client</button>
        </template>
        <template v-else>
          <div class="meta" style="margin:0 0 6px">Redirect address registered in Google: <b style="word-break:break-all">{{ gRedirect }}</b></div>
          <div v-for="a in gs.accounts" :key="a.id" style="border:1px solid var(--line);border-radius:10px;padding:8px 10px;margin-bottom:8px">
            <div class="flex gap-2" style="align-items:center"><b style="flex:1;min-width:0;word-break:break-word">{{ a.label }}</b>
              <button class="mini" :disabled="!!gBusy" @click="gRename(a)">Rename</button></div>
            <div class="meta">{{ a.email || "account" }} · {{ a.connected ? "connected" : "sign-in expired or revoked" }}</div>
            <ul v-if="a.connected" style="margin:6px 0;padding-left:18px;font-size:0.8125rem"><li v-for="x in a.scopes" :key="x.scope">{{ x.label }}</li></ul>
            <div v-if="a.connected" class="meta" style="margin:0 0 6px">Edits: <b>{{ a.edits_on ? "on" : "off" }}</b>{{ a.edits_on ? " (each change still needs your Accept)" : a.can_edit ? " (permission given at Google, but switched off here)" : " (not allowed: read only)" }}</div>
            <div class="flex gap-2" style="flex-wrap:wrap">
              <button v-if="!a.connected" class="pri" :disabled="!!gBusy" @click="gConnect(a.can_edit, a.id)">Connect again</button>
              <button v-if="a.connected && !a.can_mail" class="mini" :disabled="!!gBusy" @click="gConnect(a.can_edit, a.id)">Add Gmail (read only)…</button>
              <button v-if="a.connected && !a.can_edit" class="mini" :disabled="!!gBusy" @click="gConnect(true, a.id)">Allow edits… (asks Google for more access)</button>
              <button v-else-if="a.connected && a.edits_on" class="mini" :disabled="!!gBusy" @click="gEdits(false, a.id)">Turn edits off</button>
              <button v-else-if="a.connected" class="mini" :disabled="!!gBusy" @click="gEdits(true, a.id)">Turn edits on</button>
              <button class="mini" :disabled="!!gBusy" @click="gDisconnect(a)">Disconnect</button>
            </div>
          </div>
          <div class="flex gap-2 flex-wrap" style="margin-top:6px">
            <input v-model="gLabel" placeholder="Name, e.g. Work or Personal" style="flex:1;min-width:140px" />
            <button class="pri" :disabled="!!gBusy" @click="gConnect(false, '', gLabel)">{{ gs.accounts.length ? "Add another account" : "Connect Google (read only)" }}</button>
          </div>
          <div class="flex gap-2" style="margin-top:8px;flex-wrap:wrap">
            <button v-if="gs.accounts.some(a => a.connected)" class="mini" @click="ui.google = true">Open Google files…</button>
            <button class="mini" :disabled="!!gBusy" @click="gForget">Remove the saved client (and all accounts)</button>
          </div>
        </template>
      </div>
    </template>

    <!-- Backup and about -->
    <template v-else-if="page.id === 'backup'">
      <h3 id="set-backup" class="sh">Backup</h3>
      <div class="topic" style="padding:12px 14px">
        <div v-if="bk && bk.never" class="meta" style="margin:0 0 6px">No backup has run yet. The nightly one runs at 2:00.</div>
        <div v-else-if="bk" class="meta" style="margin:0 0 6px" :class="{ 'due-over': !bk.ok }">
          {{ bk.ok ? "✅ Last backup" : "⚠ The last backup FAILED" }}: {{ bk.time && bk.time.replace("T", " ") }}
          <template v-if="bk.ok"> · {{ bk.files }} files, {{ (bk.size / 1024).toFixed(0) }} KB · {{ bk.audio_files }} recording(s) · {{ bk.uploads_new }} new upload(s)</template>
          <template v-else> — {{ bk.error }}</template>
        </div>
        <div class="meta" style="margin:0 0 8px">Every night at 2:00 the laptop saves everything the app stores (tasks, chats, documents with their earlier versions, transcripts, jobs, settings), every meeting recording and every file you uploaded, into <b>C:\Users\rocal\AWA-backup</b>. Daily copies are kept 14 days, plus each Sunday's for 8 weeks. Recordings are kept for good. This is on the same laptop: copy that folder to a USB drive or cloud drive now and then in case you lose the laptop.</div>
        <button class="mini" :disabled="bk && bk.running" @click="backupNow">{{ bk && bk.running ? "⏳ Backing up…" : "Back up now" }}</button>
      </div>

      <h3 id="set-about" class="sh">About</h3>
      <div class="topic" style="padding:12px 14px">
        <div v-if="s" class="meta">Notes and chats are stored in {{ s.data_dir }}</div>
        <div v-if="s" class="meta">Last nightly backup: {{ s.last_backup || "none yet" }}</div>
        <div v-else class="meta">Loading…</div>
      </div>
    </template>
  </template>
</template>

<style scoped>
.setsearch { width: 100%; margin-bottom: 10px; }
.setrow { display: flex; align-items: center; gap: 12px; width: 100%; text-align: left; font: inherit; color: var(--ink); background: none; border: 0; border-bottom: 1px solid var(--line); padding: 13px 14px; min-height: 60px; cursor: pointer; }
.setrow:last-child { border-bottom: 0; }
.setrow:active, .setrow:hover { background: color-mix(in srgb, var(--accent) 8%, transparent); }
.seticon { font-size: 1.375rem; width: 28px; text-align: center; flex: none; }
.setmain { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.setmain b { font-weight: 600; }
.setmain .meta { margin: 0; }
.setgo { font-size: 1.375rem; color: var(--mute); flex: none; }
.pdefault { font-size: 0.8125rem; line-height: 1.45; color: var(--mute); background: var(--bg); border: 1px dashed var(--line); border-radius: 8px; padding: 8px 10px; }
.addseg { overflow-x: auto; scrollbar-width: none; }
.addseg button { flex: 1 0 auto; padding: 7px 10px; font-size: 0.8125rem; white-space: nowrap; position: relative; }
.addseg .dot { display: inline-block; width: 6px; height: 6px; border-radius: 50%; background: currentColor; margin-left: 5px; vertical-align: middle; opacity: .8; }
.sethead { display: flex; align-items: center; gap: 10px; margin-bottom: 4px; }
.sethead h2 { font-size: 1.125rem; margin: 0; font-weight: 600; flex: 1; min-width: 0; }
.sh { scroll-margin-top: 72px; }             /* a search hit or deep link lands below the fixed header */
@media (max-width: 520px) { .row2 { grid-template-columns: 1fr; gap: 12px; } }   /* phones: one choice per line, so long options aren't cut off */
</style>
