<script setup>
import { nextTick, ref } from "vue";
import { runJob } from "../api";
import { notify } from "../lib/dialogs";
import { useApp } from "../stores/app";

// A small chat beside the editor: ask Nox about the document you are editing (answered on this laptop by the local model, from the text as last saved).
// To ask about one passage: select it in the editor, copy it (Ctrl+C), then tap "Paste selection".
const props = defineProps({ sid: { type: String, default: "" }, kind: { type: String, default: "document" } });
const emit = defineEmits(["close"]);
const app = useApp();
const msgs = ref([]), q = ref(""), selection = ref(""), busy = ref(false), box = ref(null);

async function pasteSel() {
  try {
    const t = ((await navigator.clipboard.readText()) || "").replace(/\s+/g, " ").trim();
    if (!t) { notify("Nothing is copied yet. Select the passage in the editor, copy it (Ctrl+C or the Copy button), then tap Paste selection again."); return; }
    selection.value = t.slice(0, 2000);
  } catch (e) { notify("I couldn't read what you copied. Allow clipboard access for this page when asked, or type the passage into the box below."); }
}
async function ask() {
  const text = q.value.trim();
  if (!text || busy.value || !props.sid) return;
  const history = msgs.value.filter(m => !m.error).map(m => ({ role: m.role, content: m.content }));
  msgs.value.push({ role: "user", content: (selection.value ? "“" + selection.value.slice(0, 160) + (selection.value.length > 160 ? "…" : "") + "”\n" : "") + text });
  const sel = selection.value;
  q.value = ""; busy.value = true;
  const slot = { role: "assistant", content: "…", pending: true };
  msgs.value.push(slot); scrollDown();
  try {
    await app.ensureModels();
    const r = await runJob("/api/oo/ask", { id: props.sid, question: text, selection: sel, history, model: app.model });
    slot.content = r.text || "(no answer)"; slot.pending = false;
  } catch (e) { slot.content = e.message; slot.error = true; slot.pending = false; }
  busy.value = false; scrollDown();
}
const scrollDown = () => nextTick(() => { if (box.value) box.value.scrollTop = box.value.scrollHeight; });
const onKey = e => { if (e.key === "Enter" && !e.shiftKey && !matchMedia("(pointer: coarse)").matches) { e.preventDefault(); ask(); } };
</script>

<template>
  <aside class="askp" aria-label="Ask Nox about this document">
    <div class="askh"><b>Ask Nox</b><span class="meta" style="margin:0;flex:1">about this {{ props.kind }} · local only</span><button class="mini" aria-label="Close" @click="emit('close')">✕</button></div>
    <div ref="box" class="askm">
      <div v-if="!msgs.length" class="meta">Ask about this {{ props.kind }} while you edit, for example “Summarise it”, “Is the date consistent?” or “Suggest better wording”. Nox reads it as it was last saved in the editor.</div>
      <div v-for="(m, i) in msgs" :key="i" class="msg" :class="[m.role, { pending: m.pending, err: m.error }]" style="white-space:pre-wrap;max-width:100%">{{ m.content }}</div>
    </div>
    <div v-if="selection" class="asksel"><span class="meta" style="margin:0">About this passage:</span> “{{ selection.slice(0, 140) }}{{ selection.length > 140 ? "…" : "" }}” <button class="mini" @click="selection = ''">✕</button></div>
    <div class="askin">
      <button class="mini" title="Select a passage in the editor, copy it, then tap here" @click="pasteSel">📋 Paste selection</button>
      <textarea v-model="q" rows="2" :placeholder="'Ask about this ' + props.kind + '…'" @keydown="onKey"></textarea>
      <button class="pri" :disabled="busy || !q.trim() || !props.sid" @click="ask">Ask</button>
    </div>
  </aside>
</template>

<style scoped>
.askp { display: flex; flex-direction: column; min-height: 0; background: var(--card); border: 1px solid var(--line); border-radius: 12px; overflow: hidden; }
.askh { display: flex; align-items: center; gap: 8px; padding: 8px 10px; border-bottom: 1px solid var(--line); }
.askm { flex: 1; min-height: 0; overflow-y: auto; padding: 8px; display: flex; flex-direction: column; gap: 8px; }
.asksel { padding: 6px 10px; border-top: 1px solid var(--line); font-size: 0.8125rem; display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.askin { display: flex; flex-direction: column; gap: 6px; padding: 8px; border-top: 1px solid var(--line); }
.askin textarea { width: 100%; resize: none; }
</style>
