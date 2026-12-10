<script setup>
import { ask, askText } from "../lib/dialogs";
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { registerBack } from "../lib/backnav";
import RowMenu from "../components/RowMenu.vue";
import { api } from "../api";
import { useApp } from "../stores/app";
import { useUi } from "../stores/ui";
import { remember } from "../lib/viewcache";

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
}
onMounted(() => { go(""); loadLib(); });

// The search box looks through every file in every folder; below the folders the newest ones are listed.
const lib = ref(null), libErr = ref(""), find = ref(""), more = ref(false);
const FIRST = 6, MORE = 30;
async function loadLib() { libErr.value = ""; try { lib.value = await api("/api/files/library"); } catch (e) { libErr.value = e.message; } }
const searching = computed(() => !!find.value.trim());
const found = computed(() => {
  const words = find.value.trim().toLowerCase().split(/\s+/);
  return (lib.value ? lib.value.recent : []).filter(x => words.every(w => (x.name + " " + x.folder).toLowerCase().includes(w)));
});
const recent = computed(() => (lib.value ? lib.value.recent : []).slice(0, more.value ? MORE : FIRST));
function openFolder(path) { find.value = ""; go(path); window.scrollTo(0, 0); }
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
  busy.value = false; await go(d.value.path); loadLib();
  err.value = problems.join(" ");     // (shown after the list reloads, which clears old errors)
}
const onPick = e => { const fs = [...e.target.files]; e.target.value = ""; if (fs.length) send(fs); };
const onDrop = e => { over.value = false; const fs = [...(e.dataTransfer.files || [])]; if (fs.length) send(fs); };

