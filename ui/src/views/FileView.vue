<script setup>
import { computed, onMounted, ref } from "vue";
import { api } from "../api";
import { notify } from "../lib/dialogs";
import { useApp } from "../stores/app";
import { useChat } from "../stores/chat";
import { useUi } from "../stores/ui";

// A file from your allowed folders (opened from a chat card or a task link): read-only view plus download.
// For a PDF: select a phrase, say what it should say instead, and the change is made in the Word file the PDF came from (shown for your
// review, with a preview), then you can export a new PDF.
const app = useApp();
const chat = useChat();
const ui = useUi();
const f = ref(null), err = ref("");
onMounted(async () => {
  try { f.value = await api("/api/file?path=" + encodeURIComponent(app.docOpen.path)); } catch (e) { err.value = e.message; }
});
const download = computed(() => f.value ? "/api/file/download?path=" + encodeURIComponent(f.value.path) : "#");

const picked = ref(""), suggestion = ref(""), busy = ref(false);
function grab() {
  const t = (window.getSelection() ? window.getSelection().toString() : "").replace(/\s+/g, " ").trim();
  if (t.length >= 3) picked.value = t.slice(0, 400);
}
async function suggest() {
  const phrase = picked.value, what = suggestion.value.trim();
  if (!phrase || !what || busy.value) return;
  if (!app.chatTopic) { notify("Open a topic in Chat first, so the change has somewhere to be reviewed."); return; }
  busy.value = true;
  try {
    const found = (await api("/api/pdf/source?path=" + encodeURIComponent(f.value.path))).candidates;
    const go = async src => {
      const ok = await chat.sendChat("In the document, find the text “" + phrase + "” and change it as follows: " + what + ". Change only that wording (and anything that must follow from it).", { name: src.name, path: src.path });
      if (ok !== false) { app.docOpen = null; app.goTab("chat"); }
    };
    if (found.length) await go(found[0]);
    else {
      notify("I couldn't find the Word file this PDF was made from (a .docx with the same name in the same folder). Pick it next.");
      ui.openPicker(src => go(src));
    }
  } catch (e) { notify(e.message); }
  busy.value = false;
}
</script>

<template>
  <button class="ghost" style="margin-bottom:10px" @click="app.leaveDoc()">← {{ app.docBack === "tracker" ? "Tracker" : app.docBack === "files" ? "Files" : "Chat" }}</button>
  <div v-if="err" class="err">{{ err }}</div>
  <template v-else-if="f">
    <b style="font-size:1.125rem;word-break:break-word">{{ f.name }}</b>
    <div class="meta" style="word-break:break-all;margin:4px 0 10px">{{ f.path }}</div>
    <div v-if="f.kind === 'pdf'" class="meta" style="margin-bottom:6px">Select a phrase below to suggest a change to it.</div>
    <div class="docbody" @mouseup="f.kind === 'pdf' && grab()" @touchend="f.kind === 'pdf' && grab()">{{ f.text || "(empty)" }}</div>
    <div v-if="f.kind === 'pdf' && picked" class="topic" style="padding:10px 12px;margin:10px 0">
      <div class="meta">Selected:</div>
      <div style="font-style:italic;margin:2px 0 8px;word-break:break-word">“{{ picked }}”</div>
      <textarea v-model="suggestion" rows="2" placeholder="What should it say instead? e.g. “due by 11 December”" style="width:100%"></textarea>
      <div class="meta" style="margin:4px 0 8px">The change is made in the Word file this PDF came from, for you to review (with a preview) before anything is saved. Then you can export a new PDF. This PDF is never changed.</div>
      <div class="flex gap-2"><button class="pri" :disabled="busy || !suggestion.trim()" @click="suggest">{{ busy ? "Working…" : "Suggest this change" }}</button><button class="ghost" @click="picked = ''; suggestion = ''">Clear</button></div>
    </div>
    <div v-if="f.note" class="meta">{{ f.note }}<template v-if="f.kind === 'pdf'"> Only the first pages are shown here; ask in the chat to read the rest.</template></div>
    <div v-if="f.read_only" class="meta">PDFs and pictures can be read and asked about, not changed. Press + in the chat and choose “Upload a file or photo” to ask about it.</div>
    <div v-else class="meta">To change this file, ask in the chat: press + and choose “Upload a file or photo”.</div>
    <button v-if="/\.(docx|xlsx|pptx)$/i.test(f.name)" class="pri" style="margin:8px 8px 0 0" title="Real layout editing on a working copy of this file" @click="app.openEditor(f.path, app.docBack || 'chat')">✎ Edit in the editor</button>
    <a :href="download" class="ghost dl">⬇ Download a copy</a>
  </template>
</template>
