<script setup>
import { computed, onBeforeUnmount, reactive, ref } from "vue";
import { api } from "../api";
import { useApp } from "../stores/app";
import { liveCardId, noteCard, setLiveCard } from "../lib/taskintent";

// A batch of changes Nox proposes (move/rename/trash files in the Files folder, change/complete/reorder/add/archive tasks, topics).
// NOTHING has happened yet: each row shows what it is now and what it would become. Accept runs only the ticked rows; Decline changes nothing.
// The laptop kept the list itself, so Accept sends only the batch id and which rows are ticked.
// When the Tracker refused an archive because other tasks wait on it, a button offers a NEW list that includes those tasks (again: review first).
const props = defineProps({ plan: { type: Object, required: true }, skipped: { type: Array, default: () => [] }, offers: { type: Array, default: () => [] }, chatAnswer: { type: Boolean, default: false } });
const emit = defineEmits(["done"]);
const app = useApp();
const rows = reactive((props.plan.actions || []).map(a => ({ ...a, on: true })));
const busy = ref(false), err = ref(""), results = ref(null), declined = ref(false);
const follow = ref(null), usedOffer = ref("");        // the cascade list built from an offer
const chosen = computed(() => rows.filter(r => r.on));
if (rows.length) noteCard("proposed");
// typed chat: a plain "go" / "yes" / "no" answers the newest waiting card, exactly like the buttons (the words are kept in the chat history)
function onAnswer(e) {
  if (!props.chatAnswer || results.value || declined.value || busy.value || liveCardId() !== props.plan.id) return;
  if (e.detail.ans === "yes" && !chosen.value.length) return;
  if (e.detail.ans === "yes") accept(e.detail.said); else decline(e.detail.said);
}
if (props.chatAnswer && rows.length) { setLiveCard(props.plan.id); window.addEventListener("awa-card-answer", onAnswer); }
onBeforeUnmount(() => window.removeEventListener("awa-card-answer", onAnswer));
const settle = () => { if (liveCardId() === props.plan.id) setLiveCard(""); };
const outcome = id => (results.value || []).find(x => x.id === id);
const doneCount = computed(() => (results.value || []).filter(x => x.ok).length);
const failCount = computed(() => (results.value || []).filter(x => x.ok === false).length);

async function accept(said = "") {
  busy.value = true; err.value = ""; said = typeof said === "string" ? said : "";
  try {
    const j = await api("/api/nox/actions/apply", { plan: props.plan.id, accept: chosen.value.map(r => r.id), said });
    results.value = j.results; settle(); noteCard(doneCount.value ? "done" : "declined");
    try { app.setTopics((await api("/api/topics")).topics); } catch (e) { /* the tracker refreshes on its own later */ }
    window.dispatchEvent(new Event("awa-files-changed"));
    emit("done", { done: doneCount.value, failed: failCount.value });
  } catch (e) { err.value = e.message; }
  busy.value = false;
}
async function decline(said = "") {
  busy.value = true; said = typeof said === "string" ? said : "";
  try { await api("/api/nox/actions/decline", { plan: props.plan.id, said }); } catch (e) { /* nothing was changed either way */ }
  declined.value = true; busy.value = false; settle(); noteCard("declined"); emit("done", { done: 0, failed: 0, declined: true });
}
async function takeOffer(o) {
  busy.value = true; err.value = "";
  try {
    const j = await api("/api/nox/actions/cascade", { offer: o.id });
    usedOffer.value = o.id;
    follow.value = j;
    if (!j.plan) err.value = j.said || "I couldn't build that list.";
  } catch (e) { err.value = e.message; }
  busy.value = false;
}
defineExpose({ accept, decline, chosen });
</script>

<template>
  <div class="batch">
    <div v-if="rows.length" class="meta" style="margin-bottom:6px">
      <template v-if="declined">Declined. Nothing was changed.</template>
      <template v-else-if="results">Finished: {{ doneCount }} done<span v-if="failCount">, {{ failCount }} not done</span>.</template>
      <template v-else>Here is what I would do. <b>Nothing has been changed yet.</b> Untick anything you don't want, then tap Accept<span v-if="chatAnswer"> (or type “go”; “no” declines)</span>.</template>
    </div>
    <div v-else class="meta" style="margin-bottom:6px">I couldn't do that as asked. Nothing has been changed.</div>
    <div class="blist"><div v-for="r in rows" :key="r.id" class="brow" :class="{ off: !r.on && !results }">
      <label class="bchk"><input v-model="r.on" type="checkbox" :disabled="!!results || declined" /><b>{{ r.label }}</b></label>
      <div class="bba"><div class="bbefore">{{ r.before }}</div><div class="barrow">↓</div><div class="bafter">{{ r.after }}</div></div>
      <div v-if="outcome(r.id)" class="bres" :class="{ bad: outcome(r.id).ok === false }">{{ outcome(r.id).ok ? "✅" : outcome(r.id).ok === false ? "⚠" : "➖" }} {{ outcome(r.id).text }}</div>
    </div></div>
    <div v-for="(n, i) in (plan.notes || [])" :key="'n' + i" class="meta" style="margin-top:4px">🕗 {{ n }}</div>
    <div v-for="(s, i) in skipped" :key="'s' + i" class="meta" style="margin-top:4px">ℹ {{ s }}</div>
    <div v-for="o in offers" :key="o.id" style="margin-top:6px">
      <button v-if="usedOffer !== o.id" class="mini" :disabled="busy" @click="takeOffer(o)">{{ o.button }}</button>
      <div v-else class="meta">↳ the list below includes them</div>
    </div>
    <div v-if="err" class="err" style="margin-top:6px">{{ err }}</div>
    <div v-if="rows.length && !results && !declined" class="flex gap-2" style="margin-top:8px">
      <button class="pri" :disabled="busy || !chosen.length" @click="accept">Accept {{ chosen.length }} change{{ chosen.length === 1 ? "" : "s" }}</button>
      <button class="ghost" :disabled="busy" @click="decline">Decline</button>
    </div>
    <div v-if="results" class="meta" style="margin-top:6px">Everything is in the log (Settings → Nox actions log). Deleted files are in the Files folder's hidden trash.</div>
    <ActionBatch v-if="follow && follow.plan" :plan="follow.plan" :skipped="follow.skipped || []" :offers="follow.offers || []" style="margin:10px 0 0" />
  </div>
</template>

<style scoped>
.batch { background: var(--bg); border: 1px solid var(--line); border-radius: 12px; padding: 10px; margin: 4px 0 4px 32px; }
.blist { max-height: 55vh; overflow-y: auto; }
.brow { padding: 6px 0; border-top: 1px solid var(--line); }
.brow:first-of-type { border-top: 0; }
.brow.off { opacity: .45; }
.bchk { display: flex; gap: 8px; align-items: center; }
.bchk input { width: 20px; height: 20px; flex: none; margin: 0; }
.bba { margin: 4px 0 0 28px; font-size: 0.8125rem; line-height: 1.35; overflow-wrap: anywhere; }
.bbefore { color: var(--muted, #888); text-decoration: line-through; text-decoration-color: rgba(128,128,128,.5); }
.barrow { color: var(--muted, #888); font-size: 0.6875rem; line-height: 1; margin: 1px 0; }
.bafter { font-weight: 600; }
.bres { margin: 4px 0 0 28px; font-size: 0.8125rem; }
.bres.bad { color: var(--bad, #c0392b); }
</style>
