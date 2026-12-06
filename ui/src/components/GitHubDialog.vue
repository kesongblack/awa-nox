<script setup>
import { ask } from "../lib/dialogs";
import { computed, onMounted, ref } from "vue";
import { api, runJob } from "../api";
import { useUi } from "../stores/ui";

// Bring a repository from GitHub onto the laptop (a read-only copy in the AWA projects folder), then use it as the code repository.
// The token you paste is checked with GitHub, then kept only on the laptop in a private file. It is never shown again.
const ui = useUi();
const dlg = ref(null);
const st = ref(null), repos = ref([]), q = ref(""), spec = ref(""), token = ref("");
const busy = ref(""), err = ref(""), note = ref("");

const close = () => { ui.github = null; };
async function loadStatus() {
  try { st.value = await api("/api/github/status"); } catch (e) { err.value = e.message; }
  if (st.value && st.value.connected) loadRepos();
}
async function loadRepos() {
  busy.value = "list"; err.value = "";
  try { repos.value = (await api("/api/github/repos", {})).repos; } catch (e) { err.value = e.message; }
  busy.value = "";
}
async function connect() {
  busy.value = "connect"; err.value = "";
  try { st.value = await api("/api/github/connect", { token: token.value }); token.value = ""; loadRepos(); } catch (e) { err.value = e.message; }
  busy.value = "";
}
async function disconnect() {
  if (!await ask("Remove the saved GitHub token from this laptop? (Repositories already copied stay where they are.)")) return;
  st.value = await api("/api/github/disconnect", {}); repos.value = [];
}
async function clone(full) {
  busy.value = full; err.value = ""; note.value = "Copying " + full + "… (large repositories take a while)";
  try {
    const r = await runJob("/api/github/clone", { repo: full });
    const cb = ui.github.onPick; close(); cb({ name: r.name, path: r.path });
  } catch (e) { err.value = e.message; note.value = ""; }
  busy.value = "";
}
const shown = computed(() => repos.value.filter(r => !q.value || r.full_name.toLowerCase().includes(q.value.toLowerCase())));
onMounted(() => { dlg.value.showModal(); loadStatus(); });
</script>

<template>
  <dialog ref="dlg" class="hist" @close="close" @cancel="close">
    <b>Get a repository from GitHub</b>
    <div class="meta" style="margin:6px 0">A read-only copy is saved on this laptop in the AWA projects folder, and only github.com is contacted. Nothing is ever pushed back.</div>

    <div v-if="!st" class="empty">Loading…</div>
    <template v-else-if="!st.connected">
      <div class="meta" style="margin:6px 0">Paste a GitHub token with <b>read-only access to Contents</b> (GitHub → Settings → Developer settings → Fine-grained tokens). It is kept in a private file on the laptop and never shown again.</div>
      <input v-model="token" type="password" autocomplete="off" placeholder="ghp_… or github_pat_…" class="w-full" style="margin-bottom:8px" @keydown.enter="connect" />
      <button class="pri w-full" :disabled="!token.trim() || busy === 'connect'" @click="connect">{{ busy === "connect" ? "Checking…" : "Connect GitHub" }}</button>
    </template>
    <template v-else>
      <div class="meta" style="display:flex;gap:8px;align-items:center;margin:6px 0"><span style="flex:1">Connected as <b>{{ st.user }}</b></span><button class="mini" @click="disconnect">Disconnect</button></div>
      <div class="flex gap-2" style="margin-bottom:8px">
        <input v-model="spec" placeholder="owner/repository" style="flex:1;min-width:0" @keydown.enter="spec.trim() && clone(spec.trim())" />
        <button class="pri" :disabled="!spec.trim() || !!busy" @click="clone(spec.trim())">Get it</button>
      </div>
      <input v-model="q" placeholder="Filter your repositories…" class="w-full" style="margin-bottom:6px" />
      <div v-if="busy === 'list'" class="empty">Loading your repositories…</div>
      <div v-for="r in shown" :key="r.full_name" class="hrow">
        <div class="hmain" @click="!busy && clone(r.full_name)">
          <b>{{ r.private ? "🔒" : "📂" }} {{ r.full_name }}</b><span v-if="r.cloned" class="meta"> · already copied (tap to update)</span>
          <div class="meta">{{ r.description || "No description" }}{{ r.pushed ? " · last push " + r.pushed : "" }}</div>
        </div>
      </div>
      <div v-if="!busy && st.connected && !shown.length && !err" class="empty">No repositories found.</div>
    </template>
    <div v-if="note" class="meta" style="margin-top:8px">{{ note }}</div>
    <div v-if="err" class="err" style="margin-top:8px">{{ err }}</div>
    <div style="margin-top:12px;text-align:right"><button class="ghost" :disabled="!!busy && busy !== 'list'" @click="dlg.close()">Cancel</button></div>
  </dialog>
</template>
