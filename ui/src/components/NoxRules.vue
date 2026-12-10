<script setup>
const props = defineProps({ part: { type: String, default: "all" }, startFilter: { type: String, default: "any" } });   // part: all | rules | suggested | told (Teach Nox shows the parts on different tabs)
const emit = defineEmits(["go"]);   // "What Nox is told" links to the tab where each part is edited
import { computed, nextTick, onMounted, reactive, ref } from "vue";
import { api, runJob } from "../api";
import { ask } from "../lib/dialogs";
import { useApp } from "../stores/app";
import { remember } from "../lib/viewcache";
import RowMenu from "./RowMenu.vue";

// Nox's standing rules: their own Settings page (Kris, 3 Dec: "making the Rule List by a whole section rather than just dropdowns").
// Rules are not training: the rules that fit a message are added to what Nox is told for that message (switched-off rules never are).
// Suggestions (weekly review, "suggest from my chats") show the words they came from; nothing is saved until you tick it and tap Accept.
// The fixed checks (card + Accept before any change, no claims of changes that didn't happen) are code: a rule asking to skip them is refused.
const app = useApp();
const rules = remember("rules", ref([])), err = ref(""), busy = ref(false);

// ---- where a rule applies ----
// A rule has `where` ("" everywhere / nox / talk / topics) and `scope` (a topic name). The form offers five places; "One topic" = where "" + scope.
const PLACES = [
  { id: "all", label: "Everywhere", hint: "Every chat, Talk, and the cards that propose changes" },
  { id: "nox", label: "Nox chat", hint: "The typed chat in the Nox panel" },
  { id: "talk", label: "Talk", hint: "Hands-free voice conversations" },
  { id: "topics", label: "Topic chats", hint: "Chats inside any topic" },
  { id: "topic", label: "One topic", hint: "Only when that topic is in play: its own chat, or you name it" },
];
const placeOf = r => (r.scope && !r.where) ? "topic" : (r.where || "all");
const placeLabel = id => (PLACES.find(p => p.id === id) || PLACES[0]).label;
const groupKey = r => placeOf(r) === "topic" ? "topic:" + r.scope : placeOf(r);
const groupTitle = k => k.startsWith("topic:") ? "Only for " + k.slice(6) : placeLabel(k);
const topicNames = computed(() => (app.topics || []).map(t => t.name));
const isOn = r => r.on !== false;

// ---- list: search, filter by place, sort, grouped headings ----
const find = ref(""), filter = ref(props.startFilter), sort = ref("order");
const SORTS = [["order", "Your order"], ["new", "Newest first"], ["az", "A to Z"]];
const counts = computed(() => {
  const c = { any: rules.value.length };
  for (const r of rules.value) c[placeOf(r)] = (c[placeOf(r)] || 0) + 1;
  return c;
});
const shown = computed(() => {
  const words = find.value.toLowerCase().split(/\s+/).filter(Boolean);
  let list = rules.value.filter(r => (filter.value === "any" || placeOf(r) === filter.value)
    && words.every(w => (r.text + " " + (r.scope || "") + " " + placeLabel(placeOf(r))).toLowerCase().includes(w)));
  if (sort.value === "new") list = [...list].sort((a, b) => (b.created || "").localeCompare(a.created || ""));
  if (sort.value === "az") list = [...list].sort((a, b) => a.text.localeCompare(b.text));
  return list;
});
const groups = computed(() => {
  const order = ["all", "nox", "talk", "topics"];
  const by = new Map();
  for (const r of shown.value) { const k = groupKey(r); if (!by.has(k)) by.set(k, []); by.get(k).push(r); }
  return [...by.entries()].sort((a, b) => {
    const ia = order.indexOf(a[0]), ib = order.indexOf(b[0]);
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib) || a[0].localeCompare(b[0]);
  }).map(([k, list]) => ({ key: k, title: groupTitle(k), list, on: list.filter(isOn).length }));
});
const onCount = computed(() => rules.value.filter(isOn).length);

