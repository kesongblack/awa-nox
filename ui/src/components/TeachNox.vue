<script setup>
import { onMounted, reactive, ref } from "vue";
import { api } from "../api";
import { ask, notify } from "../lib/dialogs";
import NoxRules from "./NoxRules.vue";
import RoutingWords from "./RoutingWords.vue";
import { useWorkspaces } from "../stores/workspace";

// Teach Nox: one page for what you have taught Nox. Tabs: Rules, Routing words, Test. (History, Suggested and Remember come in later steps.)
// Each rule shows its layer: Everywhere (all workspaces, tone and style only), this workspace, or one topic.
const wsx = useWorkspaces();
const tab = ref("rules");
const data = ref(null), err = ref(""), draft = ref("");
const t = reactive({ text: "", topic: "", where: "", res: null, busy: false });

async function load() { try { data.value = await api("/api/teach"); err.value = ""; } catch (e) { err.value = e.message; } }
async function call(action, body) { try { data.value = await api("/api/teach/" + action, body); err.value = ""; } catch (e) { notify(e.message); } }
const issues = ref([]);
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
    <button v-for="o in [['rules', 'Rules'], ['routing', 'Routing words'], ['test', 'Test']]" :key="o[0]" role="tab" :aria-selected="tab === o[0]" :class="{ on: tab === o[0] }" @click="tab = o[0]">{{ o[1] }}</button>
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
    <div class="hint">This workspace's own rules (a pill shows Workspace or the topic):</div>
    <NoxRules />
  </template>

  <RoutingWords v-else-if="tab === 'routing'" />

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
