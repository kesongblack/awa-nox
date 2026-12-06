<script setup>
import { ask } from "../lib/dialogs";
import { computed, ref } from "vue";
import { api } from "../api";
import { isPathLike } from "../lib/diff";
import { useApp } from "../stores/app";
import { useChat } from "../stores/chat";
import { clearDrag, drag } from "../lib/dragstate";
import RowMenu from "./RowMenu.vue";

const props = defineProps({ tp: Object, t: Object, movable: Boolean, showGroup: Boolean });   // showGroup: the row isn't under its group heading (Today, archived list)
const emit = defineEmits(["edit", "move", "drop"]);

// Prerequisites: what this sub-task waits on, and what still blocks it.
const needs = computed(() => (props.t.depends || "").split(",").filter(Boolean).map(id => props.tp.tasks.find(x => x.id === id)).filter(Boolean));
const blockers = computed(() => needs.value.filter(x => x.status !== "done" && !x.archived));
const blocked = computed(() => blockers.value.length > 0 && props.t.status !== "done");
const waitingOn = computed(() => props.tp.tasks.filter(x => (x.depends || "").split(",").includes(props.t.id) && x.status !== "done" && !x.archived));

// Dragging (mouse): the row you hold goes translucent and lifts, and the row under the pointer shows a line where it would land.
// Phones use the up and down buttons, and the list slides to the new order.
const rowEl = ref(null);
function dragStart(e) {
  e.dataTransfer.setData("text/plain", props.t.id); e.dataTransfer.effectAllowed = "move";
  if (rowEl.value) e.dataTransfer.setDragImage(rowEl.value, 24, 20);
  setTimeout(() => { drag.id = props.t.id; }, 0);     // (after the browser has taken its picture of the row)
}
function dragOver(e) {
  if (!props.movable || !drag.id || drag.id === props.t.id) return;
  const r = rowEl.value.getBoundingClientRect();
  drag.over = props.t.id; drag.pos = e.clientY < r.top + r.height / 2 ? "above" : "below";
}
function onDrop(e) {
  const id = e.dataTransfer.getData("text/plain"), pos = drag.pos || "above";
  clearDrag();
  if (id && id !== props.t.id) emit("drop", id, pos);
}
const app = useApp();
const chat = useChat();

const setStatus = s => app.runTopics(() => api("/api/task", { topic: props.tp.name, task: { ...props.t, status: s } }));
// Something unfinished waits on this one: it can't be archived or deleted until that work is done (the laptop enforces this too).
const lockedBy = computed(() => props.t.status === "done" ? [] : waitingOn.value);
const lockWhy = computed(() => lockedBy.value.length ? "Can't, because " + lockedBy.value.map(x => x.title).join(", ") + " still waits on it" : "");
const archive = on => app.runTopics(() => api("/api/task", { topic: props.tp.name, task: { ...props.t, archived: on ? "1" : "" } }));
const toggle = e => app.runTopics(() => api("/api/task", { topic: props.tp.name, task: { ...props.t, status: e.target.checked ? "done" : "todo" } }));
const del = async () => {
  if (!await ask('Delete "' + props.t.title + '"?')) return;
  app.runTopics(() => api("/api/task/delete", { topic: props.tp.name, id: props.t.id }));
};
// Compliance view: a task that isn't done and is past its date is overdue; within 3 days is "due soon".
const dueState = computed(() => {
  if (!props.t.due || props.t.status === "done") return "";
  const d = new Date(), today = d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
  if (props.t.due < today) return "over";
  if (props.t.due === today) return "today";
  const soon = new Date(Date.now() + 3 * 864e5);
  const lim = soon.getFullYear() + "-" + String(soon.getMonth() + 1).padStart(2, "0") + "-" + String(soon.getDate()).padStart(2, "0");
  return props.t.due <= lim ? "soon" : "";
});
// On a phone: only Status, Chat and Edit stay as buttons; the rest sit in the "⋯" menu.
const moreItems = computed(() => [
  ...(props.movable ? [{ label: "↑ Move up", run: () => emit("move", -1) }, { label: "↓ Move down", run: () => emit("move", 1) }] : []),
  props.t.archived ? { label: "↩ Restore", run: () => archive(false) } : { label: "🗃 Archive", run: () => archive(true), disabled: !!lockWhy.value, title: lockWhy.value },
  { label: "🗑 Delete", danger: true, run: del, disabled: !!lockWhy.value, title: lockWhy.value },
]);
const openDoc = () => isPathLike(props.t.doc) ? app.openFile(props.t.doc, "tracker") : app.openDocFromTask(props.tp.name, props.t.doc);
</script>