async function load() { try { rules.value = (await api("/api/nox/rules")).rules; } catch (e) { err.value = e.message; } }
onMounted(load);

// ---- add / edit form (one at a time) ----
const form = reactive({ open: false, id: "", text: "", place: "all", topic: "", keepScope: "", err: "", busy: false });
function openAdd() {
  Object.assign(form, { open: true, id: "", text: "", place: filter.value === "any" ? "all" : filter.value, topic: "", keepScope: "", err: "", busy: false });
  nextTick(() => document.getElementById("rform-text")?.focus());
}
function openEdit(r) {
  const p = placeOf(r);
  Object.assign(form, { open: true, id: r.id, text: r.text, place: p, topic: p === "topic" ? r.scope : "", keepScope: p !== "topic" ? (r.scope || "") : "", err: "", busy: false });
  nextTick(() => document.getElementById("rform-" + r.id)?.scrollIntoView({ block: "nearest" }));
}
function closeForm() { form.open = false; form.id = ""; }
async function saveForm() {
  if (!form.text.trim()) { form.err = "Write the rule first."; return; }
  if (form.place === "topic" && !form.topic) { form.err = "Pick the topic."; return; }
  const where = ["all", "topic"].includes(form.place) ? "" : form.place;
  const scope = form.place === "topic" ? form.topic : form.keepScope;
  form.busy = true; form.err = "";
  try {
    if (form.id) await api("/api/nox/rules/update", { id: form.id, text: form.text, where, scope });
    else await api("/api/nox/rules/add", { text: form.text, where, scope });
    closeForm(); await load();
  } catch (e) { form.err = e.message; }
  form.busy = false;
}

async function toggle(r) {
  const want = !isOn(r);
  r.on = want;           // show it at once; put back if the laptop refuses
  try { await api("/api/nox/rules/update", { id: r.id, on: want }); } catch (e) { r.on = !want; err.value = e.message; }
}
async function removeRule(r) {
  if (!await ask("Delete this rule? Nox stops following it. (Its wording stays in the Nox actions log.) To pause it instead, switch it off.\n\n" + r.text)) return;
  try { await api("/api/nox/rules/remove", { id: r.id }); if (form.id === r.id) closeForm(); await load(); } catch (e) { err.value = e.message; }
}
// Move up/down within its group (in "Your order"). The order only matters when more rules fit a message than Nox can be given at once.
function neighbour(r, dir) {
  const list = rules.value, k = groupKey(r);
  let i = list.indexOf(r) + dir;
  while (i >= 0 && i < list.length && groupKey(list[i]) !== k) i += dir;
  return i >= 0 && i < list.length ? i : -1;
}
async function move(r, dir) {
  const list = [...rules.value], i = list.indexOf(r), j = neighbour(r, dir);
  if (j < 0) return;
  list.splice(i, 1); list.splice(j, 0, r);
  rules.value = list;
  try { rules.value = (await api("/api/nox/rules/order", { ids: list.map(x => x.id) })).rules; } catch (e) { err.value = e.message; await load(); }
}
const menu = r => [
  { label: "Edit", run: () => openEdit(r) },
  { label: isOn(r) ? "Switch off" : "Switch on", run: () => toggle(r) },
  { label: "Move up", run: () => move(r, -1), disabled: sort.value !== "order" || neighbour(r, -1) < 0, title: sort.value !== "order" ? "Sort by Your order to move rules" : "" },
  { label: "Move down", run: () => move(r, 1), disabled: sort.value !== "order" || neighbour(r, 1) < 0, title: sort.value !== "order" ? "Sort by Your order to move rules" : "" },
  { label: "Delete", run: () => removeRule(r), danger: true },
];
const placeHint = computed(() => (PLACES.find(p => p.id === form.place) || PLACES[0]).hint);