async function act(path, body, ok) {
  err.value = ""; msg.value = "";
  let problem = "";
  try { await api(path, body); msg.value = ok || ""; } catch (e) { problem = e.message; }
  await go(d.value.path);
  loadLib();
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
const editItem = x => editable(x) ? [{ label: "Edit", run: () => app.openEditor(x.abs, "files") }] : [];
const fileMenu = x => [...editItem(x), { label: "Download", run: () => download(x) }, { label: "Rename", run: () => rename(x) }, { label: "Move", run: () => startMove(x) }, { label: "Delete", danger: true, run: () => remove(x) }];
const dirMenu = x => [{ label: "Rename", run: () => rename(x) }, { label: "Move", run: () => startMove(x) }, { label: "Delete", danger: true, run: () => remove(x) }];
const foundMenu = x => [...editItem(x), { label: "Download", run: () => download(x) }, { label: "Open its folder", run: () => openFolder(x.folder) }];
const open = x => isAudio(x.name) ? app.openRecording(x.abs, "files", () => download(x)) : app.openFile(x.abs, "files");
const editable = x => /\.(docx|xlsx|pptx|drawio)$/i.test(x.name);
const icon = n => isAudio(n) ? "🎧" : /\.(png|jpe?g|webp|bmp|tiff?)$/i.test(n) ? "🖼" : /\.xlsx$/i.test(n) ? "📊" : /\.pptx$/i.test(n) ? "📽" : "📄";
const where = x => x.folder ? x.folder.split("/").join(" › ") : "Files";
const isAudio = n => /\.(webm|ogg|m4a|aac|mp3|wav|flac|mp4|opus|mka|wma)$/i.test(n);      // a meeting's recording opens the meeting; any other downloads
const kb = n => n >= 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB";
const dt = t => new Date(t * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
const crumbs = () => { const parts = (d.value.path || "").split("/").filter(Boolean); return parts.map((p, i) => ({ name: p, path: parts.slice(0, i + 1).join("/") })); };
</script>

<template>
  <div class="files" @dragover.prevent="over = true" @dragleave.self="over = false" @drop.prevent="onDrop">
    <div v-if="over" class="dropzone"><div>Drop to upload into this folder</div></div>
    <template v-if="d">
      <input v-model="find" class="find" type="search" placeholder="🔍 Search all files" aria-label="Search all files" />

      <template v-if="searching">
        <h3 class="sec">Search results</h3>
        <div v-if="found.length" class="list">
          <div v-for="x in found" :key="x.path" class="row">
            <span class="ico">{{ icon(x.name) }}</span>
            <div class="hmain" @click="open(x)"><b>{{ x.name }}</b><div class="meta">{{ where(x) }} · {{ dt(x.mtime) }}</div></div>
            <button v-if="editable(x)" class="mini wide-only" title="Edit it in the editor (on a working copy)" @click="app.openEditor(x.abs, 'files')">✎ Edit</button>
            <RowMenu :items="foundMenu(x)" />
          </div>
        </div>
        <div v-else class="empty">No file matches “{{ find.trim() }}”.</div>
      </template>

      <template v-else>
        <div class="bar3">
          <label class="act main">⬆ Upload<input type="file" multiple hidden @change="onPick" /></label>
          <button class="act" @click="newFolder">＋ New folder</button>
          <button class="act" title="Record a meeting or upload a recording; it is transcribed on this laptop and the minutes can follow" @click="ui.meeting = true">🎙 Meeting</button>
        </div>
        <div v-if="busy" class="meta">Uploading…</div>
        <div v-if="msg" class="meta">✅ {{ msg }}</div>
        <div v-if="err" class="err">{{ err }}</div>

        <div v-if="d.parent !== null" class="crumbs">
          <button class="mini" @click="go(d.parent)">← Back</button>
          <button class="crumb" @click="go('')">Files</button>
          <template v-for="c in crumbs()" :key="c.path"><span class="sep">›</span><button class="crumb" @click="go(c.path)">{{ c.name }}</button></template>
        </div>
        <h3 v-else class="sec">Folders</h3>

        <div v-if="d.dirs.length || d.files.length" class="list">
          <div v-for="x in d.dirs" :key="x.path" class="row">
            <span class="ico">📁</span>
            <div class="hmain" @click="go(x.path)"><b>{{ x.name }}</b><div class="meta">{{ x.items }} item{{ x.items === 1 ? "" : "s" }}</div></div>
            <RowMenu :items="dirMenu(x)" />
          </div>
          <div v-for="x in d.files" :key="x.path" class="row">
            <span class="ico">{{ icon(x.name) }}</span>
            <div class="hmain" @click="open(x)"><b>{{ x.name }}</b><div class="meta">{{ kb(x.size) }} · {{ dt(x.mtime) }}</div></div>
            <button v-if="editable(x)" class="mini wide-only" title="Edit it in the editor (on a working copy)" @click="app.openEditor(x.abs, 'files')">✎ Edit</button>
            <RowMenu :items="fileMenu(x)" />
          </div>
        </div>
        <div v-else class="empty">Nothing here yet. Upload a file, or drag files onto this screen.</div>

        <template v-if="d.parent === null">
          <div v-if="libErr" class="err">{{ libErr }}</div>
          <h3 class="sec">Recent files</h3>
          <div v-if="recent.length" class="list">
            <div v-for="x in recent" :key="x.path" class="row">
              <span class="ico">{{ icon(x.name) }}</span>
              <div class="hmain" @click="open(x)"><b>{{ x.name }}</b><div class="meta">{{ where(x) }} · {{ dt(x.mtime) }}</div></div>
              <button v-if="editable(x)" class="mini wide-only" title="Edit it in the editor (on a working copy)" @click="app.openEditor(x.abs, 'files')">✎ Edit</button>
              <RowMenu :items="foundMenu(x)" />
            </div>
          </div>
          <div v-else-if="lib" class="empty">No files yet.</div>
          <button v-if="!more && lib && lib.recent.length > FIRST" class="mini showmore" @click="more = true">Show more</button>
          <div class="meta path">Folder on the laptop: {{ d.root }}</div>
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
.find { width: 100%; padding: 11px 14px; border-radius: 12px; background: var(--card); }
.bar3 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin: 10px 0 4px; }
.act { display: flex; align-items: center; justify-content: center; gap: 6px; min-height: 42px; padding: 8px; font: inherit; font-size: 0.875rem; white-space: nowrap;
  color: var(--ink); background: var(--card); border: 1px solid var(--line); border-radius: 10px; cursor: pointer; }
.act.main { background: var(--accent); border-color: var(--accent); color: #fff; font-weight: 600; }
.sec { margin: 18px 2px 8px; font-size: 0.8125rem; font-weight: 600; color: var(--mute); text-transform: uppercase; letter-spacing: .04em; }
.crumbs { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin: 14px 0 8px; }
.crumb { font: inherit; font-size: 0.875rem; padding: 4px 2px; border: 0; background: none; color: var(--accent); cursor: pointer; }
.sep { color: var(--mute); }
.list { background: var(--card); border: 1px solid var(--line); border-radius: 12px; }
.row { display: flex; gap: 10px; align-items: center; padding: 10px 12px; }
.row + .row { border-top: 1px solid var(--line); }
.ico { flex: none; width: 24px; text-align: center; font-size: 1.125rem; }
.row .hmain { flex: 1; min-width: 0; }
.row .hmain b { overflow-wrap: anywhere; }
.showmore { display: block; margin: 8px auto 0; }
.path { margin-top: 14px; word-break: break-all; }
</style>
