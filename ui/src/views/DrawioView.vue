<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { registerBack } from "../lib/backnav";
import { api } from "../api";
import { ask, notify } from "../lib/dialogs";
import { useApp } from "../stores/app";
import AskPanel from "../components/AskPanel.vue";

// Edit a drawing with draw.io running on this laptop (offline). You edit a WORKING COPY; your file only changes when you press "Save to my file".
const app = useApp();
const target = app.editor;
const st = ref({ dio_healthy: null }), err = ref(""), sid = ref(""), name = ref(""), loading = ref(true);
const sync = ref({ revision: 0, saved_at: "" }), finishing = ref(false), busy = ref(false), frame = ref(null), src = ref("");
let origin = "", xml0 = "", poll = null, pendingExport = "";

const send = msg => { if (frame.value && frame.value.contentWindow) frame.value.contentWindow.postMessage(JSON.stringify(msg), origin); };

async function onMsg(e) {
  if (e.origin !== origin || typeof e.data !== "string") return;
  let ev; try { ev = JSON.parse(e.data); } catch (x) { return; }
  if (ev.event === "init") send({ action: "load", autosave: 1, xml: xml0, title: name.value });
  else if (ev.event === "save" || ev.event === "autosave") {
    try { sync.value = await api("/api/dio/save", { id: sid.value, xml: ev.xml }); if (ev.event === "save") send({ action: "status", message: "Saved", modified: false }); }
    catch (x) { notify(x.message); }
  } else if (ev.event === "export" && pendingExport) {
    const fmt = pendingExport; pendingExport = "";
    try { const r = await api("/api/dio/export", { id: sid.value, format: fmt, data: ev.data }); notify("Saved the " + fmt.toUpperCase() + " next to your drawing as “" + r.name + "”."); }
    catch (x) { notify(x.message); }
  }
}

onMounted(async () => {
  try {
    st.value = await api("/api/oo/status");
    if (!st.value.dio_healthy) { loading.value = false; return; }
    const r = await api("/api/dio/open", { path: target.path });
    sid.value = r.sid; name.value = r.name; origin = r.origin; xml0 = r.xml;
    window.addEventListener("message", onMsg);
    src.value = origin + "/?embed=1&proto=json&spin=1&offline=1&noExitBtn=1&ui=kennedy&libraries=1";
    loading.value = false;
    poll = setInterval(async () => { try { sync.value = await api("/api/oo/status?id=" + sid.value); } catch (x) { /* session ended */ } }, 3000);
  } catch (e) { err.value = e.message; loading.value = false; }
});
onBeforeUnmount(() => { clearInterval(poll); window.removeEventListener("message", onMsg); });

const unBack = registerBack(20, () => { leave(); return true; });   // Back asks before leaving the editor (your file has not changed)
onBeforeUnmount(unBack);
const askOpen = ref(false);
const saved = computed(() => sync.value.revision > 0);
function exportAs(fmt) { pendingExport = fmt; send({ action: "export", format: fmt, spin: "Exporting", scale: 2 }); }
async function leave() {
  if (sid.value && !(await ask("Leave the drawing editor without saving to your file?\nYour original file has not been changed.", { ok: "Leave" }))) return;
  if (sid.value) api("/api/oo/cancel", { id: sid.value }).catch(() => {});
  app.leaveEditor();
}
async function finish(mode) {
  busy.value = true;
  try {
    const r = await api("/api/oo/finish", { id: sid.value, mode });
    sid.value = "";
    notify(r.mode === "overwrite" ? "Your drawing “" + r.name + "” was replaced with the edited version. The previous version is kept in a hidden .awa-versions folder next to it." : "Saved a new copy: “" + r.name + "”. The original was not touched.");
    app.leaveEditor();
  } catch (e) { notify(e.message); }
  busy.value = false;
}
</script>

<template>
  <div class="edwrap">
    <div class="edbar">
      <button class="ghost" @click="leave">← Back</button>
      <b class="flex-1" style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ name || "Drawing" }}</b>
      <span class="meta" style="margin:0">{{ saved ? "Saved in the editor at " + sync.saved_at : "Edit; it saves itself as you go" }}</span>
      <button class="mini" :disabled="!sid" title="Save a PNG picture next to the drawing" @click="exportAs('png')">PNG</button>
      <button class="mini" :disabled="!sid" title="Save an SVG picture next to the drawing" @click="exportAs('svg')">SVG</button>
      <button class="mini" :disabled="!sid" title="Ask Nox about this drawing while you edit" @click="askOpen = !askOpen">💬 Ask Nox</button>
      <button class="pri" :disabled="!saved || busy" :title="saved ? '' : 'Make a change (or press Ctrl+S in the editor) first'" @click="finishing = !finishing">Save to my file…</button>
    </div>
    <div v-if="finishing" class="topic" style="padding:10px 12px;margin:6px 0">
      <div class="meta" style="margin-bottom:6px">Where should the edited drawing go? (Your original has not been changed so far.)</div>
      <div class="flex gap-2 flex-wrap">
        <button class="pri" :disabled="busy" @click="finish('copy')">Save as a new copy beside it</button>
        <button :disabled="busy" @click="finish('overwrite')">Replace the original (old version kept)</button>
        <button class="ghost" @click="finishing = false">Cancel</button>
      </div>
    </div>
    <div v-if="loading" class="empty">Opening the drawing editor…</div>
    <div v-else-if="err" class="err">{{ err }}</div>
    <div v-else-if="!st.dio_healthy" class="topic" style="padding:12px 14px">
      <b>The drawing editor isn't running.</b>
      <div class="meta" style="margin-top:6px">It runs on this laptop in Docker. Start Docker Desktop on the laptop, wait a minute, then try again. Your file has not been changed.</div>
    </div>
    <div v-else class="edmain" :class="{ withask: askOpen }">
      <div class="edhold"><iframe ref="frame" :src="src" title="draw.io" allow="clipboard-write"></iframe></div>
      <AskPanel v-if="askOpen" class="edask" :sid="sid" kind="drawing" @close="askOpen = false" />
    </div>
  </div>
</template>

<style scoped>
.edwrap { display: flex; flex-direction: column; height: calc(100dvh - 130px); min-height: 420px; }
.edbar { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin-bottom: 6px; }
.edhold { flex: 1; min-height: 0; border: 1px solid var(--line); border-radius: 8px; overflow: hidden; background: #fff; }
.edhold iframe { width: 100%; height: 100%; border: 0; }
</style>
