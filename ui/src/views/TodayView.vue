<script setup>
import { computed, onMounted, ref } from "vue";
import { api } from "../api";
import { useApp } from "../stores/app";
import { useJobs } from "../stores/jobs";
import { useUi } from "../stores/ui";
import TaskRow from "../components/TaskRow.vue";
import TaskEditDialog from "../components/TaskEditDialog.vue";

// What needs attention now, and the jobs that write reports for you on a schedule.
const app = useApp();
const jobs = useJobs();
const ui = useUi();
const editing = ref(null);
const bk = ref(null);
const review = ref(null);     // Nox's weekly review: suggestions waiting for a yes/no
onMounted(() => { app.load().catch(() => {}); jobs.load(); api("/api/backup/status").then(s => { bk.value = s; }).catch(() => {}); api("/api/nox/review").then(s => { review.value = s; }).catch(() => {}); });
function openReview() {     // Settings loads its parts in steps, so scroll a few times until the section has settled
  app.openSettings("rules");
  for (const ms of [150, 500, 1000, 1600]) setTimeout(() => document.getElementById("nox-review")?.scrollIntoView({ block: "start" }), ms);
}
// a backup that never ran, failed, or is more than a day and a half old is worth knowing about
const backupWarn = computed(() => {
  const b = bk.value;
  if (!b || b.running) return "";
  if (b.never) return "No backup has run yet.";
  if (!b.ok) return "The last backup failed: " + (b.error || "unknown reason") + ".";
  return b.age_hours != null && b.age_hours > 36 ? "The last backup was " + Math.round(b.age_hours / 24 * 10) / 10 + " days ago." : "";
});
const hideLock = ref(Number(localStorage.getItem("awa.pinNudge") || 0) > Date.now());   // "Not now" hides the reminder for a week
const notNow = () => { localStorage.setItem("awa.pinNudge", String(Date.now() + 7 * 864e5)); hideLock.value = true; };

