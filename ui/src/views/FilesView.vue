<script setup>
import { ask, askText } from "../lib/dialogs";
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { registerBack } from "../lib/backnav";
import RowMenu from "../components/RowMenu.vue";
import { api } from "../api";
import { useApp } from "../stores/app";
import { useUi } from "../stores/ui";
import { remember } from "../lib/viewcache";
import { wsUrl } from "../lib/workspace";

// Files: one drop folder on the laptop (C:\Users\...\AWA-Drop). Upload, browse, make folders, rename, move, download.
// Nothing outside that folder can be reached. Deleting moves a file to a hidden trash folder inside it.
const app = useApp();
const ui = useUi();
const d = remember("files", ref(null), v => !v.path), err = ref(""), busy = ref(false), msg = ref("");
const picker = ref(null), over = ref(false);
const moving = ref(null);        // the item being moved: pick a folder for it

async function go(path) {
  err.value = "";
  try { d.value = await api("/api/drop/list?path=" + encodeURIComponent(path || "")); } catch (e) { err.value = e.message; }
  if (!path) loadLib();
}
onMounted(() => go(""));

// Below the drop folder: the newest files from all its folders, and files uploaded in chats.
const lib = ref(null), libErr = ref(""), find = ref(""), all = ref({});
const FIRST = 8;
async function loadLib() { libErr.value = ""; try { lib.value = await api("/api/files/library"); } catch (e) { libErr.value = e.message; } }
const sections = computed(() => {
  if (!lib.value) return [];
  const q = find.value.trim().toLowerCase();
  const match = s => !q || s.toLowerCase().includes(q);
  return [
    { id: "recent", title: "Recent files", empty: "No files yet.", rows: lib.value.recent.filter(x => match(x.name + " " + x.folder)) },
    { id: "uploads", title: "Uploaded in chats", empty: "Nothing uploaded in chats yet.", rows: lib.value.uploads.filter(x => match(x.name)) },
  ].map(s => ({ ...s, count: s.rows.length, rows: q || all.value[s.id] ? s.rows : s.rows.slice(0, FIRST) }));
});
const upHref = x => wsUrl("/api/file/download?path=" + encodeURIComponent(x.abs));
const dropHref = x => "/api/drop/download?path=" + encodeURIComponent(x.path);
const refresh = () => go(d.value ? d.value.path : "");     // Nox just changed files (an accepted batch)
onMounted(() => window.addEventListener("awa-files-changed", refresh));
onBeforeUnmount(() => window.removeEventListener("awa-files-changed", refresh));
const unBack = registerBack(30, () => { if (moving.value) { moving.value = null; picker.value = null; return true; } if (d.value && d.value.parent !== null) { go(d.value.parent); return true; } return false; });
onBeforeUnmount(unBack);

async function send(files) {
  busy.value = true; err.value = ""; msg.value = "";
  let n = 0, problems = [];
  for (const f of files) {
    try {
      const r = await fetch("/api/drop/upload?path=" + encodeURIComponent(d.value.path) + "&name=" + encodeURIComponent(f.name), { method: "POST", body: f });
      const j = await r.json();
      if (r.status === 401) { window.dispatchEvent(new Event("awa-locked")); throw new Error("The app is locked. Enter your PIN."); }
      if (!r.ok) throw new Error(f.name + ": " + (j.error || r.statusText));
      n++;
    } catch (e) { problems.push(e.message); }
  }
  if (n) msg.value = n + (n === 1 ? " file" : " files") + " uploaded.";
  busy.value = false; await go(d.value.path);
  err.value = problems.join(" ");     // (shown after the list reloads, which clears old errors)
}
const onPick = e => { const fs = [...e.target.files]; e.target.value = ""; if (fs.length) send(fs); };
const onDrop = e => { over.value = false; const fs = [...(e.dataTransfer.files || [])]; if (fs.length) send(fs); };

