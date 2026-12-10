<script setup>
import { notify, ask } from "../lib/dialogs";
import { computed, onMounted, reactive, ref } from "vue";
import { api } from "../api";
import { useApp } from "../stores/app";

const props = defineProps({ topic: String, task: Object });
const emit = defineEmits(["close"]);
const app = useApp();
const dlg = ref(null);
const f = reactive({});
const tp = () => app.topics.concat(app.archivedTopics).find(t => t.name === props.topic) || { tasks: [] };
const deps = ref([]);                    // ids of the tasks that must be done first

// Tasks that already wait on this one (directly or through others) can't also be its prerequisites: that would be a loop.
const loopers = computed(() => {
  const out = new Set([props.task.id]), all = tp().tasks;
  let grew = true;
  while (grew) { grew = false; for (const t of all) if (!out.has(t.id) && (t.depends || "").split(",").some(d => out.has(d))) { out.add(t.id); grew = true; } }
  return out;
});
const choices = computed(() => tp().tasks.filter(t => t.id !== props.task.id && (!t.archived || deps.value.includes(t.id))));

onMounted(() => {
  for (const k of ["title", "status", "priority", "due", "estimate", "kind", "repeat", "doc", "notes", "label"]) f[k] = props.task[k] || "";
  deps.value = (props.task.depends || "").split(",").filter(Boolean);
  dlg.value.showModal();
});

const onKey = e => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); save(); } };   // Ctrl+Enter saves from anywhere in the form
async function save() {
  try {
    const j = await api("/api/task", { topic: props.topic, task: { ...props.task, ...f, depends: deps.value.join(",") } });
    app.setTopics(j.topics);
    emit("close");
  } catch (e) { notify(e.message); }       // for example "can't be started yet: finish … first"
}
async function del() {
  if (!await ask("Delete this task?")) return;
  await app.runTopics(() => api("/api/task/delete", { topic: props.topic, id: props.task.id }));
  emit("close");
}
</script>

<template>
  <dialog ref="dlg" @close="emit('close')" @cancel="emit('close')">
    <form @submit.prevent="save" @keydown="onKey">
      <b>Task</b>
      <label>Title<input v-model="f.title" required /></label>
      <div class="row2">
        <label>Status<select v-model="f.status"><option v-for="s in app.status" :key="s" :value="s">{{ s || "—" }}</option></select></label>
        <label>Priority<select v-model="f.priority"><option v-for="p in app.priority" :key="p" :value="p">{{ p || "—" }}</option></select></label>
      </div>
      <div class="row2">
        <label>Due<input v-model="f.due" type="date" /></label>
        <label>Estimate<input v-model="f.estimate" placeholder="e.g. 2 h" /></label>
      </div>
      <div class="row2">
        <label>Kind<select v-model="f.kind"><option v-for="k in app.kind" :key="k" :value="k">{{ k || "—" }}</option></select></label>
        <label>Repeat
          <select v-model="f.repeat"><option value="">none</option><option>daily</option><option>weekly</option><option>monthly</option></select>
        </label>
      </div>
      <div v-if="choices.length" style="margin:8px 0 4px">
        <div style="font-size:0.75rem;color:var(--mute)">Must be done first (this task can't start or finish until these are done)</div>
        <div style="max-height:9.5em;overflow:auto;border:1px solid var(--line);border-radius:8px;padding:4px 8px;margin-top:4px">
          <label v-for="c in choices" :key="c.id" class="chk" :style="{ opacity: loopers.has(c.id) ? .45 : 1 }">
            <input v-model="deps" type="checkbox" :value="c.id" :disabled="loopers.has(c.id)" />
            <span>{{ c.title }} <span class="meta" style="display:inline">· {{ c.status }}{{ loopers.has(c.id) ? " · waits on this one" : "" }}</span></span>
          </label>
        </div>
      </div>
      <label>Doc<input v-model="f.doc" placeholder="file name or path" /></label>
      <label>Notes<textarea v-model="f.notes" rows="2"></textarea></label>
      <label class="chk" style="margin-top:10px">
        <input type="checkbox" :checked="f.label === 'local-only'" @change="f.label = $event.target.checked ? 'local-only' : ''" />
        <span>🔒 Local-only: never send this task to Claude</span>
      </label>
      <div class="flex gap-2 mt-3.5">
        <button type="button" class="ghost" style="color:var(--hi)" @click="del">Delete</button>
        <span class="flex-1"></span>
        <button type="button" class="ghost" @click="dlg.close()">Cancel</button>
        <button class="pri">Save</button>
      </div>
    </form>
  </dialog>
</template>
