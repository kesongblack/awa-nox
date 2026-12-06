<script setup>
import { ask, askText } from "../lib/dialogs";
import { onMounted, reactive, ref } from "vue";
import { api } from "../api";
import { useApp } from "../stores/app";
import TaskRow from "../components/TaskRow.vue";
import TaskEditDialog from "../components/TaskEditDialog.vue";

const app = useApp();
const drafts = reactive({});          // text typed into each topic's "Add a sub-task" box
const newTopic = ref("");
const editing = ref(null);            // { topic, task }

const kindBy = reactive({});          // the type filter chosen inside each topic (dev / meeting / doc / compliance); it narrows the global one
const groupOpen = reactive({});       // which groups are collapsed ("topic|group" -> false)
const kindOf = tp => kindBy[tp.name] || app.fKind;
const visible = tp => tp.tasks.filter(t => !t.archived && !(app.hideDone && t.status === "done") && (!app.fStatus || t.status === app.fStatus) && (!app.fPri || t.priority === app.fPri) && (!kindOf(tp) || t.kind === kindOf(tp)));
const countKind = (tp, k) => tp.tasks.filter(t => !t.archived && (!k || t.kind === k)).length;
// Sub-tasks gathered under their group label (set in Edit). Ungrouped ones come first; groups follow in the order they first appear.
function groupsOf(tp) {
  const list = visible(tp), order = [], by = {};
  for (const t of list) { const g = t.group || ""; if (!(g in by)) { by[g] = []; order.push(g); } by[g].push(t); }
  order.sort((a, b) => (a === "" ? -1 : b === "" ? 1 : 0));
  return order.map(g => ({ name: g, tasks: by[g] }));
}
const siblings = (tp, t) => visible(tp).filter(x => (x.group || "") === (t.group || ""));
const archivedTasks = tp => tp.tasks.filter(t => t.archived);
const openCount = tp => tp.tasks.filter(t => t.status !== "done" && !t.archived).length;