async function act(path, body, ok) {
  err.value = ""; msg.value = "";
  let problem = "";
  try { await api(path, body); msg.value = ok || ""; } catch (e) { problem = e.message; }
  await go(d.value.path);
  err.value = problem;
}
const newFolder = async () => { const n = await askText("Name of the new folder"); if (n && n.trim()) act("/api/drop/mkdir", { path: d.value.path, name: n.trim() }); };
const rename = async x => { const n = await askText("New name", x.name); if (n && n.trim() && n !== x.name) act("/api/drop/rename", { path: x.path, name: n.trim() }); };
const remove = async x => { if (await ask("Move “" + x.name + "” to the trash folder?\n(It is not erased: it stays in .trash inside the drop folder.)")) act("/api/drop/delete", { path: x.path }, "Moved to the trash folder."); };
async function startMove(x) { moving.value = x; try { picker.value = await api("/api/drop/list?path="); } catch (e) { err.value = e.message; moving.value = null; } }
async function pickGo(p) { picker.value = await api("/api/drop/list?path=" + encodeURIComponent(p)); }
async function moveHere() { const x = moving.value, to = picker.value.path; moving.value = null; picker.value = null; await act("/api/drop/move", { path: x.path, to }, "Moved."); }
const cancelMove = () => { moving.value = null; picker.value = null; };
const download = x => { const a = document.createElement("a"); a.href = "/api/drop/download?path=" + encodeURIComponent(x.path); a.download = x.name; document.body.appendChild(a); a.click(); a.remove(); };
const fileMenu = x => [{ label: "Download", run: () => download(x) }, { label: "Rename", run: () => rename(x) }, { label: "Move", run: () => startMove(x) }, { label: "Delete", danger: true, run: () => remove(x) }];
const dirMenu = x => [{ label: "Rename", run: () => rename(x) }, { label: "Move", run: () => startMove(x) }, { label: "Delete", danger: true, run: () => remove(x) }];
const isAudio = n => /\.(webm|ogg|m4a|aac|mp3|wav|flac|mp4|opus|mka|wma)$/i.test(n);      // tapping a recording downloads it, to play on the device
const kb = n => n >= 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB";
const dt = t => new Date(t * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
const crumbs = () => { const parts = (d.value.path || "").split("/").filter(Boolean); return parts.map((p, i) => ({ name: p, path: parts.slice(0, i + 1).join("/") })); };
</script>

<template>
  <div class="files" @dragover.prevent="over = true" @dragleave.self="over = false" @drop.prevent="onDrop">
    <div v-if="over" class="dropzone"><div>Drop to upload into this folder</div></div>
    <div class="meta" style="margin:0 0 8px">Your folders on the laptop. Your newest files and chat uploads are listed below them.</div>
    <template v-if="d">
      <div class="crumbs">
        <button class="mini" @click="go('')">Files</button>
        <template v-for="c in crumbs()" :key="c.path"><span class="meta" style="margin:0">/</span><button class="mini" @click="go(c.path)">{{ c.name }}</button></template>
      </div>
      <div class="flex gap-2" style="margin:8px 0">
        <label class="pri filebtn">⬆ Upload<input type="file" multiple hidden @change="onPick" /></label>
        <button @click="newFolder">＋ New folder</button>
        <button title="Record a meeting or upload a recording; it is transcribed on this laptop and the minutes can follow" @click="ui.meeting = true">🎙 Meeting</button>
      </div>
      <div v-if="busy" class="meta">Uploading…</div>
      <div v-if="msg" class="meta">✅ {{ msg }}</div>
      <div v-if="err" class="err">{{ err }}</div>

      <div v-if="d.parent !== null" class="hrow"><div class="hmain" @click="go(d.parent)"><b>⬆ Up</b></div></div>
      <div v-for="x in d.dirs" :key="x.path" class="hrow">
        <div class="hmain" @click="go(x.path)"><b>📁 {{ x.name }}</b><div class="meta">{{ x.items }} item{{ x.items === 1 ? "" : "s" }}</div></div>
        <span class="wide-only"><button class="mini" @click="rename(x)">Rename</button> <button class="mini" @click="startMove(x)">Move</button> <button class="mini" @click="remove(x)">Delete</button></span>
        <RowMenu class="narrow-only" :items="dirMenu(x)" />
      </div>
      <div v-for="x in d.files" :key="x.path" class="hrow">
        <div class="hmain" @click="isAudio(x.name) ? download(x) : app.openFile(x.abs, 'files')"><b>{{ isAudio(x.name) ? "🎧" : "📄" }} {{ x.name }}</b><div class="meta">{{ kb(x.size) }} · {{ dt(x.mtime) }}</div></div>
        <button v-if="/\.(docx|xlsx|pptx|drawio)$/i.test(x.name)" class="mini" title="Edit it in the editor (on a working copy)" @click="app.openEditor(x.abs, 'files')">✎ Edit</button>
        <span class="wide-only"><a class="mini" :href="'/api/drop/download?path=' + encodeURIComponent(x.path)" download>Download</a> <button class="mini" @click="rename(x)">Rename</button> <button class="mini" @click="startMove(x)">Move</button> <button class="mini" @click="remove(x)">Delete</button></span>
        <RowMenu class="narrow-only" :items="fileMenu(x)" />
      </div>
      <div v-if="!d.dirs.length && !d.files.length" class="empty">Nothing here yet. Upload a file, or drag files onto this screen.</div>
      <div class="meta" style="margin-top:10px;word-break:break-all">Folder on the laptop: {{ d.root }}</div>

      <template v-if="d.parent === null">
        <div v-if="libErr" class="err">{{ libErr }}</div>
        <input v-if="lib && lib.recent.length + lib.uploads.length > FIRST" v-model="find" class="find" type="search" placeholder="Find a recent file or upload…" />
        <template v-for="s in sections" :key="s.id">
          <h3 class="sec">{{ s.title }}</h3>
          <template v-if="s.id === 'recent'">
            <div v-for="x in s.rows" :key="x.path" class="hrow">
              <div class="hmain" @click="isAudio(x.name) ? download(x) : app.openFile(x.abs, 'files')"><b>{{ isAudio(x.name) ? "🎧" : "📄" }} {{ x.name }}</b><div class="meta">{{ x.folder ? x.folder.split("/").join(" › ") : "Files" }} · {{ dt(x.mtime) }}</div></div>
              <button v-if="/\.(docx|xlsx|pptx|drawio)$/i.test(x.name)" class="mini" title="Edit it in the editor (on a working copy)" @click="app.openEditor(x.abs, 'files')">✎ Edit</button>
              <a class="mini" :href="dropHref(x)" download>Download</a>
            </div>
          </template>
          <template v-else>
            <div v-for="x in s.rows" :key="x.abs" class="hrow">
              <div class="hmain" @click="app.openFile(x.abs, 'files')"><b>📎 {{ x.name }}</b><div class="meta">{{ kb(x.size) }} · {{ dt(x.mtime) }}</div></div>
              <button v-if="/\.(docx|xlsx|pptx|drawio)$/i.test(x.name)" class="mini" title="Edit it in the editor (on a working copy)" @click="app.openEditor(x.abs, 'files')">✎ Edit</button>
              <a class="mini" :href="upHref(x)" download>Download</a>
            </div>
          </template>
          <div v-if="!s.count" class="meta">{{ find ? "Nothing matches." : s.empty }}</div>
          <button v-if="s.count > s.rows.length" class="mini" @click="all[s.id] = true">Show more</button>
        </template>
      </template>
    </template>
    <div v-else-if="err" class="err">{{ err }}</div>

    <dialog v-if="moving && picker" open class="hist" style="position:fixed;inset:10% 5% auto;z-index:70">
      <b>Move “{{ moving.name }}” to…</b>
      <div class="meta" style="margin:6px 0">{{ picker.path || "Files (top)" }}</div>
      <div v-if="picker.parent !== null" class="hrow"><div class="hmain" @click="pickGo(picker.parent)"><b>⬆ Up</b></div></div>
      <div v-for="x in picker.dirs.filter(y => y.path !== moving.path)" :key="x.path" class="hrow"><div class="hmain" @click="pickGo(x.path)"><b>📁 {{ x.name }}</b></div></div>
      <div class="flex gap-2" style="margin-top:10px"><button class="pri" style="flex:1" @click="moveHere">Move here</button><button class="ghost" @click="cancelMove">Cancel</button></div>
    </dialog>
  </div>
</template>

<style scoped>
.files { position: relative; padding-bottom: 20px; }
.crumbs { display: flex; flex-wrap: wrap; gap: 4px; align-items: center; }
.filebtn { display: inline-flex; align-items: center; padding: 8px 14px; border-radius: 10px; cursor: pointer; }
.hrow { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.hrow .hmain { flex: 1; min-width: 140px; }
.sec { margin: 20px 0 6px; font-size: 1em; font-weight: 600; }
.find { width: 100%; margin-top: 16px; }
</style>
