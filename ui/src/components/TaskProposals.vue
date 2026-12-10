<script setup>
import { computed, reactive, ref } from "vue";
import { api } from "../api";
import { useApp } from "../stores/app";

// Tasks Nox suggests from the conversation. Nothing is added until you tap Add: you can change the title, topic and date first.
const props = defineProps({ items: { type: Array, required: true } });
const emit = defineEmits(["done"]);
const app = useApp();
const rows = reactive(props.items.map(i => ({ ...i, on: true })));
const busy = ref(false), msg = ref(""), err = ref("");
const topics = computed(() => app.topics.map(t => t.name));
const chosen = computed(() => rows.filter(r => r.on && r.title.trim()));

async function add() {
  busy.value = true; err.value = "";
  let n = 0;
  try {
    for (const r of chosen.value) {
      const j = await api("/api/task", { topic: r.topic, task: { title: r.title.trim(), status: "todo", due: r.due || "", priority: r.priority || "", notes: r.notes || "" } });
      app.setTopics(j.topics); n++;
    }
    msg.value = "Added " + n + " task" + (n === 1 ? "" : "s") + " to the tracker.";
    emit("done", n);
  } catch (e) { err.value = e.message + (n ? " (" + n + " added before that)" : ""); }
  busy.value = false;
}
defineExpose({ add, chosen });
</script>

<template>
  <div class="props">
    <div class="meta" style="margin-bottom:4px">I can add {{ rows.length === 1 ? "this task" : "these tasks" }} to the tracker. Change anything first, then tap Add.</div>
    <div v-for="(r, i) in rows" :key="i" class="prow">
      <label class="pchk"><input v-model="r.on" type="checkbox" :disabled="!!msg" /><input v-model="r.title" class="ptitle" :disabled="!!msg" /></label>
      <div class="pmeta">
        <select v-model="r.topic" :disabled="!!msg"><option v-for="t in topics" :key="t" :value="t">{{ t }}</option></select>
        <input v-model="r.due" type="date" :disabled="!!msg" title="Due date (optional)" />
        <select v-model="r.priority" :disabled="!!msg"><option value="">no priority</option><option>high</option><option>medium</option><option>low</option></select>
      </div>
    </div>
    <div v-if="err" class="err" style="margin-top:6px">{{ err }}</div>
    <div v-if="msg" class="meta" style="margin-top:6px">✅ {{ msg }}</div>
    <div v-else class="flex gap-2" style="margin-top:8px">
      <button class="pri" :disabled="busy || !chosen.length" @click="add">Add {{ chosen.length }} to the tracker</button>
      <button class="ghost" :disabled="busy" @click="emit('done', 0)">Not now</button>
    </div>
  </div>
</template>

<style scoped>
.props { background: var(--bg); border: 1px solid var(--line); border-radius: 12px; padding: 10px; margin: 4px 0 4px 32px; }
.prow { margin-bottom: 8px; }
.pchk { display: flex; gap: 8px; align-items: center; }
.pchk input[type=checkbox] { width: 20px; height: 20px; flex: none; margin: 0; }
.ptitle { flex: 1; min-width: 0; }
.pmeta { display: flex; gap: 6px; flex-wrap: wrap; margin: 4px 0 0 28px; }
.pmeta select, .pmeta input { font-size: 0.8125rem; padding: 4px 8px; min-width: 0; }
</style>
