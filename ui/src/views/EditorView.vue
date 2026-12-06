<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { registerBack } from "../lib/backnav";
import { api } from "../api";
import { ask, notify } from "../lib/dialogs";
import { useApp } from "../stores/app";
import AskPanel from "../components/AskPanel.vue";

// Real layout editing of a Word, Excel or PowerPoint file, in the browser, with the ONLYOFFICE editor running on this laptop.
// You edit a WORKING COPY. Your own file only changes when you press "Save to my file" (replace it, with the old version kept, or save a copy).
const app = useApp();
const target = app.editor;
const st = ref({ healthy: null }), err = ref(""), sid = ref(""), name = ref(""), loading = ref(true);
const sync = ref({ revision: 0, saved_at: "" }), finishing = ref(false), busy = ref(false);
let poll = null, editorObj = null;

function loadScript(src) {
  return new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = src; s.onload = resolve; s.onerror = () => reject(new Error("The editor's files couldn't be loaded from " + new URL(src).origin + "."));
    document.head.appendChild(s);
  });
}

onMounted(async () => {
  try {
    st.value = await api("/api/oo/status");
    if (!st.value.configured || !st.value.healthy) { loading.value = false; return; }
    const phone = matchMedia("(max-width: 700px)").matches || matchMedia("(pointer: coarse)").matches;
    const r = await api("/api/oo/open", { path: target.path, mobile: phone });
    sid.value = r.sid; name.value = r.name;
    if (!window.DocsAPI) await loadScript(r.origin + "/web-apps/apps/api/documents/api.js");
    loading.value = false;
    await new Promise(res => setTimeout(res, 0));
    editorObj = new window.DocsAPI.DocEditor("oo-holder", { ...r.config, width: "100%", height: "100%" });
    poll = setInterval(async () => { try { sync.value = await api("/api/oo/status?id=" + sid.value); } catch (e) { /* session ended */ } }, 3000);
  } catch (e) { err.value = e.message; loading.value = false; }
});
onBeforeUnmount(() => { clearInterval(poll); try { if (editorObj && editorObj.destroyEditor) editorObj.destroyEditor(); } catch (e) { /* closing */ } });

const unBack = registerBack(20, () => { leave(); return true; });   // Back asks before leaving the editor (your file has not changed)
onBeforeUnmount(unBack);
const askOpen = ref(false);
const saved = computed(() => sync.value.revision > 0);
async function leave() {
  if (sid.value && !(await ask("Leave the editor without saving to your file?\nYour original file has not been changed.", { ok: "Leave" }))) return;
  if (sid.value) api("/api/oo/cancel", { id: sid.value }).catch(() => {});
  app.leaveEditor();
}
async function finish(mode) {
  busy.value = true;
  try {
    const r = await api("/api/oo/finish", { id: sid.value, mode });
    sid.value = "";
    notify(r.mode === "overwrite" ? "Your file “" + r.name + "” was replaced with the edited version. The previous version is kept in a hidden .awa-versions folder next to it." : "Saved a new copy: “" + r.name + "”. The original was not touched.");
    app.leaveEditor();
  } catch (e) { notify(e.message); }
  busy.value = false;
}
</script>

<template>
  <div class="edwrap">
    <div class="edbar">
      <button class="ghost" @click="leave">← Back</button>
      <b class="flex-1" style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ name || "Editor" }}</b>
      <span class="meta" style="margin:0">{{ saved ? "Saved in the editor at " + sync.saved_at : "Edit, then press the editor's Save (Ctrl+S)" }}</span>
      <button class="mini" :disabled="!sid" title="Ask Nox about this document while you edit" @click="askOpen = !askOpen">💬 Ask Nox</button>
      <button class="pri" :disabled="!saved || busy" :title="saved ? '' : 'Press Save inside the editor first'" @click="finishing = !finishing">Save to my file…</button>
    </div>
    <div v-if="finishing" class="topic" style="padding:10px 12px;margin:6px 0">
      <div class="meta" style="margin-bottom:6px">Where should the edited version go? (Your original has not been changed so far.)</div>
      <div class="flex gap-2 flex-wrap">
        <button class="pri" :disabled="busy" @click="finish('copy')">Save as a new copy beside it</button>
        <button :disabled="busy" @click="finish('overwrite')">Replace the original (old version kept)</button>
        <button class="ghost" @click="finishing = false">Cancel</button>
      </div>
    </div>
    <div v-if="loading" class="empty">Opening the editor…</div>
    <div v-else-if="err" class="err">{{ err }}</div>
    <div v-else-if="!st.configured || !st.healthy" class="topic" style="padding:12px 14px">
      <b>The editor isn't running.</b>
      <div class="meta" style="margin-top:6px">It runs on this laptop in Docker. Start Docker Desktop on the laptop (it can start with Windows), wait a minute, then try again. Your file has not been changed.</div>
    </div>
    <div v-else class="edmain" :class="{ withask: askOpen }">
      <div class="edhold"><div id="oo-holder"></div></div>
      <AskPanel v-if="askOpen" class="edask" :sid="sid" kind="document" @close="askOpen = false" />
    </div>
  </div>
</template>

<style scoped>
.edwrap { display: flex; flex-direction: column; height: calc(100dvh - 130px); min-height: 420px; }
.edbar { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin-bottom: 6px; }
.edhold { flex: 1; min-height: 0; border: 1px solid var(--line); border-radius: 8px; overflow: hidden; background: #fff; }
.edhold :deep(iframe), .edhold > div { width: 100%; height: 100%; }
</style>