// ---- read-only: what Nox is told in each place ----
// The built-in text can't be edited; each part links to where the things you CAN change live. The fixed checks have none.
const persLink = { label: "Edit personality and attitude", settings: "nox" };
const routeLink = { label: "Edit routing", tab: "routing" };
const TOLD_LINKS = {
  nox: [{ label: "Edit Nox chat rules", tab: "rules", filter: "nox" }, persLink],
  talk: [{ label: "Edit Talk rules", tab: "rules", filter: "talk" }, persLink],
  topics: [{ label: "Edit topic chat rules", tab: "rules", filter: "topics" }, persLink],
  changes: [routeLink],
  tasks: [routeLink],
};
function follow(l) { if (l.settings) app.openSettings(l.settings); else emit("go", l); }
const told = remember("told", ref(null)), toldOpen = ref(false);
async function showTold() { toldOpen.value = !toldOpen.value; if (toldOpen.value && !told.value) { try { told.value = (await api("/api/nox/instructions")).sections; } catch (e) { err.value = e.message; } } }

// ---- suggestions from recent chats ----
const sug = ref(null), sugRows = ref([]), sugDone = ref(null), sugMsg = ref("");
async function suggest() {
  busy.value = true; err.value = ""; sug.value = null; sugDone.value = null; sugMsg.value = "";
  try {
    const r = await runJob("/api/nox/rules/suggest", {});      // the laptop picks its larger local model for this review
    sug.value = r;
    sugRows.value = (r.items || []).map(o => ({ ...o, on: true, text: o.rule, scope: o.topic || "" }));
    if (!sugRows.value.length) sugMsg.value = r.said || "Nothing to suggest.";
  } catch (e) { err.value = e.message; }
  busy.value = false;
}
const chosen = computed(() => sugRows.value.filter(r => r.on && r.text.trim()));
async function acceptSug() {
  busy.value = true; err.value = "";
  try {
    const r = await api("/api/nox/rules/accept", { id: sug.value.id, chosen: chosen.value.map(x => ({ n: x.n, rule: x.text, topic: x.scope })) });
    sugDone.value = r; sug.value = null; sugRows.value = [];
    await load();
  } catch (e) { err.value = e.message; }
  busy.value = false;
}
function declineSug() { sug.value = null; sugRows.value = []; sugMsg.value = "Nothing was saved."; }

// ---- the weekly review: the laptop reads last week's chats for corrections and leaves suggestions here ----
const rv = remember("review", ref(null)), rvRows = remember("reviewRows", ref([])), rvBusy = ref(false), rvMsg = ref("");
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
function showReview(s) {
  rv.value = s;
  const old = Object.fromEntries(rvRows.value.map(r => [r.id, r]));
  rvRows.value = (s.pending || []).map(o => old[o.id] || { ...o, on: o.kind === "rule", edit: o.text, scope: o.topic || "" });
}
async function loadReview() { try { showReview(await api("/api/nox/review")); } catch (e) { err.value = e.message; } }
onMounted(loadReview);
async function reviewSet(patch) {
  rvMsg.value = "";
  try { showReview(await api("/api/nox/review/settings", { enabled: rv.value.enabled, weekday: rv.value.weekday, time: rv.value.time, ...patch })); }
  catch (e) { err.value = e.message; await loadReview(); }
}
async function reviewNow() {
  rvBusy.value = true; rvMsg.value = ""; err.value = "";
  try {
    const r = await runJob("/api/nox/review/run", {});
    rvMsg.value = r.ok ? (r.added ? `Found ${r.added} new suggestion${r.added === 1 ? "" : "s"} (from ${r.looked} places you corrected me).` : `Read ${r.looked} places where you corrected me; nothing new to suggest.`) : (r.error || "The review failed.");
  } catch (e) { err.value = e.message; }
  rvBusy.value = false; await loadReview();
}
const rvRules = computed(() => rvRows.value.filter(r => r.kind === "rule"));
const rvNotes = computed(() => rvRows.value.filter(r => r.kind !== "rule"));
const rvChosen = computed(() => rvRules.value.filter(r => r.on && r.edit.trim()));
async function reviewAccept() {
  rvBusy.value = true; err.value = "";
  try {
    const r = await api("/api/nox/review/accept", { chosen: rvChosen.value.map(x => ({ id: x.id, text: x.edit, topic: x.scope })) });
    rvMsg.value = `Saved ${r.saved.length} rule${r.saved.length === 1 ? "" : "s"}.` + (r.problems.length ? " ⚠ " + r.problems.join(" ") : "");
    showReview(r); await load();
  } catch (e) { err.value = e.message; }
  rvBusy.value = false;
}
async function reviewDismiss(ids) {
  try { showReview(await api("/api/nox/review/dismiss", { ids })); } catch (e) { err.value = e.message; }
}
const kindLabel = k => (rv.value?.kinds || {})[k] || "";
const nice = s => s ? new Date(s).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
</script>

