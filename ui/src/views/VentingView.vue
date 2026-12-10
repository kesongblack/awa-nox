<script setup>
import { nextTick, onMounted, ref } from "vue";
import { api, runJob } from "../api";

// Venting: say how work is going. Always the local model, its own history, the same in every workspace. Nothing here becomes a task or a report,
// and nothing else in the app reads it.
const msgs = ref([]), text = ref(""), busy = ref(false), err = ref(""), box = ref(null);
const scroll = () => nextTick(() => { if (box.value) box.value.scrollTop = box.value.scrollHeight; });
async function load() { try { msgs.value = (await api("/api/venting/history")).messages; err.value = ""; scroll(); } catch (e) { err.value = e.message; } }
async function send() {
  const t = text.value.trim();
  if (!t || busy.value) return;
  busy.value = true; err.value = ""; text.value = "";
  msgs.value.push({ role: "user", content: t });
  scroll();
  try { const r = await runJob("/api/venting", { text: t }); msgs.value.push({ role: "assistant", content: r }); }
  catch (e) { err.value = e.message; }
  finally { busy.value = false; scroll(); }
}
onMounted(load);
</script>

<template>
  <div class="ventpage">
    <div class="ventbadge" role="note">🔒 Local only. This never leaves this device, and nothing else in Nox can read it.</div>
    <div ref="box" class="ventmsgs">
      <div v-if="!msgs.length" class="meta" style="margin:14px">Say what is on your mind. Nox will just listen.</div>
      <div v-for="(m, i) in msgs" :key="i" class="ventmsg" :class="m.role">{{ m.content }}</div>
      <div v-if="busy" class="meta" style="margin:8px 14px">…</div>
    </div>
    <div v-if="err" class="err">{{ err }}</div>
    <div class="ventinput">
      <textarea v-model="text" rows="2" placeholder="Type here" aria-label="Type here" @keydown.enter.exact.prevent="send"></textarea>
      <button class="pri" :disabled="busy || !text.trim()" @click="send">Send</button>
    </div>
  </div>
</template>
