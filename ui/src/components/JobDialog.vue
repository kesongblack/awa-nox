<script setup>
import { ask } from "../lib/dialogs";
import { computed, onMounted, reactive, ref, watch } from "vue";
import { api } from "../api";
import { useApp } from "../stores/app";
import { useJobs } from "../stores/jobs";
import { useUi } from "../stores/ui";

// Create or change a scheduled job: what it reads, what it should write, and when.
const app = useApp();
const jobs = useJobs();
const ui = useUi();
const dlg = ref(null), err = ref(""), busy = ref(false);
const old = ui.jobEdit.job;
const src = (j, type) => (j && j.sources || []).find(s => s.type === type);

const f = reactive({
  id: old ? old.id : "", name: old ? old.name : "", topic: old ? old.topic : (app.chatTopic || (app.topics[0] || {}).name || ""),
  enabled: old ? old.enabled : true,
  every: old ? old.schedule.every : "week", weekday: old ? old.schedule.weekday : 0, day: old ? old.schedule.day : 1, time: old ? old.schedule.time : "08:00",
  tasks: old ? !!src(old, "tasks") : true, tasksWhich: (src(old, "tasks") || {}).which || "open",
  completed: !!src(old, "completed"), completedDays: (src(old, "completed") || {}).days || 7,
  chats: !!src(old, "chats"), chatsDays: (src(old, "chats") || {}).days || 7,
  meetings: !!src(old, "meetings"), meetingsDays: (src(old, "meetings") || {}).days || 7,
  scope: ["tasks", "completed", "chats", "meetings"].some(t => (src(old, t) || {}).scope === "all") ? "all" : "topic",
  docs: old ? ((src(old, "docs") || {}).names || []) : [], filePath: (src(old, "file") || {}).path || "",
  prompt: old ? old.prompt : "", outDoc: old ? old.output.doc : "", outMode: old ? old.output.mode : "new", model: old ? old.model : "",
});
const docs = ref([]);
async function loadDocs() { try { docs.value = (await api("/api/docs?topic=" + encodeURIComponent(f.topic))).docs.map(d => d.name); } catch (e) { docs.value = []; } }
onMounted(async () => { dlg.value.showModal(); await app.ensureModels(); if (!f.model) f.model = app.model; loadDocs(); jobs.load(); });
watch(() => f.topic, loadDocs);

const PRESETS = [
  { label: "Morning digest", name: "Morning digest", every: "day", time: "07:30", tasks: true, completed: false, chats: false, meetings: false, scope: "all",
    prompt: "Write a short morning briefing. List what is overdue first, then what is due in the next 3 days, then anything high priority. Group by topic. Keep it to one screen.", outDoc: "Morning digest {date}" },
  { label: "Weekly status report", name: "Weekly status report", every: "week", weekday: 4, time: "16:00", tasks: true, completed: true, chats: false, meetings: true, scope: "all",
    prompt: "Write a weekly status report for my manager. Sections: What was finished this week, What is in progress, Risks or blockers, Next week. Use only the data.", outDoc: "Weekly report {week}" },
  { label: "Compliance check", name: "Compliance check", every: "week", weekday: 0, time: "08:00", tasks: true, completed: true, chats: false, meetings: false, scope: "all",
    prompt: "List every compliance or recurring task: which are overdue, which are due this week, and which were completed in the last 7 days. Flag anything overdue clearly.", outDoc: "Compliance check {date}" },
];
function preset(p) {
  Object.assign(f, { weekday: 0, day: 1 }, p);
  if (!f.name || old == null) f.name = p.name;
  delete f.label;
}

const days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const sourceUsed = computed(() => f.tasks || f.completed || f.chats || f.meetings || f.docs.length || f.filePath);
function toJob() {
  const sources = [];
  const sc = f.scope;
  if (f.tasks) sources.push({ type: "tasks", scope: sc, which: f.tasksWhich });
  if (f.completed) sources.push({ type: "completed", scope: sc, days: Number(f.completedDays) });
  if (f.chats) sources.push({ type: "chats", scope: sc, days: Number(f.chatsDays) });
  if (f.meetings) sources.push({ type: "meetings", scope: sc, days: Number(f.meetingsDays) });
  if (f.docs.length) sources.push({ type: "docs", names: f.docs });
  if (f.filePath.trim()) sources.push({ type: "file", path: f.filePath.trim() });
  return { id: f.id, name: f.name, topic: f.topic, enabled: f.enabled, prompt: f.prompt, sources, model: f.model,
    schedule: { every: f.every, weekday: Number(f.weekday), day: Number(f.day), time: f.time },
    output: { doc: f.outDoc.trim() || f.name + " {date}", mode: f.outMode } };
}
async function save() {
  busy.value = true; err.value = "";
  try { await jobs.save(toJob()); dlg.value.close(); } catch (e) { err.value = e.message; }
  busy.value = false;
}
async function del() {
  if (!await ask('Delete the job "' + f.name + '"? Reports it already wrote are kept.')) return;
  try { await jobs.remove(f.id); dlg.value.close(); } catch (e) { err.value = e.message; }
}
const close = () => { ui.jobEdit = null; };
</script>

