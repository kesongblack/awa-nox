<script setup>
import { notify, ask } from "../lib/dialogs";
import { computed, nextTick, onMounted, reactive, ref } from "vue";
import { api } from "../api";
import { useApp } from "../stores/app";

const props = defineProps({ topic: String, task: Object });
const emit = defineEmits(["close"]);
const app = useApp();
const dlg = ref(null);
const f = reactive({});
const tp = () => app.topics.concat(app.archivedTopics).find(t => t.name === props.topic) || { tasks: [] };
// Every group used in this topic, archived tasks included (a group whose tasks are all archived still exists and can be picked).
const groups = computed(() => {
  const all = [...new Set(tp().tasks.map(t => t.group).filter(Boolean))];
  if (props.task.group && !all.includes(props.task.group)) all.push(props.task.group);
  return all.sort((a, b) => a.localeCompare(b));
});
const hiddenGroups = computed(() => new Set(groups.value.filter(g => !tp().tasks.some(t => t.group === g && !t.archived))));
const NEW = "__awa_new_group__";
const groupPick = ref("");
const newGroupEl = ref(null);
function pickGroup() {
  if (groupPick.value === NEW) { f.group = ""; nextTick(() => newGroupEl.value && newGroupEl.value.focus()); }
  else f.group = groupPick.value;
}
const deps = ref([]);                    // ids of the sub-tasks that must be done first

// Sub-tasks that already wait on this one (directly or through others) can't also be its prerequisites: that would be a loop.
const loopers = computed(() => {
  const out = new Set([props.task.id]), all = tp().tasks;
  let grew = true;
  while (grew) { grew = false; for (const t of all) if (!out.has(t.id) && (t.depends || "").split(",").some(d => out.has(d))) { out.add(t.id); grew = true; } }
  return out;
});
const choices = computed(() => tp().tasks.filter(t => t.id !== props.task.id && (!t.archived || deps.value.includes(t.id))));

onMounted(() => {
  for (const k of ["title", "status", "priority", "due", "estimate", "kind", "repeat", "doc", "notes", "group"]) f[k] = props.task[k] || "";
  groupPick.value = f.group;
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
  if (!await ask("Delete this sub-task?")) return;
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
        <div style="font-size:12px;color:var(--mute)">Must be done first (this sub-task can't start or finish until these are done)</div>
        <div style="max-height:9.5em;overflow:auto;border:1px solid var(--line);border-radius:8px;padding:4px 8px;margin-top:4px">
          <label v-for="c in choices" :key="c.id" class="chk" :style="{ opacity: loopers.has(c.id) ? .45 : 1 }">
            <input v-model="deps" type="checkbox" :value="c.id" :disabled="loopers.has(c.id)" />
            <span>{{ c.title }} <span class="meta" style="display:inline">· {{ c.status }}{{ loopers.has(c.id) ? " · waits on this one" : "" }}</span></span>
          </label>
        </div>
      </div>
      <!-- A real list of every group in the topic (archived tasks' groups included). It used to be a typed box with browser suggestions, which only
           suggested names matching what was already typed, so a task already in one group never offered the others. -->
      <label>Group
        <select v-model="groupPick" @change="pickGroup">
          <option value="">— No group —</option>
          <option v-for="g in groups" :key="g" :value="g">{{ g }}{{ hiddenGroups.has(g) ? " (only archived tasks)" : "" }}</option>
          <option :value="NEW">＋ New group…</option>
        </select>
      </label>
      <label v-if="groupPick === NEW">New group name<input ref="newGroupEl" v-model="f.group" placeholder="e.g. Phase 1 (gathers sub-tasks under one heading)" maxlength="40" /></label>
      <label>Doc<input v-model="f.doc" placeholder="file name or path" /></label>
      <label>Notes<textarea v-model="f.notes" rows="2"></textarea></label>
      <div class="flex gap-2 mt-3.5">
        <button type="button" class="ghost" style="color:var(--hi)" @click="del">Delete</button>
        <span class="flex-1"></span>
        <button type="button" class="ghost" @click="dlg.close()">Cancel</button>
        <button class="pri">Save</button>
      </div>
    </form>
  </dialog>
</template>
