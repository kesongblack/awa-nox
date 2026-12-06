<script setup>
import { computed, onMounted, ref, watch } from "vue";
import { api } from "../api";
import { useApp } from "../stores/app";
import { useChat } from "../stores/chat";

// One box to find a word or phrase in your tasks, documents (meeting transcripts, minutes and reports included) and chats.
const app = useApp();
const chat = useChat();
const q = ref(app.searchQ), res = ref(null), busy = ref(false), err = ref(""), box = ref(null);
let timer = null, seq = 0;

onMounted(() => { if (box.value) box.value.focus(); if (q.value.trim()) go(); });
watch(q, v => { app.searchQ = v; clearTimeout(timer); timer = setTimeout(go, 300); });

async function go() {
  const my = ++seq, text = q.value.trim();
  if (text.length < 2) { res.value = null; err.value = ""; return; }
  busy.value = true;
  try { const r = await api("/api/search?q=" + encodeURIComponent(text)); if (my === seq) { res.value = r; err.value = ""; } }
  catch (e) { if (my === seq) err.value = e.message; }
  if (my === seq) busy.value = false;
}

const groups = computed(() => {
  const r = (res.value && res.value.results) || [];
  return [["task", "Tasks"], ["doc", "Documents"], ["chat", "Chats"]].map(([k, t]) => ({ k, title: t, items: r.filter(x => x.kind === k) })).filter(g => g.items.length);
});

// Highlights the typed words inside a snippet (safe: text is split, never injected as HTML).
function parts(text) {
  const ws = ((res.value && res.value.words) || []).filter(w => w.length > 0).map(w => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  if (!ws.length) return [{ t: text }];
  return String(text).split(new RegExp("(" + ws.join("|") + ")", "i")).filter(Boolean).map(t => ({ t, hit: ws.some(w => new RegExp("^" + w + "$", "i").test(t)) }));
}

function open(x) {
  if (x.kind === "doc") app.openDocFromTask(x.topic, x.name, "search");
  else if (x.kind === "chat") { app.chatTopic = x.topic; chat.conv[x.topic] = x.conv; app.goTab("chat"); }
  else { app.open[x.topic] = true; app.goTab("tracker"); }
}
const icon = x => x.kind === "task" ? "☑" : x.kind === "chat" ? "💬" : x.meeting ? "🎙" : "📄";
</script>

<template>
  <input ref="box" v-model="q" type="search" enterkeyhint="search" placeholder="Search tasks, documents, meetings and chats…" style="width:100%;margin-bottom:10px" />
  <div v-if="err" class="err">{{ err }}</div>
  <div v-else-if="q.trim().length < 2" class="meta">Type a word or phrase. Every word you type must appear, in any order. This searches only your own data on this laptop.</div>
  <div v-else-if="busy && !res" class="empty">Searching…</div>
  <div v-else-if="res && !res.results.length" class="empty">Nothing found for “{{ q.trim() }}”.</div>
  <template v-else-if="res">
    <div class="meta" style="margin-bottom:6px">{{ res.total }} match{{ res.total === 1 ? "" : "es" }}<template v-if="res.total > res.results.length"> (showing the best {{ res.results.length }})</template></div>
    <div v-for="g in groups" :key="g.k" class="topic" style="margin-bottom:10px">
      <div style="padding:10px 14px 2px;font-weight:600">{{ g.title }} <span class="sub" style="font-weight:400">({{ g.items.length }})</span></div>
      <button v-for="(x, i) in g.items" :key="g.k + i" class="hit" @click="open(x)">
        <div><span>{{ icon(x) }}</span> <b>{{ x.title }}</b> <span class="sub">· {{ x.topic }}<template v-if="x.archived"> (archived)</template><template v-if="x.when"> · {{ x.when }}</template></span></div>
        <div class="snip"><template v-for="(p, j) in parts(x.snippet)" :key="j"><mark v-if="p.hit">{{ p.t }}</mark><template v-else>{{ p.t }}</template></template></div>
      </button>
    </div>
  </template>
</template>
