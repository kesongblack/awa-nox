<script setup>
import { nextTick, onMounted, ref } from "vue";
import { api } from "../api";
import { remember } from "../lib/remember";
import { toast, notify } from "../lib/dialogs";
import { useWorkspaces } from "../stores/workspace";

const wsx = useWorkspaces();
const dlg = ref(null), busy = ref(true), kind = ref("instruction"), text = ref(""), route = ref("task"), scope = ref("workspace"), err = ref("");
const close = () => { remember.open = false; };
onMounted(async () => {
  await nextTick(); if (dlg.value && !dlg.value.open) dlg.value.showModal();
  try {
    const d = (await api("/api/teach/remember/draft", { user: remember.user, reply: remember.reply, correction: remember.correction, topic: remember.topic })).draft;
    kind.value = d.kind; text.value = d.text || d.phrase || ""; route.value = d.route || "task";
    if (remember.topic) scope.value = "topic";
  } catch (e) { err.value = e.message + " You can write the rule yourself below."; }
  busy.value = false;
});
async function save(confirm = false) {
  const ws = scope.value === "everywhere" ? "*" : (wsx.current && wsx.current.id) || "current-job";
  if (scope.value === "everywhere" && kind.value !== "instruction") { err.value = "Only tone and style rules can apply everywhere."; return; }
  const e = kind.value === "instruction" ? { kind: "instruction", text: text.value, scope: { workspace: ws, ...(scope.value === "topic" && remember.topic ? { topic: remember.topic } : {}) } }
    : { kind: "route_phrase", route: route.value, phrase: text.value, scope: { workspace: ws } };
  try {
    const r = await api("/api/teach/remember/save", { entry: e, confirm });
    if (r.needs_confirm) { err.value = r.needs_confirm; confirmNeeded.value = true; return; }
    toast("Saved to Teach Nox"); close();
  } catch (x) { err.value = x.message; }
}
const confirmNeeded = ref(false);
</script>

<template>
  <dialog ref="dlg" class="hist dlghost" aria-label="Remember this" @cancel.prevent="close">
    <div style="max-width:34rem">
      <h3 style="margin-top:0">Remember this</h3>
      <div v-if="busy" class="meta">Nox is drafting a rule…</div>
      <template v-else>
        <div class="hint">Edit it, then Save. Nothing is saved until you tap Save.</div>
        <select v-model="kind" aria-label="Kind"><option value="instruction">A rule for how Nox answers</option><option value="route_phrase">Words that mean “do this as…”</option></select>
        <select v-if="kind === 'route_phrase'" v-model="route" aria-label="Route"><option value="task">Add a task</option><option value="action">Change tasks, topics or files</option></select>
        <textarea v-model="text" rows="3" style="width:100%;margin:6px 0" maxlength="300" :aria-label="kind === 'instruction' ? 'Rule' : 'Phrase'"></textarea>
        <label class="hint">Applies to
          <select v-model="scope"><option value="workspace">This workspace</option><option v-if="remember.topic" value="topic">Only the topic “{{ remember.topic }}”</option><option v-if="kind === 'instruction'" value="everywhere">Everywhere (tone and style)</option></select>
        </label>
        <div v-if="err" class="err">{{ err }}</div>
        <div style="display:flex;gap:8px;justify-content:flex-end;margin-top:8px">
          <button class="ghost" @click="close">Cancel</button>
          <button class="pri" :disabled="!text.trim()" @click="save(confirmNeeded)">{{ confirmNeeded ? "Save anyway" : "Save" }}</button>
        </div>
      </template>
    </div>
  </dialog>
</template>