const ymd = d => d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
const today = computed(() => ymd(new Date()));
const week = computed(() => ymd(new Date(Date.now() + 7 * 864e5)));
const nice = computed(() => new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" }));

// every open task with a date, grouped (the checkbox and buttons work exactly as in the Tracker)
const open = computed(() => app.topics.flatMap(tp => tp.tasks.filter(t => t.status !== "done" && !t.archived && t.due).map(t => ({ tp, t }))).sort((a, b) => a.t.due.localeCompare(b.t.due)));
const groups = computed(() => [
  { key: "over", title: "⚠ Overdue", items: open.value.filter(x => x.t.due < today.value) },
  { key: "today", title: "Due today", items: open.value.filter(x => x.t.due === today.value) },
  { key: "week", title: "Coming up this week", items: open.value.filter(x => x.t.due > today.value && x.t.due <= week.value) },
].filter(g => g.items.length));
const undated = computed(() => app.topics.reduce((n, tp) => n + tp.tasks.filter(t => t.status !== "done" && !t.archived && !t.due).length, 0));

// reports written in the last two days
const fresh = computed(() => jobs.jobs.flatMap(j => (j.runs || []).filter(r => r.ok && r.doc && Date.now() - new Date(r.at.replace(" ", "T")).getTime() < 2 * 864e5).slice(0, 1).map(r => ({ j, r }))));
const when = s => s ? new Date(s).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
const last = j => (j.runs || [])[0];
</script>

<template>
  <div class="meta" style="margin:0 0 10px">{{ nice }}</div>
  <div v-if="backupWarn" class="topic" style="padding:12px 14px;margin-bottom:10px;border-color:var(--hi)">
    <b style="font-weight:600">⚠ {{ backupWarn }}</b>
    <div class="acts" style="margin-top:8px"><button class="mini" @click="app.openSettings('backup')">Open Settings</button></div>
  </div>
  <div v-if="review && review.pending && review.pending.length" class="topic" style="padding:12px 14px;margin-bottom:10px">
    <b style="font-weight:600">🦉 Nox's weekly review: {{ review.pending.length }} suggestion{{ review.pending.length === 1 ? "" : "s" }} waiting</b>
    <div class="meta">From the places you corrected Nox this week. Nothing changes until you accept.</div>
    <div class="acts" style="margin-top:8px"><button class="mini" @click="openReview">Look at them</button></div>
  </div>
  <div v-if="!app.pinSet && !hideLock" class="topic" style="padding:12px 14px;margin-bottom:10px;border-color:var(--hi)">
    <b style="font-weight:600">🔓 The app has no PIN.</b>
    <div class="meta">Anyone who can reach your laptop on Tailscale can open your chats, documents and recordings. Set a PIN to lock it.</div>
    <div class="acts" style="margin-top:8px"><button class="mini" @click="app.openSettings('security')">Set a PIN</button><button class="mini" @click="notNow">Not now</button></div>
  </div>

  <div v-if="!groups.length" class="topic" style="padding:14px"><b style="font-weight:600">✅ Nothing is overdue or due this week.</b>
    <div class="meta">{{ undated ? undated + " open task" + (undated === 1 ? " has" : "s have") + " no date; see the Tracker." : "Add due dates in the Tracker and they show up here." }}</div></div>
  <div v-for="g in groups" :key="g.key" class="topic" style="margin-bottom:10px">
    <div style="padding:10px 14px 2px;font-weight:600;display:flex;gap:6px;align-items:baseline" :class="{ 'due-over': g.key === 'over' }">{{ g.title }} <span class="meta" style="font-weight:400">({{ g.items.length }})</span></div>
    <template v-for="x in g.items" :key="x.tp.name + x.t.id">
      <div class="meta" style="padding:4px 14px 0">{{ x.tp.name }}</div>
      <TaskRow :tp="x.tp" :t="x.t" show-group @edit="editing = { topic: x.tp.name, task: x.t }" />
    </template>
  </div>

  <template v-if="fresh.length">
    <h3 class="sh">Ready to read</h3>
    <div class="topic" style="padding:6px 14px">
      <div v-for="x in fresh" :key="x.j.id" style="padding:6px 0">
        <a href="#" style="color:var(--accent);font-weight:600" @click.prevent="app.openDocFromTask(x.j.topic, x.r.doc, 'today')">📄 {{ x.r.doc }}</a>
        <div class="meta">{{ x.j.name }} · written {{ x.r.at }}</div>
      </div>
    </div>
  </template>

  <h3 class="sh">Scheduled jobs</h3>
  <div class="meta" style="margin-bottom:6px">A job writes a report for you on a schedule, from your tasks, chats, documents, meetings or a file, using the local model. Everything stays on this laptop and the report is saved as a local-only document.</div>
  <div v-if="jobs.err" class="err">{{ jobs.err }}</div>
  <div v-for="j in jobs.jobs" :key="j.id" class="topic" style="padding:12px 14px;margin-bottom:8px">
    <div class="flex items-center gap-2">
      <b style="font-weight:600;flex:1;min-width:0;word-break:break-word">{{ j.name }}</b>
      <span v-if="j.running" class="pill">⏳ running…</span>
      <span v-else-if="!j.enabled" class="pill">⏸ paused</span>
    </div>
    <div class="meta">{{ j.when }} · saves in “{{ j.topic }}”<template v-if="j.enabled && j.next_run"> · next: {{ when(j.next_run) }}</template></div>
    <div v-if="last(j)" class="meta" :class="{ 'due-over': !last(j).ok }">
      Last run {{ last(j).at }}:
      <a v-if="last(j).ok" href="#" style="color:var(--accent)" @click.prevent="app.openDocFromTask(j.topic, last(j).doc, 'today')">{{ last(j).doc }}</a>
      <template v-else>{{ last(j).error }}</template>
    </div>
    <div class="acts" style="margin-top:8px">
      <button class="mini" :disabled="j.running" @click="jobs.runNow(j.id)">▶ Run now</button>
      <button class="mini" @click="ui.jobEdit = { job: j }">✎ Edit</button>
      <button class="mini" @click="jobs.toggle(j)">{{ j.enabled ? "⏸ Pause" : "▶ Resume" }}</button>
    </div>
  </div>
  <button class="ghost w-full" style="margin-top:4px" @click="ui.jobEdit = { job: null }">+ New scheduled job</button>

  <TaskEditDialog v-if="editing" :topic="editing.topic" :task="editing.task" @close="editing = null" />
</template>
