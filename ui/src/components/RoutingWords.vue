<script setup>
import { onMounted, reactive, ref } from "vue";
import { api } from "../api";
import { setRouting } from "../lib/taskintent";

// Your own routing words: phrases that SEND a message to a route (Add) or KEEP it from one (Block). They are checked before Nox's built-in words
// (the laptop's routing.py does the same matching). A phrase is plain words; "*" stands for a few words ("move * to Friday"). Blocking beats adding.
// The test box shows which route a sentence would take and which phrase decided it. Changes are saved at once.
const routes = ref([]), phrases = reactive({}), err = ref(""), busy = ref(false);
const draft = reactive({});                 // "task|add" -> the text being typed
const testText = ref(""), result = ref(null);

function take(p) { for (const k of Object.keys(phrases)) delete phrases[k]; Object.assign(phrases, p); setRouting(p); }
async function load() {
  try { const j = await api("/api/nox/routing"); routes.value = j.routes; take(j.phrases); err.value = ""; }
  catch (e) { err.value = e.message; }
}
async function save() {
  busy.value = true;
  try { take((await api("/api/nox/routing/save", { phrases: JSON.parse(JSON.stringify(phrases)) })).phrases); err.value = ""; }
  catch (e) { err.value = e.message; } finally { busy.value = false; }
}
async function add(route, kind) {
  const k = route + "|" + kind, t = (draft[k] || "").trim();
  if (!t) return;
  phrases[route][kind].push(t);
  draft[k] = "";
  await save();
}
async function remove(route, kind, i) { phrases[route][kind].splice(i, 1); await save(); }
async function test() {
  if (!testText.value.trim()) { result.value = null; return; }
  try { result.value = (await api("/api/nox/routing/test", { text: testText.value })).routes; err.value = ""; }
  catch (e) { err.value = e.message; }
}
const why = r => r.phrase_kind === "block" ? "blocked by your phrase “" + r.phrase + "”"
  : r.phrase_kind === "add" ? "sent here by your phrase “" + r.phrase + "”"
  : r.final ? "Nox's built-in words" : "no words match";
onMounted(load);
</script>

<template>
  <h3 id="nox-routing" class="sh">Routing words</h3>
  <div class="meta" style="margin:0 0 8px">
    Words that help Nox decide where a message goes. <b>Add</b> a phrase to send messages like it to a route, <b>Block</b> one to keep them away.
    Your phrases are checked before Nox's own words, and block beats add. Every change still ends in a card you accept. Use <b>*</b> for a few words, like “move * to Friday”.
  </div>
  <div v-if="err" class="err">{{ err }}</div>

  <div v-for="r in routes" :key="r.id" class="topic" style="padding:12px 14px;margin-bottom:10px">
    <b style="font-weight:600">{{ r.label }}</b>
    <div class="meta">{{ r.help }}</div>
    <template v-for="kind in ['add', 'block']" :key="kind">
      <div class="meta" style="margin:10px 0 4px"><b>{{ kind === "add" ? "Add: also send these here" : "Block: never send these here" }}</b></div>
      <div v-if="phrases[r.id] && phrases[r.id][kind].length" style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:6px">
        <span v-for="(p, i) in phrases[r.id][kind]" :key="p" class="pill" style="display:inline-flex;gap:6px;align-items:center">
          {{ p }}<button class="mini" style="padding:0 6px" :aria-label="'Remove ' + p" :disabled="busy" @click="remove(r.id, kind, i)">✕</button>
        </span>
      </div>
      <div v-else class="meta" style="margin-bottom:6px">None yet.</div>
      <form class="flex gap-1.5" @submit.prevent="add(r.id, kind)">
        <input v-model="draft[r.id + '|' + kind]" style="flex:1;min-width:0" :placeholder="kind === 'add' ? 'e.g. park this' : 'e.g. add a task to my wishlist'" maxlength="80" />
        <button class="mini" :disabled="busy">Add</button>
      </form>
    </template>
  </div>

  <div class="topic" style="padding:12px 14px">
    <b style="font-weight:600">Test a sentence</b>
    <div class="meta">Type something you would say to Nox and see which route it takes, and why. Nothing is sent to the model.</div>
    <form class="flex gap-1.5" style="margin-top:6px" @submit.prevent="test">
      <input v-model="testText" style="flex:1;min-width:0" placeholder="e.g. park this for Monday" />
      <button class="mini">Test</button>
    </form>
    <div v-if="result" style="margin-top:8px">
      <div v-for="(r, id) in result" :key="id" class="meta">
        <b>{{ r.label }}:</b> {{ r.final ? "yes" : "no" }} ({{ why(r) }}<template v-if="r.phrase_kind && r.builtin !== r.final">; without your phrase it would be {{ r.builtin ? "yes" : "no" }}</template>)
      </div>
      <div v-if="!Object.values(result).some(r => r.final)" class="meta">Neither route: it goes to the ordinary chat.</div>
    </div>
  </div>
</template>
