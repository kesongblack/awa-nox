<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref } from "vue";
import { api, runJob } from "../api";
import IconSend from "../components/IconSend.vue";
import { useApp } from "../stores/app";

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
// Leaving the app (switching away, locking the phone) closes this page, so it isn't what you see, or anyone else sees, when you come back.
const app = useApp();
const closeWhenHidden = () => { if (document.hidden) app.goTab(app.layout === "nox" ? "home" : "today"); };
onMounted(() => { document.addEventListener("visibilitychange", closeWhenHidden); load(); });
onBeforeUnmount(() => document.removeEventListener("visibilitychange", closeWhenHidden));
</script>

<template>
  <!-- Nothing here can be copied, cut or pasted. (A web app can't stop screenshots.) -->
  <div class="ventpage" @copy.prevent @cut.prevent @paste.prevent @drop.prevent @contextmenu.prevent>
    <div class="ventbadge" role="note">🔒 Stays on your laptop</div>
    <div ref="box" class="ventmsgs">
      <div v-if="!msgs.length" class="ventempty">Say what is on your mind.<br />Nox will just listen.</div>
      <div v-for="(m, i) in msgs" :key="i" class="ventmsg" :class="m.role">{{ m.content }}</div>
      <div v-if="busy" class="ventmsg assistant">…</div>
    </div>
    <div v-if="err" class="err">{{ err }}</div>
    <div class="ventinput">
      <textarea v-model="text" rows="2" placeholder="Type here" aria-label="Type here" autocomplete="off" @keydown.enter.exact.prevent="send"></textarea>
      <button class="ventsend" aria-label="Send" :disabled="busy || !text.trim()" @click="send"><IconSend /></button>
    </div>
  </div>
</template>