<template>
  <dialog ref="dlg" class="hist" @close="close" @cancel="close">
    <b>{{ old ? "Edit job" : "New scheduled job" }}</b>
    <div v-if="!old" style="margin:8px 0">
      <div class="meta">Start from an example (you can change everything):</div>
      <div class="flex gap-1.5 flex-wrap mt-1">
        <button v-for="p in PRESETS" :key="p.label" class="mini" @click="preset(p)">{{ p.label }}</button>
      </div>
    </div>

    <label class="lbl">Name</label>
    <input v-model="f.name" style="width:100%" placeholder="e.g. Weekly status report" />

    <label class="lbl">When</label>
    <div class="flex gap-1.5 flex-wrap items-center">
      <select v-model="f.every"><option value="day">Every day</option><option value="week">Every week</option><option value="month">Every month</option></select>
      <select v-if="f.every === 'week'" v-model.number="f.weekday"><option v-for="(d, i) in days" :key="d" :value="i">{{ d }}</option></select>
      <select v-if="f.every === 'month'" v-model.number="f.day"><option v-for="n in 28" :key="n" :value="n">day {{ n }}</option></select>
      <input v-model="f.time" type="time" />
    </div>
    <div class="meta">If the laptop is off at that time, the job runs when it is back on (within 36 hours).</div>

    <label class="lbl">Based on</label>
    <label class="chk"><input v-model="f.scope" type="radio" value="topic" /> only this topic</label>
    <label class="chk"><input v-model="f.scope" type="radio" value="all" /> all topics</label>
    <div class="meta" style="margin-top:2px">(applies to tasks, completed tasks, chats and meetings)</div>
    <label class="chk" style="margin-top:6px"><input v-model="f.tasks" type="checkbox" /> Tasks
      <select v-model="f.tasksWhich" :disabled="!f.tasks"><option value="open">not done</option><option value="all">all</option></select></label>
    <label class="chk" style="margin-top:6px"><input v-model="f.completed" type="checkbox" /> Tasks completed in the last
      <input v-model.number="f.completedDays" type="number" min="1" max="90" style="width:4.5em" :disabled="!f.completed" /> days</label>
    <label class="chk" style="margin-top:6px"><input v-model="f.chats" type="checkbox" /> Chat messages from the last
      <input v-model.number="f.chatsDays" type="number" min="1" max="90" style="width:4.5em" :disabled="!f.chats" /> days</label>
    <label class="chk" style="margin-top:6px"><input v-model="f.meetings" type="checkbox" /> Meeting transcripts from the last
      <input v-model.number="f.meetingsDays" type="number" min="1" max="90" style="width:4.5em" :disabled="!f.meetings" /> days</label>
    <div v-if="docs.length" class="mt-2">
      <div class="meta">Documents in “{{ f.topic }}”:</div>
      <label v-for="d in docs" :key="d" class="chk" style="font-size:0.875rem"><input v-model="f.docs" type="checkbox" :value="d" /> {{ d }}</label>
    </div>
    <div class="flex gap-1.5 items-center mt-2">
      <input v-model="f.filePath" style="flex:1;min-width:0" placeholder="A file from your folders (optional)" />
      <button class="mini" @click="ui.openPicker(x => { f.filePath = x.path; })">Browse…</button>
    </div>

    <label class="lbl">What should it write?</label>
    <textarea v-model="f.prompt" rows="4" style="width:100%" placeholder="e.g. Summarise what was finished this week, what is overdue, and what I should do first on Monday."></textarea>

    <label class="lbl">Save it as</label>
    <input v-model="f.outDoc" style="width:100%" placeholder="Weekly report {date}" />
    <div class="meta">{date}, {week} and {time} are filled in. Reports are saved in “{{ f.topic }}” as local-only documents.</div>
    <div class="flex gap-1.5 flex-wrap items-center mt-1.5">
      <select v-model="f.topic"><option v-for="t in jobs.topics" :key="t" :value="t">{{ t }}</option></select>
      <select v-model="f.outMode"><option value="new">a new document each time</option><option value="replace">replace the same one</option><option value="append">add to the same one</option></select>
      <select v-model="f.model"><option v-for="m in jobs.models" :key="m.id" :value="m.id">{{ m.label }}</option></select>
    </div>

    <div v-if="err" class="err" style="margin-top:8px">{{ err }}</div>
    <div v-if="!sourceUsed" class="meta" style="margin-top:6px">Choose at least one thing to base the report on.</div>
    <div class="flex gap-2 mt-3">
      <button class="pri" :disabled="busy" @click="save">Save</button>
      <button class="ghost" @click="dlg.close()">Cancel</button>
      <button v-if="old" class="ghost" style="margin-left:auto;color:var(--hi)" @click="del">🗑 Delete</button>
    </div>
  </dialog>
</template>