const todayStr = () => { const d = new Date(); return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0"); };
const overdueCount = tp => tp.tasks.filter(t => t.status !== "done" && !t.archived && t.due && t.due < todayStr()).length;

// Rename, archive or trash a topic. Trash keeps everything until you choose "Delete forever" there.
onMounted(() => { api("/api/trash").then(j => { app.trash = j.trash; }).catch(() => {}); });
async function renameTopic(tp) {
  const n = (await askText("Rename the topic “" + tp.name + "” to:", tp.name) || "").trim();
  if (!n || n === tp.name) return;
  const wasChat = app.chatTopic === tp.name;
  await app.runTopics(() => api("/api/topic/rename", { name: tp.name, new: n }));
  if (wasChat && app.topics.some(t => t.name === n)) app.chatTopic = n;
}
const archiveTopic = async (tp, on) => (!on || await ask("Archive “" + tp.name + "”?\n\nIt disappears from Today, the Tracker list, Chat and scheduled jobs (its jobs are paused). Nothing is deleted, search still finds it, and you can restore it under “Archived” at the bottom of this screen."))
  && app.runTopics(() => api("/api/topic/archive", { name: tp.name, archived: on }));
const trashTopic = async tp => await ask("Move “" + tp.name + "” to the trash?\n\nIts " + tp.tasks.length + " task(s), chats, documents and meetings go with it. Nothing is erased: you can restore it from “Trash” at the bottom of this screen.")
  && app.runTopics(() => api("/api/topic/trash", { name: tp.name }));
const restoreTrash = t => app.runTopics(() => api("/api/trash/restore", { id: t.id }));
async function purgeTrash(t) {
  if (!await ask("Delete “" + t.name + "” FOR GOOD?\n\nIts " + t.tasks + " task(s), " + t.docs + " document(s), chats and meetings will be erased. This cannot be undone.")) return;
  if (!await ask("Last check: erase “" + t.name + "” for good?")) return;
  app.runTopics(() => api("/api/trash/purge", { id: t.id, confirm: true }));
}
const day = s => s ? s.slice(0, 10) : "";
const mb = n => n > 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB";

// Manual order: the ↑ ↓ buttons (phones) and dragging by the grip (mouse). The order is the order in the list, kept in TASKS.md.
const placeBefore = (tp, id, before) => app.runTopics(() => api("/api/task/move", { topic: tp.name, id, before }));
function moveBy(tp, t, dir) {
  const list = siblings(tp, t), i = list.findIndex(x => x.id === t.id);
  if (dir < 0 && i > 0) placeBefore(tp, t.id, list[i - 1].id);
  else if (dir > 0 && i >= 0 && i < list.length - 1) placeBefore(tp, t.id, (list[i + 2] || {}).id || "");
}
async function dropOn(tp, target, draggedId, pos) {
  const list = siblings(tp, target), to = list.findIndex(x => x.id === target.id);
  const dragged = tp.tasks.find(x => x.id === draggedId);
  if (to < 0 || !dragged || dragged.id === target.id) return;
  const before = pos === "below" ? ((list[to + 1] || {}).id || "") : target.id;     // the line shown while dragging is where it lands
  if ((dragged.group || "") !== (target.group || "")) {                                // dropped into another group: it joins that group
    await app.runTopics(() => api("/api/task", { topic: tp.name, task: { ...dragged, group: target.group || "" } }));
  }
  await placeBefore(tp, draggedId, before);
}

async function addTask(tp) {
  const title = (drafts[tp.name] || "").trim();
  if (!title) return;
  await app.runTopics(() => api("/api/task", { topic: tp.name, task: { title, status: "todo" } }));
  drafts[tp.name] = "";
}
async function addTopic() {
  const name = newTopic.value.trim();
  if (!name) return;
  await app.runTopics(() => api("/api/topic", { name }));
  newTopic.value = "";
}
</script>

<template>
  <div class="filters">
    <select v-model="app.fStatus">
      <option value="">All statuses</option>
      <option v-for="s in app.status.filter(Boolean)" :key="s" :value="s">{{ s }}</option>
    </select>
    <select v-model="app.fKind">
      <option value="">All types</option>
      <option v-for="k in app.kind.filter(Boolean)" :key="k" :value="k">{{ k }}</option>
    </select>
    <label class="hd"><input v-model="app.hideDone" type="checkbox" /> Hide completed</label>
    <select v-model="app.fPri">
      <option value="">All priorities</option>
      <option v-for="p in app.priority.filter(Boolean)" :key="p" :value="p">{{ p }}</option>
    </select>
  </div>

  <div v-if="!app.topics.length" class="empty">No topics yet. Add one below.</div>

  <details v-for="tp in app.topics" :key="tp.name" class="topic" :open="app.open[tp.name] !== false"
           @toggle="app.open[tp.name] = $event.target.open">
    <summary>
      {{ tp.name }}
      <span class="pill" :class="{ local: tp.label !== 'cloud-allowed' }" :style="tp.label === 'cloud-allowed' ? 'color:var(--accent);border-color:var(--accent)' : ''" style="cursor:pointer"
            title="Tap to change: local-only topics can never be sent to the cloud"
            @click.prevent.stop="app.setTopicLabel(tp.name, tp.label === 'cloud-allowed' ? 'local-only' : 'cloud-allowed')">{{ tp.label === "cloud-allowed" ? "☁ cloud-allowed" : "🔒 local-only" }}</span>
      <span v-if="overdueCount(tp)" class="due-over" style="font-size:12px;margin-left:6px">⚠ {{ overdueCount(tp) }} overdue</span>
      <span class="n">{{ openCount(tp) }} open</span>
    </summary>
    <div v-if="tp.tasks.length" class="kchips" role="group" aria-label="Filter this topic by type">
      <button :class="{ on: !kindBy[tp.name] }" @click="kindBy[tp.name] = ''">All {{ countKind(tp, '') }}</button>
      <button v-for="k in app.kind.filter(Boolean)" :key="k" :class="{ on: kindBy[tp.name] === k }" @click="kindBy[tp.name] = k">{{ k }} {{ countKind(tp, k) }}</button>
    </div>
    <template v-for="g in groupsOf(tp)" :key="g.name">
      <details v-if="g.name" class="tgroup" :open="groupOpen[tp.name + '|' + g.name] !== false" @toggle="groupOpen[tp.name + '|' + g.name] = $event.target.open">
        <summary>{{ g.name }} <span class="n">{{ g.tasks.length }}</span></summary>
        <TransitionGroup name="rowflip" tag="div">
          <TaskRow v-for="t in g.tasks" :key="t.id" :tp="tp" :t="t" movable @edit="editing = { topic: tp.name, task: t }" @move="moveBy(tp, t, $event)" @drop="(id, pos) => dropOn(tp, t, id, pos)" />
        </TransitionGroup>
      </details>
      <TransitionGroup v-else name="rowflip" tag="div">
        <TaskRow v-for="t in g.tasks" :key="t.id" :tp="tp" :t="t" movable @edit="editing = { topic: tp.name, task: t }" @move="moveBy(tp, t, $event)" @drop="(id, pos) => dropOn(tp, t, id, pos)" />
      </TransitionGroup>
    </template>
    <div class="add">
      <input v-model="drafts[tp.name]" placeholder="Add a sub-task…" enterkeyhint="done" @keydown.enter="addTask(tp)" @keydown.ctrl.enter.prevent="addTask(tp)" />
      <button class="pri" @click="addTask(tp)">Add</button>
    </div>
    <details v-if="archivedTasks(tp).length" class="sub">
      <summary>🗃 Archived sub-tasks ({{ archivedTasks(tp).length }})</summary>
      <TaskRow v-for="t in archivedTasks(tp)" :key="t.id" :tp="tp" :t="t" show-group @edit="editing = { topic: tp.name, task: t }" />
    </details>
    <div class="acts" style="padding:6px 14px 10px">
      <button class="mini" @click="renameTopic(tp)">✎ Rename topic</button>
      <button class="mini" @click="archiveTopic(tp, true)">🗃 Archive</button>
      <button class="mini del" @click="trashTopic(tp)">🗑 Move to trash</button>
    </div>
  </details>

  <div class="add" style="border:0;padding:4px 0">
    <input v-model="newTopic" placeholder="New topic name…" enterkeyhint="done" @keydown.enter="addTopic" />
    <button class="ghost" @click="addTopic">+ Topic</button>
  </div>

  <details v-if="app.archivedTopics.length" class="topic">
    <summary>🗃 Archived <span class="n">{{ app.archivedTopics.length }}</span></summary>
    <div v-for="tp in app.archivedTopics" :key="tp.name" class="frow">
      <div style="flex:1;min-width:0"><b style="font-weight:600">{{ tp.name }}</b><div class="meta">{{ tp.tasks.length }} task(s) · hidden from Today, Chat and jobs</div></div>
      <button class="mini" @click="archiveTopic(tp, false)">Restore</button>
      <button class="mini" @click="renameTopic(tp)">✎</button>
      <button class="mini del" @click="trashTopic(tp)">🗑</button>
    </div>
  </details>

  <details v-if="app.trash.length" class="topic">
    <summary>🗑 Trash <span class="n">{{ app.trash.length }}</span></summary>
    <div class="meta" style="padding:8px 14px 0">Nothing here is erased until you choose “Delete forever”.</div>
    <div v-for="t in app.trash" :key="t.id" class="frow">
      <div style="flex:1;min-width:0"><b style="font-weight:600">{{ t.name }}</b><div class="meta">trashed {{ day(t.trashed_at) }} · {{ t.tasks }} task(s), {{ t.docs }} document(s) · {{ mb(t.size) }}</div></div>
      <button class="mini" @click="restoreTrash(t)">Restore</button>
      <button class="mini del" @click="purgeTrash(t)">Delete forever</button>
    </div>
  </details>

  <TaskEditDialog v-if="editing" :topic="editing.topic" :task="editing.task" @close="editing = null" />
</template>
