<script setup>
import { computed, onMounted, ref } from "vue";
import { api } from "../api";
import { ask, askText, notify } from "../lib/dialogs";
import { useWorkspaces } from "../stores/workspace";

// Settings > Workspaces: rename, the label NEW topics and documents start with, archive.
const wsx = useWorkspaces();
const all = ref([]), err = ref("");
const live = computed(() => all.value.filter(w => !w.archived));
const archived = computed(() => all.value.filter(w => w.archived));
async function load() { try { all.value = (await api("/api/workspaces")).workspaces; err.value = ""; await wsx.load(); } catch (e) { err.value = e.message; } }
async function call(action, body) { try { all.value = (await api("/api/workspaces/" + action, body)).workspaces; await wsx.load(); err.value = ""; } catch (e) { notify(e.message); } }
async function rename(w) { const n = await askText("New name", w.name, { ok: "Rename", title: "Rename workspace" }); if (n && n.trim() && n.trim() !== w.name) await call("update", { id: w.id, name: n.trim() }); }
async function setLabel(w, v) { await call("update", { id: w.id, default_label: v }); }
async function archive(w) {
  if (!(await ask("Archive “" + w.name + "”? Nothing is deleted; it just stops showing in the switcher. You can bring it back here.", { ok: "Archive", title: "Archive workspace" }))) return;
  await call("archive", { id: w.id, archived: true });
  if (wsx.active === w.id) location.reload();
}
async function restore(w) { await call("archive", { id: w.id, archived: false }); }
async function add() {
  const n = await askText("Name of the new workspace", "", { ok: "Create", title: "New workspace" });
  if (n && n.trim()) await call("create", { name: n.trim() });
}
const keepFor = (w, k) => (w.retention && w.retention[k]) || "";
async function setRet(w, k, v) { const n = v === "" ? null : parseInt(v, 10); if (n !== null && !(n >= 1)) { notify("Enter a number of days, or leave it empty to keep forever."); return load(); } await call("update", { id: w.id, retention: { [k]: n } }); }
const pv = ref(null);
async function previewClean() { try { pv.value = await api("/api/retention"); } catch (e) { notify(e.message); } }
const mb = b => (b / 1048576).toFixed(1) + " MB";
async function cleanNow() {
  const n = pv.value.venting.messages + pv.value.audio.length;
  if (!n || !(await ask("Move " + pv.value.venting.messages + " old private chat message(s) and " + pv.value.audio.length + " old recording(s) (" + mb(pv.value.audio_bytes) + ") to the clean-up folder? Nothing is erased: they are set aside in the retention-trash folder and can be put back. Tasks and documents are never touched.", { ok: "Move them", title: "Clean up" }))) return;
  try { const r = await api("/api/retention/apply", {}); pv.value = null; notify("Moved " + r.venting + " private chat message(s) and " + r.audio + " recording(s) aside."); } catch (e) { notify(e.message); }
}
onMounted(load);
</script>

<template>
  <h3 id="set-workspaces" class="sh">Workspaces</h3>
  <p class="hint">Each workspace keeps its own tasks, topics, documents, chats and rules. Nox's personality and the lock are shared. A workspace's label applies only to topics and documents you create <b>after</b> you set it; it never changes an existing one, and the privacy check on each item still decides what can leave this laptop.</p>
  <div v-if="err" class="err">{{ err }}</div>
  <div v-for="w in live" :key="w.id" class="card" style="margin:8px 0">
    <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
      <span class="wsdot" :style="{ background: w.color }"></span><b style="flex:1">{{ w.name }}</b>
      <button class="mini" @click="rename(w)">Rename</button>
      <button v-if="live.length > 1" class="mini" @click="archive(w)">Archive</button>
    </div>
    <div class="hint" style="margin-top:6px">Keep for (days; empty = forever):
      <label>private chat <input type="number" min="1" style="width:5em" :value="keepFor(w, 'venting_days')" @change="setRet(w, 'venting_days', $event.target.value)" /></label>
      <label>recordings <input type="number" min="1" style="width:5em" :value="keepFor(w, 'audio_days')" @change="setRet(w, 'audio_days', $event.target.value)" /></label>
    </div>
    <label class="hint" style="display:block;margin-top:6px">New topics and documents start as
      <select :value="w.default_label" @change="setLabel(w, $event.target.value)"><option value="local-only">local-only (recommended)</option><option value="cloud-allowed">cloud-allowed</option></select>
    </label>
    <div class="hint" style="margin-top:4px">Data folder: <code>{{ w.data_path }}</code></div>
  </div>
  <div v-if="archived.length" class="hint">Archived: <span v-for="w in archived" :key="w.id">{{ w.name }} <button class="mini" @click="restore(w)">Bring back</button> </span></div>
  <button class="mini" @click="add">+ New workspace</button>
  <h3 class="sh">Clean up old items</h3>
  <p class="hint">Looks for private chat messages and meeting recordings older than the limits above. You see the list first; then they are set aside (not erased). Tasks, documents and chats are never touched. The private chat is shared, so the shortest limit applies to it.</p>
  <button class="mini" @click="previewClean">Show what would be moved</button>
  <div v-if="pv" class="card" style="margin:8px 0">
    <div>{{ pv.venting.days ? pv.venting.messages + " private chat message(s) older than " + pv.venting.days + " days" : "The private chat is kept forever." }}</div>
    <div v-for="a in pv.audio" :key="a.path" class="meta" style="margin:2px 0">🎙 {{ a.path }} · {{ a.age_days }} days · {{ mb(a.bytes) }}</div>
    <div v-if="!pv.audio.length" class="meta">No old recordings.</div>
    <button class="mini" style="margin-top:6px" :disabled="!(pv.venting.messages + pv.audio.length)" @click="cleanNow">Move them aside</button>
  </div>
</template>
