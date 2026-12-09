<script setup>
import { computed, onMounted, ref } from "vue";
import { api } from "../api";
import { ask, askText, notify } from "../lib/dialogs";
import { useWorkspaces } from "../stores/workspace";

// Settings > Workspaces: rename, the label NEW topics and documents start with, archive. (Retention comes with the clean-up step.)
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
onMounted(load);
</script>

<template>
  <h3 id="set-workspaces" class="sh">Workspaces</h3>
  <p class="hint">Each workspace keeps its own tasks, topics, documents, chats and rules. Nox's personality, the lock and the venting chat are shared. A workspace's label applies only to topics and documents you create <b>after</b> you set it; it never changes an existing one, and the privacy check on each item still decides what can leave this laptop.</p>
  <div v-if="err" class="err">{{ err }}</div>
  <div v-for="w in live" :key="w.id" class="card" style="margin:8px 0">
    <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
      <span class="wsdot" :style="{ background: w.color }"></span><b style="flex:1">{{ w.name }}</b>
      <button class="mini" @click="rename(w)">Rename</button>
      <button v-if="live.length > 1" class="mini" @click="archive(w)">Archive</button>
    </div>
    <label class="hint" style="display:block;margin-top:6px">New topics and documents start as
      <select :value="w.default_label" @change="setLabel(w, $event.target.value)"><option value="local-only">local-only (recommended)</option><option value="cloud-allowed">cloud-allowed</option></select>
    </label>
    <div class="hint" style="margin-top:4px">Data folder: <code>{{ w.data_path }}</code></div>
  </div>
  <div v-if="archived.length" class="hint">Archived: <span v-for="w in archived" :key="w.id">{{ w.name }} <button class="mini" @click="restore(w)">Bring back</button> </span></div>
  <button class="mini" @click="add">+ New workspace</button>
</template>