<template>
  <template v-if="part === 'all' || part === 'rules'">
  <div class="meta" style="margin:0 0 10px;display:block">Standing instructions Nox follows. Each rule applies in one place (or everywhere) and takes effect on the next message. Switch a rule off to pause it without losing it. This isn't training, and the fixed checks always apply: Nox shows every change on a card and waits for your Accept, and never says something changed when it didn't. A rule that asks otherwise is refused.</div>

  <!-- ===== The rule list ===== -->
  <h3 id="nox-rules" class="sh">Rules <span class="cnt">{{ onCount }} on<span v-if="rules.length > onCount"> · {{ rules.length - onCount }} off</span></span></h3>
  <div class="topic" style="padding:12px 14px">
    <div class="rtools">
      <input v-model="find" type="search" placeholder="Search rules" aria-label="Search rules" />
      <button class="pri" :disabled="form.open && !form.id" @click="openAdd">＋ Add rule</button>
    </div>
    <div class="chips" role="radiogroup" aria-label="Show rules for">
      <button :class="{ on: filter === 'any' }" role="radio" :aria-checked="filter === 'any'" @click="filter = 'any'">All <span>{{ counts.any || 0 }}</span></button>
      <button v-for="p in PLACES" :key="p.id" :class="{ on: filter === p.id }" role="radio" :aria-checked="filter === p.id" @click="filter = p.id">{{ p.label }} <span>{{ counts[p.id] || 0 }}</span></button>
    </div>
    <div class="flex items-center gap-2" style="margin-top:8px">
      <span class="meta" style="margin:0">Sort</span>
      <select v-model="sort" aria-label="Sort rules" style="padding:5px 8px"><option v-for="o in SORTS" :key="o[0]" :value="o[0]">{{ o[1] }}</option></select>
    </div>

    <!-- add form (new rule) -->
    <div v-if="form.open && !form.id" class="rform">
      <b style="font-weight:600">New rule</b>
        <textarea id="rform-text" v-model="form.text" rows="3" maxlength="300" placeholder="e.g. When I give a new deadline, change the existing task's due date instead of making a new task."></textarea>
        <div class="meta cnt2">{{ form.text.length }}/300</div>
        <div class="lbl" style="margin-top:6px">Where it applies</div>
        <div class="places">
          <label v-for="p in PLACES" :key="p.id" class="place" :class="{ on: form.place === p.id }">
            <input v-model="form.place" type="radio" name="rf-place" :value="p.id" />
            <span><b>{{ p.label }}</b><small>{{ p.hint }}</small></span>
          </label>
        </div>
        <select v-if="form.place === 'topic'" v-model="form.topic" style="width:100%;margin-top:6px" aria-label="Topic"><option value="" disabled>Pick a topic…</option><option v-for="t in topicNames" :key="t" :value="t">{{ t }}</option></select>
        <div v-if="form.err" class="err" style="margin-top:6px">{{ form.err }}</div>
        <div class="flex gap-2" style="margin-top:10px"><button class="pri" :disabled="form.busy || !form.text.trim()" @click="saveForm">Add rule</button><button class="ghost" @click="closeForm">Cancel</button></div>
    </div>

    <div v-if="!rules.length" class="meta empty">No rules yet. Tap “＋ Add rule”, or let Nox suggest some from your chats (below).</div>
    <div v-else-if="!shown.length" class="meta empty">No rules match<span v-if="find.trim()"> “{{ find.trim() }}”</span><span v-if="filter !== 'any'"> in {{ placeLabel(filter) }}</span>.</div>

    <section v-for="g in groups" :key="g.key" class="rgroup">
      <div class="ghead"><span>{{ g.title }}</span><span class="meta" style="margin:0">{{ g.on }}/{{ g.list.length }} on</span></div>
      <div v-for="r in g.list" :id="'rform-' + r.id" :key="r.id" class="rrow" :class="{ off: !isOn(r) }">
        <template v-if="form.open && form.id === r.id">
          <div class="rform" style="margin:0;flex:1">
            <b style="font-weight:600">Edit rule</b>
            <textarea v-model="form.text" rows="3" maxlength="300"></textarea>
            <div class="meta cnt2">{{ form.text.length }}/300</div>
            <div class="lbl" style="margin-top:6px">Where it applies</div>
            <div class="places">
              <label v-for="p in PLACES" :key="p.id" class="place" :class="{ on: form.place === p.id }">
                <input v-model="form.place" type="radio" :name="'rf-place-' + r.id" :value="p.id" />
                <span><b>{{ p.label }}</b><small>{{ p.hint }}</small></span>
              </label>
            </div>
            <select v-if="form.place === 'topic'" v-model="form.topic" style="width:100%;margin-top:6px" aria-label="Topic"><option value="" disabled>Pick a topic…</option><option v-for="t in topicNames" :key="t" :value="t">{{ t }}</option></select>
            <div v-if="form.keepScope && form.place !== 'topic' && form.place !== 'all'" class="meta" style="margin-top:6px">Also only about the topic {{ form.keepScope }}. <a href="#" style="color:var(--accent)" @click.prevent="form.keepScope = ''">Remove that limit</a></div>
            <div v-if="form.err" class="err" style="margin-top:6px">{{ form.err }}</div>
            <div class="flex gap-2" style="margin-top:10px"><button class="pri" :disabled="form.busy || !form.text.trim()" @click="saveForm">Save</button><button class="ghost" @click="closeForm">Cancel</button></div>
          </div>
        </template>
        <template v-else>
          <button class="sw" :class="{ on: isOn(r) }" role="switch" :aria-checked="isOn(r)" :aria-label="(isOn(r) ? 'Switch off: ' : 'Switch on: ') + r.text" :title="isOn(r) ? 'On: tap to pause this rule' : 'Off: tap to use this rule again'" @click="toggle(r)"><span class="knob"></span></button>
          <div class="rbody" @click="openEdit(r)">
            <div class="rtext">{{ r.text }}</div>
            <div class="meta" style="font-size:0.75rem">
              <span v-if="!isOn(r)" class="rtag">Off</span>
              <span v-if="r.where && r.scope" class="rtag">only about {{ r.scope }}</span>
              <span>{{ r.source === "suggested" ? "Suggested from your chats" : "Added by you" }} · {{ r.created }}</span>
            </div>
            <div v-if="r.quote" class="meta quote">from: “{{ r.quote.slice(0, 90) }}{{ r.quote.length > 90 ? "…" : "" }}”</div>
          </div>
          <RowMenu :items="menu(r)" />
        </template>
      </div>
    </section>
    <div v-if="err" class="err" style="margin-top:6px">{{ err }}</div>
  </div>

  </template>

  <template v-if="part === 'all' || part === 'suggested'">
  <!-- ===== Weekly review ===== -->
  <h3 id="nox-review" class="sh">Weekly review <span v-if="rvRows.length" class="rbadge">{{ rvRows.length }} waiting</span></h3>
  <div v-if="rv" class="topic" style="padding:12px 14px">
    <div class="flex gap-2 items-center" style="flex-wrap:wrap">
      <span class="meta" style="margin:0;flex:1;min-width:180px">Once a week Nox reads the last 7 days of chats for the places you corrected it and suggests rules here, each with your own words. <b>Nothing changes until you accept.</b> Everything stays on this laptop.</span>
      <span class="flex gap-2 items-center"><button class="sw" :class="{ on: rv.enabled }" role="switch" :aria-checked="rv.enabled" :aria-label="'Weekly review'" @click="reviewSet({ enabled: !rv.enabled })"><span class="knob"></span></button> {{ rv.enabled ? "On" : "Off" }}</span>
    </div>
    <div v-if="rv.enabled" class="flex gap-2 items-center" style="margin-top:8px;flex-wrap:wrap">
      <select :value="rv.weekday" @change="reviewSet({ weekday: Number($event.target.value) })"><option v-for="(d, i) in DAYS" :key="i" :value="i">{{ d }}</option></select>
      <input type="time" :value="rv.time" style="width:auto" @change="reviewSet({ time: $event.target.value })" />
      <span class="meta" style="font-size:0.75rem;margin:0">Next: {{ nice(rv.next_run) }}</span>
    </div>
    <div class="meta" style="font-size:0.75rem;margin-top:6px;display:block">
      <span v-if="rv.last">Last review {{ rv.last.at }}: {{ rv.last.ok ? `read ${rv.last.looked} corrections, ${rv.last.added} new suggestion${rv.last.added === 1 ? "" : "s"}` : rv.last.error }}. </span>
      <a href="#" style="color:var(--accent)" @click.prevent="!rvBusy && !rv.running && reviewNow()">{{ rvBusy || rv.running ? "⏳ Reading the week…" : "Review now" }}</a>
    </div>
    <div v-if="rvMsg" class="meta" style="margin-top:6px">{{ rvMsg }}</div>

    <template v-if="rvRules.length">
      <div class="meta" style="margin:10px 0 4px">Suggested rules. Switch off what you don't want, change the wording if needed, then tap Accept.</div>
      <div v-for="r in rvRules" :key="r.id" class="srow" :class="{ off: !r.on }">
        <div class="flex gap-2 items-start"><button class="sw" :class="{ on: r.on }" role="switch" :aria-checked="r.on" :aria-label="(r.on ? 'Leave out: ' : 'Include: ') + r.edit" @click="r.on = !r.on"><span class="knob"></span></button>
          <textarea v-model="r.edit" rows="2" maxlength="300" style="width:100%"></textarea></div>
        <div style="margin:4px 0 0 48px">
          <span class="rtag">{{ kindLabel(r.problem) }}</span>
          <select v-model="r.scope"><option value="">Everywhere</option><option v-for="t in topicNames" :key="t" :value="t">Only for {{ t }}</option></select>
          <div v-for="(q, i) in r.quotes" :key="i" class="meta" style="font-size:0.75rem;margin-top:4px">{{ q.who === "Nox" ? "Nox said" : "You said" }} ({{ q.where }}): “{{ q.text }}”<span v-if="q.before" style="opacity:.8"> · after Nox said: “{{ q.before.slice(0, 120) }}{{ q.before.length > 120 ? "…" : "" }}”</span></div>
        </div>
      </div>
      <div class="flex gap-2" style="margin-top:8px">
        <button class="pri" :disabled="rvBusy || !rvChosen.length" @click="reviewAccept">Accept {{ rvChosen.length }} rule{{ rvChosen.length === 1 ? "" : "s" }}</button>
        <button v-if="rvRules.some(r => !r.on)" class="ghost" :disabled="rvBusy" @click="reviewDismiss(rvRules.filter(r => !r.on).map(r => r.id))">Dismiss switched off</button>
      </div>
    </template>
    <template v-if="rvNotes.length">
      <div class="meta" style="margin:10px 0 4px">Things a rule can't fix (nothing is changed; for you to decide):</div>
      <div v-for="r in rvNotes" :key="r.id" class="srow">
        <div><span class="rtag">{{ kindLabel(r.problem) }}</span>{{ r.text }}</div>
        <div v-for="(q, i) in r.quotes" :key="i" class="meta" style="font-size:0.75rem;margin-top:4px">{{ q.who === "Nox" ? "Nox said" : "You said" }} ({{ q.where }}): “{{ q.text }}”</div>
        <button class="mini ghost" style="margin-top:4px" @click="reviewDismiss([r.id])">Dismiss</button>
      </div>
    </template>
  </div>
  <div v-else class="meta">Loading…</div>

  <!-- ===== Suggest now ===== -->
  <h3 id="nox-suggest" class="sh">Suggest rules from my chats</h3>
  <div class="topic" style="padding:12px 14px">
    <div class="meta" style="margin:0 0 8px">Nox reads the places in your recent chats where you corrected it or said how you want things, and suggests rules. Nothing is saved until you accept.</div>
    <button class="mini" :disabled="busy" @click="suggest">{{ busy && !sug ? "⏳ Reading your chats…" : "Suggest rules now" }}</button>
    <div v-if="sugMsg" class="meta" style="margin-top:6px">{{ sugMsg }}</div>
    <div v-if="sugDone" class="meta" style="margin-top:6px">Saved {{ sugDone.saved.length }} rule{{ sugDone.saved.length === 1 ? "" : "s" }}.<span v-for="(p, i) in sugDone.problems" :key="i"><br />⚠ {{ p }}</span></div>
    <div v-if="sugRows.length" style="margin-top:10px">
      <div class="meta" style="margin-bottom:6px">From {{ sug.looked }} places in your chats, I'd suggest these. <b>Nothing is saved yet.</b> Switch off what you don't want, change the wording if needed, then tap Accept.</div>
      <div v-for="r in sugRows" :key="r.n" class="srow" :class="{ off: !r.on }">
        <div class="flex gap-2 items-start"><button class="sw" :class="{ on: r.on }" role="switch" :aria-checked="r.on" :aria-label="(r.on ? 'Leave out: ' : 'Include: ') + r.text" @click="r.on = !r.on"><span class="knob"></span></button>
          <textarea v-model="r.text" rows="2" maxlength="300" style="width:100%"></textarea></div>
        <div style="margin:4px 0 0 48px">
          <select v-model="r.scope"><option value="">Everywhere</option><option v-for="t in topicNames" :key="t" :value="t">Only for {{ t }}</option></select>
          <div v-for="(q, i) in r.quotes" :key="i" class="meta" style="font-size:0.75rem;margin-top:4px">You said ({{ q.where }}): “{{ q.text }}”</div>
        </div>
      </div>
      <div class="flex gap-2" style="margin-top:8px">
        <button class="pri" :disabled="busy || !chosen.length" @click="acceptSug">Accept {{ chosen.length }} rule{{ chosen.length === 1 ? "" : "s" }}</button>
        <button class="ghost" :disabled="busy" @click="declineSug">Decline</button>
      </div>
    </div>
  </div>

  </template>

  <template v-if="part === 'all' || part === 'told'">
  <!-- ===== What Nox is told (read-only) ===== -->
  <h3 id="nox-told" class="sh">What Nox is told</h3>
  <div class="topic" style="padding:12px 14px">
    <div class="meta" style="margin:0 0 8px">Read-only: Nox's built-in instructions in each place, with your attitude additions. Parts in [brackets] are filled in for each message, and your rules are added where shown. The fixed checks at the end are code, so no rule can change them.</div>
    <button class="mini ghost" @click="showTold">{{ toldOpen ? "▾ Hide" : "▸ Show" }}</button>
    <template v-if="toldOpen && told">
      <details v-for="s in told" :key="s.id" class="told">
        <summary>{{ s.title }}</summary>
        <pre>{{ s.text }}</pre>
        <div v-if="s.note" class="meta" style="font-size:0.75rem">{{ s.note }}</div>
        <div v-if="TOLD_LINKS[s.id]" class="toldlinks">
          <a v-for="l in TOLD_LINKS[s.id]" :key="l.label" href="#" @click.prevent="follow(l)">{{ l.label }} →</a>
        </div>
      </details>
    </template>
  </div>
  </template>
