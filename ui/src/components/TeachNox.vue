<script setup>
import { nextTick, onMounted, reactive, ref, watch } from "vue";
import { api } from "../api";
import { ask, notify } from "../lib/dialogs";
import NoxRules from "./NoxRules.vue";
import RoutingWords from "./RoutingWords.vue";
import { useWorkspaces } from "../stores/workspace";

// Teach Nox: one page for what you have taught Nox. Tabs: Rules, Routing, Test. (History, Suggested and Remember come in later steps.)
// Each rule shows its layer: Everywhere (all workspaces, tone and style only), this workspace, or one topic.
const wsx = useWorkspaces();
const tab = ref("rules"), ruleFilter = ref("any");
async function go(l) {   // a link under "What Nox is told": open that tab, with the rule list already filtered to that place
  ruleFilter.value = l.filter || "any"; tab.value = l.tab;
  await nextTick(); document.getElementById(l.tab === "rules" ? "nox-rules" : "set-teach")?.scrollIntoView({ block: "start" });
}
const data = ref(null), err = ref(""), draft = ref("");
const t = reactive({ text: "", topic: "", where: "", res: null, busy: false });

async function load() { try { data.value = await api("/api/teach"); err.value = ""; } catch (e) { err.value = e.message; } }
async function call(action, body) { try { data.value = await api("/api/teach/" + action, body); err.value = ""; } catch (e) { notify(e.message); } }
const issues = ref([]), hist = ref([]);
async function loadHistory() { try { hist.value = (await api("/api/teach/history", {})).history; err.value = ""; } catch (e) { err.value = e.message; } }
async function undo(h) { try { data.value = await api("/api/teach/undo", { layer: "workspace", n: h.n }); await loadHistory(); } catch (e) { notify(e.message); } }
const ACT = { create: "Added", edit: "Changed", enable: "Turned on", disable: "Turned off", delete: "Deleted", import: "Moved in", undo: "Undone" };
const what = h => { const e = h.after || h.before || {}; return e.text || e.phrase || (e.alias && e.alias.name) || h.id; };
const unusedEntries = () => ((data.value && data.value.entries) || []).filter(e => (data.value.unused || []).includes(e.id));
async function nudge(e, what_) { if (what_ === "disable") await call("entry-update", { id: e.id, enabled: false }); else if (what_ === "delete") await call("entry-remove", { id: e.id }); }
watch(tab, v => { if (v === "history") loadHistory(); });
async function addEverywhere() {
  const x = draft.value.trim(); if (!x) return;
  let c;
  try { c = await api("/api/teach/check", { text: x, scope: "everywhere", model: true }); } catch (e) { c = { conflicts: [], privacy: "", may_conflict: [] }; }
  if (c.privacy && !(await ask(c.privacy + "\n\nSave it anyway, as plain text?", { ok: "Save anyway", title: "Privacy" }))) return;
  if (c.conflicts.length && !(await ask("A rule already says that. Save a second copy?", { ok: "Save", title: "Duplicate" }))) return;
  if (c.may_conflict.length && !(await ask("This may conflict with:\n\n" + c.may_conflict.join("\n") + "\n\nSave anyway?", { ok: "Save anyway", title: "May conflict" }))) return;
  await call("everywhere-add", { text: x }); draft.value = "";
}
async function lookAtEverything() { try { issues.value = (await api("/api/teach/check", {})).conflicts; if (!issues.value.length) notify("No conflicts found."); } catch (e) { err.value = e.message; } }
const textOf = id => { const e = (data.value && data.value.entries.find(x => x.id === id)) || null; return e ? (e.text || e.phrase || (e.alias && e.alias.name) || id) : id; };
async function disableOlder(c) { await call("entry-update", { id: c.ids[0], enabled: false }); await lookAtEverything(); }
async function removeEverywhere(r) { if (await ask("Remove this Everywhere rule for all workspaces?\n\n" + r.text, { ok: "Remove", danger: true })) await call("everywhere-remove", { id: r.id }); }
async function runTest() {
  if (!t.text.trim()) return;
  t.busy = true;
  try { t.res = await api("/api/teach/test", { text: t.text, topic: t.topic, where: t.where }); err.value = ""; } catch (e) { err.value = e.message; } finally { t.busy = false; }
}
onMounted(load);
</script>

