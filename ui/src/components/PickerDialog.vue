<script setup>
import { onMounted, ref } from "vue";
import { api } from "../api";
import { useApp } from "../stores/app";
import { useUi } from "../stores/ui";

// Pick a file from the folders allowed in Settings.
const app = useApp();
const ui = useUi();
const dlg = ref(null);
const d = ref(null), err = ref(""), loading = ref(true);

async function go(path) {
  loading.value = true; err.value = "";
  try { d.value = await api("/api/files?path=" + encodeURIComponent(path || "")); } catch (e) { err.value = e.message; }
  loading.value = false;
}
onMounted(() => { dlg.value.showModal(); go(""); });
const close = () => { ui.picker = null; };
const dirMode = ui.picker.mode === "dir";
function pick(f) { const cb = ui.picker.onPick; close(); cb(f); }
function useFolder() { pick({ name: d.value.path.split("/").filter(Boolean).pop(), path: d.value.path }); }
function fromGitHub() { const cb = ui.picker.onPick; close(); ui.openGitHub(cb); }
function settings() { close(); app.openSettings("files"); }
const kb = f => Math.max(1, Math.round(f.size / 1024)) + " KB · " + new Date(f.mtime * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" });
</script>

<template>
  <dialog ref="dlg" class="hist" @close="close" @cancel="close">
    <b>{{ dirMode ? "Pick a code repository (a folder)" : "Pick a file" }}</b>
    <div class="meta" style="word-break:break-all;margin:6px 0">{{ d ? d.path || "Your allowed folders" : "" }}</div>
    <button v-if="dirMode && d && d.path" class="pri w-full mb-2" @click="useFolder">🗂 Use this folder</button>
    <button v-if="dirMode" class="w-full mb-2" @click="fromGitHub">⬇ Get a repository from GitHub…</button>
    <div v-if="loading" class="empty">Loading…</div>
    <div v-else-if="err" class="err">{{ err }}</div>
    <div v-else-if="d">
      <div v-if="d.parent !== null" class="hrow"><div class="hmain" @click="go(d.parent)"><b>⬆ Up</b></div></div>
      <div v-for="x in d.dirs" :key="x.path" class="hrow"><div class="hmain" @click="go(x.path)"><b>📁 {{ x.name }}</b></div></div>
      <div v-for="x in (dirMode ? [] : d.files)" :key="x.path" class="hrow">
        <div class="hmain" @click="pick(x)"><b>📄 {{ x.name }}</b><div class="meta">{{ kb(x) }}</div></div>
      </div>
      <template v-if="!d.path && !d.dirs.length">
        <div class="empty">No folders added yet.</div>
        <button class="pri" @click="settings">Open Settings to add one</button>
      </template>
      <div v-else-if="!dirMode && !d.dirs.length && !d.files.length" class="empty">No supported files here (.docx, .xlsx, .pptx, .md, .txt).</div>
      <div v-if="!dirMode && d.others" class="meta" style="padding:8px 6px">{{ d.others }} other file(s) hidden: type not supported yet.</div>
    </div>
    <div style="margin-top:12px;text-align:right"><button class="ghost" @click="dlg.close()">Cancel</button></div>
  </dialog>
</template>
