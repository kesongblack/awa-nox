<script setup>
import { notify } from "../lib/dialogs";
import { computed, onMounted, ref } from "vue";
import { api, runJob } from "../api";
import { lineDiff } from "../lib/diff";
import { renderMd } from "../lib/md";
import { useApp } from "../stores/app";

// Review page for a proposed document: see the changes, read the finished document, refine it ("make it shorter") as many times as you like,
// then accept or reject. Nothing is saved until you accept. It opens from the document screen, or from a chat card ("Open full page").
const app = useApp();
const r = app.docMode;   // reactive: the job below updates it while you look at another screen
const tab = ref("final");        // changes | final | text
const refineText = ref(""), refining = ref(false), refineErr = ref("");

async function run() {
  r.status = "running"; r.error = "";
  try { r.result = await runJob("/api/doc/propose", { topic: r.topic, name: r.name, instruction: r.instruction, model: app.model }); r.status = "done"; }
  catch (e) { r.error = e.message; r.status = "error"; }
}
onMounted(() => { if (r.status === "new") run(); });

const ops = computed(() => r.result && r.result.before ? lineDiff(r.result.before, r.result.after) : null);
const html = computed(() => r.result ? renderMd(r.result.after) : "");
const prefix = t => t === "add" ? "+ " : t === "del" ? "− " : "  ";
const leave = () => {
  if (r.fromChat) { app.docMode = null; app.docOpen = null; app.tab = "chat"; }
  else app.docMode = null;
};
const cancel = () => leave();
const reject = () => { if (r.slot) r.slot.state = "rejected"; leave(); };
const retry = run;

async function refine() {
  const ins = refineText.value.trim();
  if (!ins || refining.value) return;
  refining.value = true; refineErr.value = "";
  try {
    r.result = await runJob("/api/doc/propose", { topic: r.topic, name: r.name, instruction: ins, model: app.model, draft: r.result.after });
    r.instruction = (r.instruction || "") + " (refined: " + ins + ")";
    if (r.slot) { r.slot.result = r.result; r.slot.instruction = r.instruction; }
    refineText.value = "";
  } catch (e) { refineErr.value = e.message; }
  refining.value = false;
}

async function accept(e) {
  e.target.disabled = true;
  try {
    const d = await api("/api/doc/save", { topic: r.topic, name: r.name, label: r.label || "local-only", body: r.result.after,
      ...(r.fromChat ? { chat_instruction: r.instruction, conv: r.conv } : {}) });
    if (r.slot) { r.slot.state = "saved"; r.slot.name = d.name; r.slot.content = "Saved “" + d.name + "” (" + d.label + ")."; }
    if (r.fromChat) { app.docMode = null; app.docOpen = null; app.tab = "chat"; }
    else { app.docOpen = { topic: r.topic, name: r.name }; app.docMode = null; }
  } catch (er) { notify(er.message); e.target.disabled = false; }
}
</script>

<template>
  <button class="ghost" style="margin-bottom:10px" @click="cancel">← {{ r.fromChat ? "Back to chat" : "Back to document" }}</button>
  <div style="font-weight:600;margin-bottom:6px">{{ r.name }}</div>
  <div class="meta" style="margin-bottom:10px">Instruction: {{ r.instruction }}</div>

  <div v-if="r.status === 'error'">
    <div class="err">{{ r.error }}</div>
    <button class="ghost" @click="retry">Try again</button>
  </div>
  <div v-else-if="r.status !== 'done'" class="empty">…the assistant is preparing the document. You can leave this screen; nothing is saved until you accept.</div>
  <template v-else>
    <div class="rtabs">
      <button :class="{ on: tab === 'final' }" @click="tab = 'final'">Document</button>
      <button v-if="ops" :class="{ on: tab === 'changes' }" @click="tab = 'changes'">Changes</button>
      <button :class="{ on: tab === 'text' }" @click="tab = 'text'">Plain text</button>
    </div>
    <div v-if="tab === 'final'" class="mdview" v-html="html"></div>
    <template v-else-if="tab === 'changes'">
      <div class="meta">Green lines are added, red lines are removed.</div>
      <div class="diff">
        <div v-if="ops.every(o => o.t === 'same')" class="meta" style="padding:4px 12px">The assistant proposed no changes.</div>
        <div v-for="(o, i) in ops" :key="i" class="dl" :class="o.t">{{ prefix(o.t) + o.s }}</div>
      </div>
    </template>
    <div v-else class="diff"><div class="dl add" style="white-space:pre-wrap">{{ r.result.after }}</div></div>

    <div v-if="r.via !== 'cloud'" style="margin-top:14px">
      <div class="meta" style="margin-bottom:4px">Refine it: say what to change and the assistant revises the draft. Nothing is saved until you accept.</div>
      <div class="flex gap-2">
        <textarea v-model="refineText" :disabled="refining" rows="2" placeholder="e.g. Make it shorter, add a closing paragraph, use a friendlier tone…" style="flex:1;min-width:0" @keydown.ctrl.enter.prevent="refine"></textarea>
        <button class="pri" :disabled="refining || !refineText.trim()" @click="refine">{{ refining ? "Refining…" : "Refine" }}</button>
      </div>
      <div v-if="refineErr" class="err" style="margin-top:6px">{{ refineErr }}</div>
    </div>

    <div class="flex gap-2 mt-3.5">
      <button class="ghost" :disabled="refining" @click="reject">Reject</button>
      <span class="flex-1"></span>
      <button class="pri" :disabled="refining" @click="accept">Accept and save</button>
    </div>
  </template>
</template>