</template>

<style scoped>
.cnt { font-size: 0.75rem; font-weight: 400; color: var(--mute); margin-left: 6px; }
.rtools { display: flex; gap: 8px; }
.rtools input { flex: 1; min-width: 0; }
.rtools .pri { flex: none; white-space: nowrap; }
.chips { display: flex; gap: 6px; overflow-x: auto; margin-top: 10px; padding-bottom: 2px; scrollbar-width: none; }
.chips::-webkit-scrollbar { display: none; }
.chips button { flex: none; font: inherit; font-size: 0.8125rem; border: 1px solid var(--line); background: none; color: var(--ink); border-radius: 99px; padding: 5px 11px; white-space: nowrap; }
.chips button span { color: var(--mute); margin-left: 2px; }
.chips button.on { background: var(--accent); border-color: var(--accent); color: #fff; }
.chips button.on span { color: #fff; opacity: .85; }
.empty { display: block; padding: 14px 0 4px; }
.rgroup { margin-top: 14px; }
.ghead > .meta { white-space: nowrap; flex: none; }
.ghead { display: flex; justify-content: space-between; align-items: baseline; gap: 10px; font-size: 0.8125rem; font-weight: 600; color: var(--accent); text-transform: uppercase; letter-spacing: .04em; padding-bottom: 4px; border-bottom: 1px solid var(--line); }
.rrow { display: flex; gap: 10px; align-items: flex-start; padding: 10px 0; border-bottom: 1px solid var(--line); overflow-wrap: anywhere; }
.rrow:last-child { border-bottom: 0; }
.rrow.off .rbody { opacity: .5; }
.rbody { flex: 1; min-width: 0; cursor: pointer; }
.rtext { line-height: 1.4; }
.quote { display: block; font-size: 0.75rem; font-style: italic; }
.rtag { font-size: 0.6875rem; border: 1px solid var(--line); border-radius: 8px; padding: 1px 6px; }
.rbadge { font-size: 0.6875rem; background: var(--accent); color: #fff; border-radius: 10px; padding: 1px 8px; margin-left: 6px; font-weight: 400; }
/* on/off switch */
.sw { position: relative; flex: none; width: 40px; height: 24px; margin-top: 1px; border-radius: 99px; border: 1px solid var(--line); background: var(--bg); padding: 0; cursor: pointer; transition: background .15s; }
.sw .knob { position: absolute; top: 2px; left: 2px; width: 18px; height: 18px; border-radius: 50%; background: var(--card); border: 1px solid var(--line); transition: transform .15s; }
.sw.on { background: var(--accent); border-color: var(--accent); }
.sw.on .knob { transform: translateX(16px); background: #fff; border-color: #fff; }
/* add / edit form */
.rform { margin-top: 12px; border: 1px solid var(--accent); border-radius: 12px; padding: 10px 12px; display: flex; flex-direction: column; gap: 4px; background: color-mix(in srgb, var(--accent) 5%, transparent); }
.rform textarea { width: 100%; margin-top: 6px; }
.cnt2 { justify-content: flex-end; margin: 0; }
.places { display: flex; flex-direction: column; gap: 4px; }
.place { display: flex; gap: 10px; align-items: flex-start; border: 1px solid var(--line); border-radius: 10px; padding: 8px 10px; cursor: pointer; background: var(--card); }
.place input { width: 18px; height: 18px; margin-top: 2px; flex: none; accent-color: var(--accent); }
.place b { font-weight: 600; display: block; font-size: 0.875rem; }
.place small { color: var(--mute); font-size: 0.75rem; display: block; }
.place.on { border-color: var(--accent); }
.srow { padding: 8px 0; border-top: 1px solid var(--line); overflow-wrap: anywhere; }
.srow.off { opacity: .45; }
select { max-width: 100%; }
.told { margin-top: 8px; border: 1px solid var(--line); border-radius: 10px; padding: 6px 10px; }
.told summary { cursor: pointer; font-weight: 600; }
.toldlinks { display: flex; flex-wrap: wrap; gap: 6px 16px; margin: 6px 0 2px; }
.toldlinks a { color: var(--accent); }
.told pre { white-space: pre-wrap; overflow-wrap: anywhere; font-size: 0.75rem; line-height: 1.4; max-height: 50vh; overflow-y: auto; margin: 6px 0; }
</style>