<template>
  <div ref="rowEl" class="task" :class="{ done: t.status === 'done', archived: !!t.archived, blocked, dragging: drag.id === t.id, dropabove: drag.over === t.id && drag.pos === 'above' && drag.id !== t.id, dropbelow: drag.over === t.id && drag.pos === 'below' && drag.id !== t.id }"
       @dragover.prevent="dragOver" @drop.prevent="movable && onDrop($event)">
    <span v-if="movable" class="grip" draggable="true" title="Drag to reorder" aria-hidden="true" @dragstart="dragStart" @dragend="clearDrag">⠿</span>
    <input type="checkbox" :checked="t.status === 'done'" :disabled="blocked" :title="blocked ? 'Finish ' + blockers.map(b => b.title).join(', ') + ' first' : ''" @change="toggle" />
    <div class="t">
      <b>{{ t.title }}</b>
      <div class="meta">
        <span v-if="showGroup && t.group" title="Group">▤ {{ t.group }}</span>
        <span v-if="t.priority" :class="'p-' + t.priority">{{ t.priority }}</span>
        <span v-if="t.status !== 'todo' && t.status !== 'done'">{{ t.status }}</span>
        <span v-if="t.estimate">{{ t.estimate }}</span>
        <span v-if="t.due" :class="dueState && 'due-' + (dueState === 'today' ? 'soon' : dueState)">{{ dueState === "over" ? "⚠ overdue " : dueState === "today" ? "📅 due today " : dueState === "soon" ? "⏰ due soon " : "due " }}{{ t.due }}</span>
        <span v-if="t.kind === 'compliance'">📋 compliance</span>
        <span v-if="t.repeat">↻ {{ t.repeat }}</span>
        <a v-if="t.doc" href="#" style="color:var(--accent)" @click.prevent="openDoc">📄 {{ t.doc }}</a>
      </div>
      <div v-if="needs.length" class="meta" :class="{ 'due-over': blocked }">
        <span>{{ blocked ? "🔒 waiting on" : "⛓ needed" }}:</span>
        <span v-for="n in needs" :key="n.id">{{ n.status === "done" ? "✓ " : "" }}{{ n.title }}{{ n.archived ? " (archived)" : "" }}</span>
      </div>
      <div class="acts">
        <select class="mini stsel" :value="t.status" title="Status" aria-label="Status" @change="setStatus($event.target.value)">
          <option v-for="s in app.status.filter(Boolean)" :key="s" :value="s" :disabled="blocked && (s === 'doing' || s === 'done')">{{ s }}</option>
        </select>
        <template v-if="movable">
          <button class="mini wide-only" title="Move up" aria-label="Move up" @click="emit('move', -1)">↑</button>
          <button class="mini wide-only" title="Move down" aria-label="Move down" @click="emit('move', 1)">↓</button>
        </template>
        <button class="mini" @click="chat.chatAbout(tp, t)">💬 Chat</button>
        <button class="mini" @click="$emit('edit')">✎ Edit</button>
        <button v-if="!t.archived" class="mini wide-only" :disabled="!!lockWhy" :title="lockWhy || 'Hide it without deleting'" @click="archive(true)">🗃 Archive</button>
        <button v-else class="mini wide-only" @click="archive(false)">↩ Restore</button>
        <button class="mini del wide-only" :disabled="!!lockWhy" :title="lockWhy || 'Delete'" @click="del">🗑 Delete</button>
        <RowMenu class="narrow-only" :items="moreItems" />
      </div>
    </div>
  </div>
</template>