<template>
  <h3 id="set-teach" class="sh">Teach Nox <span v-if="wsx.current" class="meta" style="margin:0">· {{ wsx.current.name }}</span></h3>
  <div class="seg" role="tablist" aria-label="Teach Nox" style="margin:6px 0 10px">
    <button v-for="o in [['rules', 'Rules'], ['routing', 'Routing'], ['suggested', 'Suggested'], ['history', 'History'], ['test', 'Test']]" :key="o[0]" role="tab" :aria-selected="tab === o[0]" :class="{ on: tab === o[0] }" @click="ruleFilter = 'any'; tab = o[0]">{{ o[1] }}</button>
  </div>
  <div v-if="err" class="err">{{ err }}</div>

  <template v-if="tab === 'rules'">
    <div class="card" style="margin:6px 0 12px">
      <b>Everywhere</b> <span class="pill">all workspaces</span>
      <div class="hint">Tone and style only (how Nox words things). Rules about your work belong to a workspace or a topic. Rules can never change what may leave this laptop: that is checked in code.</div>
      <div v-if="data && !data.everywhere.length" class="hint">None yet.</div>
      <div v-for="r in (data && data.everywhere) || []" :key="r.id" style="display:flex;gap:8px;align-items:center;margin:6px 0;flex-wrap:wrap">
        <span class="pill">Everywhere</span><span style="flex:1;min-width:10em" :style="{ opacity: r.enabled === false || r.muted ? .5 : 1 }">{{ r.text }}</span>
        <label class="hint" style="margin:0"><input type="checkbox" :checked="r.muted" @change="call('mute', { id: r.id, muted: $event.target.checked })" /> off in this workspace</label>
        <button class="mini" @click="call('everywhere-update', { id: r.id, enabled: r.enabled === false })">{{ r.enabled === false ? "Turn on" : "Turn off" }}</button>
        <button class="mini" @click="removeEverywhere(r)">Remove</button>
      </div>
      <div style="display:flex;gap:8px;margin-top:6px"><input v-model="draft" style="flex:1" placeholder="e.g. Always write in plain, friendly English" maxlength="300" @keydown.enter="addEverywhere" /><button class="mini" :disabled="!draft.trim()" @click="addEverywhere">Add</button></div>
    </div>
    <div style="margin:6px 0"><button class="mini" @click="lookAtEverything">Check for conflicts</button></div>
    <div v-for="c in issues" :key="c.ids.join()" class="card" style="margin:6px 0;border-color:var(--warn,#c80)">
      <b>⚠ {{ c.message }}</b>
      <div class="hint">Older: {{ textOf(c.ids[0]) }}<br />Newer: {{ textOf(c.ids[1]) }}</div>
      <button class="mini" @click="issues = issues.filter(x => x !== c)">Keep both</button> <button class="mini" @click="disableOlder(c)">Disable older</button>
    </div>
    <div v-if="unusedEntries().length" class="card" style="margin:6px 0">
      <b>Possibly unused</b> <span class="hint" style="margin:0">(never matched in 30 days, or not for 60). Nothing is removed unless you choose.</span>
      <div v-for="e in unusedEntries()" :key="e.id" style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:4px 0"><span class="pill">unused</span><span style="flex:1">{{ e.text || e.phrase || (e.alias && e.alias.name) }}</span>
        <button class="mini" @click="nudge(e, 'disable')">Disable</button><button class="mini" @click="nudge(e, 'delete')">Delete</button><button class="mini" @click="data.unused = data.unused.filter(x => x !== e.id)">Keep</button></div>
    </div>
    <div class="hint">This workspace's own rules (a pill shows Workspace or the topic):</div>
    <NoxRules part="rules" :start-filter="ruleFilter" />
  </template>

  <RoutingWords v-else-if="tab === 'routing'" />

  <template v-else-if="tab === 'suggested'">
    <div class="hint">Suggestions from this workspace's chats only (never the venting chat). Nothing is saved until you accept; accepted ones are marked as suggested.</div>
    <NoxRules part="suggested" />
    <NoxRules part="told" @go="go" />
  </template>

  <template v-else-if="tab === 'history'">
    <div class="hint">Every change to this workspace's rules, newest first. Undo can itself be undone. Deleted entries can be brought back for 90 days.</div>
    <div v-if="!hist.length" class="hint">Nothing yet.</div>
    <div v-for="h in hist" :key="h.n" style="display:flex;gap:8px;align-items:center;margin:5px 0;flex-wrap:wrap">
      <span class="meta" style="margin:0;min-width:9.5em">{{ h.ts.replace("T", " ").slice(0, 16) }}</span><span class="pill">{{ ACT[h.action] || h.action }}</span><span style="flex:1;min-width:8em">{{ what(h) }}</span>
      <button class="mini" @click="undo(h)">Undo</button>
    </div>
  </template>

  <template v-else>
    <div class="hint">Type a sentence to see what Nox would do with it. Nothing is sent to a model and nothing is counted as used.</div>
    <div style="display:flex;gap:8px;flex-wrap:wrap;margin:6px 0">
      <input v-model="t.text" style="flex:1;min-width:12em" placeholder="e.g. log this: send the PDMS minutes" @keydown.enter="runTest" />
      <select v-model="t.topic" aria-label="Topic"><option value="">No topic</option><option v-for="n in (data && data.topics) || []" :key="n" :value="n">{{ n }}</option></select>
      <select v-model="t.where" aria-label="Where"><option value="">Any chat</option><option value="nox">Nox chat</option><option value="talk">Talk</option><option value="topics">Topic chat</option></select>
      <button class="mini" :disabled="t.busy || !t.text.trim()" @click="runTest">Test</button>
    </div>
    <div v-if="t.res" class="card">
      <div v-for="(r, k) in t.res.routes" :key="k"><b>{{ r.label }}:</b> {{ r.final ? "yes" : "no" }}
        <span class="hint" style="margin:0">{{ r.phrase ? "(your " + r.phrase_kind + " phrase “" + r.phrase + "”)" : r.builtin ? "(Nox's built-in words)" : "(no phrase matched: the model would decide)" }}</span></div>
      <div v-if="t.res.alias" style="margin-top:4px"><b>Shortcut name:</b> means topic “{{ t.res.alias }}”</div>
      <div style="margin-top:8px"><b>Rules that would go into the prompt</b> <span class="hint" style="margin:0">({{ t.res.used }} of {{ t.res.budget }} characters, up to {{ t.res.limit }} rules)</span></div>
      <div v-if="!t.res.included.length" class="hint">None.</div>
      <div v-for="r in t.res.included" :key="r.id"><span class="pill">{{ r.layer === "everywhere" ? "Everywhere" : r.layer === "topic" ? "Topic" : "Workspace" }}</span> {{ r.text }}</div>
      <div v-if="t.res.left_out.length" style="margin-top:6px"><b>Left out</b></div>
      <div v-for="r in t.res.left_out" :key="r.id" class="hint" style="margin:2px 0">{{ r.text }} — {{ r.why }}</div>
    </div>
  </template>
</template>
