<script setup>
import { notify, ask, askText } from "../lib/dialogs";
import { computed, onMounted, ref } from "vue";
import { api } from "../api";
import { useChat } from "../stores/chat";
import { useUi } from "../stores/ui";

// Chat history window: all conversations of a topic, newest first.
const chat = useChat();
const ui = useUi();
const dlg = ref(null);
const topic = ui.history.topic;
const list = ref([]);

onMounted(async () => {
  dlg.value.showModal();
  list.value = (await chat.loadConvs(topic)).slice();
});
const sorted = computed(() => list.value.slice().sort((a, b) => (b.last || "").localeCompare(a.last || "")));
const when = c => c.last ? new Date(c.last).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "";
const close = () => { ui.history = null; };

function pick(c) { chat.switchConv(topic, c.id); close(); }
async function rename(c) {
  const t = await askText("Rename this chat", c.title); if (!t) return;
  try { list.value = (await api("/api/conv/rename", { topic, conv: c.id, title: t })).convs; chat.convs[topic] = list.value; } catch (e) { notify(e.message); }
}
async function del(c) {
  if (!await ask('Delete the chat "' + c.title + '"? It is moved to a trash folder on the laptop.')) return;
  try { list.value = (await api("/api/conv/delete", { topic, conv: c.id })).convs; chat.convs[topic] = list.value; chat.forget(topic, c.id); }
  catch (e) { notify(e.message); }
}
</script>

<template>
  <dialog ref="dlg" class="hist" @close="close" @cancel="close">
    <b>Chats in {{ topic }}</b>
    <div>
      <div v-for="c in sorted" :key="c.id" class="hrow" :class="{ cur: c.id === chat.curConv(topic) }">
        <div class="hmain" @click="pick(c)">
          <b>{{ c.title }}</b>
          <div class="meta">{{ [c.task_id ? "sub-task chat" : "", (c.count || 0) + " messages", when(c)].filter(Boolean).join(" · ") }}</div>
        </div>
        <template v-if="c.id !== 'general'">
          <button class="mini" title="Rename" @click="rename(c)">✎</button>
          <button class="mini del" title="Delete (kept in a trash folder)" @click="del(c)">🗑</button>
        </template>
      </div>
    </div>
    <div style="margin-top:12px;text-align:right"><button class="ghost" @click="dlg.close()">Close</button></div>
  </dialog>
</template>
