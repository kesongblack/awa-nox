<script setup>
import { notify } from "../lib/dialogs";
import { computed, ref } from "vue";
import { api, runJob } from "../api";
import { lineDiff } from "../lib/diff";
import { useApp } from "../stores/app";
import { useUi } from "../stores/ui";

// A document card in the chat: review the assistant's proposal here, then Accept (saves, keeps the old
// version) or Reject. After saving it becomes a link to the document or file.
const props = defineProps({ x: Object, topic: String });
const app = useApp();
const ui = useUi();
const busy = ref(false);
const pv = ref(null), pvBusy = ref(false), pvErr = ref("");     // the picture preview of an Office change
const OFFICE = /\.(docx|xlsx|pptx)$/i;
const isDrawing = computed(() => /\.drawio$/i.test(props.x.name || ""));
async function showPreview() {
  const x = props.x;
  if (pvBusy.value) return;
  pvBusy.value = true; pvErr.value = "";
  try { pv.value = await runJob("/api/file/preview", { topic: props.topic, path: x.path, plan: x.result.plan, sha: x.result.sha, mark: true, allow_formulas: false }); }
  catch (e) { pvErr.value = e.message; }
  pvBusy.value = false;
}
const exp = ref(null), expBusy = ref(false), expErr = ref("");     // a PDF of the saved Office file
async function exportPdf() {
  if (expBusy.value) return;
  expBusy.value = true; expErr.value = "";
  try { exp.value = await runJob("/api/file/export_pdf", { topic: props.topic, path: props.x.path }); }
  catch (e) { expErr.value = e.message; }
  expBusy.value = false;
}
const refineText = ref(""), refining = ref(false);

// Refine the proposal before accepting it: say what to change ("shorter", "add the dates") and the assistant revises the draft. Nothing is saved until Accept.
async function refine() {
  const x = props.x, ins = refineText.value.trim();
  if (!ins || refining.value) return;
  refining.value = true;
  try {
    if (x.path) {   // an existing file: ask again with the original request plus the refinement
      const combined = (x.instruction || "") + ". Also: " + ins;
      x.result = await runJob("/api/file/propose", { topic: props.topic, path: x.path, instruction: combined, model: app.model });
      x.instruction = combined;
    } else {        // a document: the assistant edits the draft you are looking at
      x.result = await runJob("/api/doc/propose", { topic: props.topic, name: x.name, instruction: ins, model: app.model, draft: x.result.after });
      x.instruction = (x.instruction || "") + " (refined: " + ins + ")";
    }
    refineText.value = ""; x.showAll = false;
  } catch (e) { notify(e.message); } finally { refining.value = false; }
}

const review = computed(() => {
  const r = props.x.result;
  if (props.x.state !== "review" || !r) return null;
  const ops = r.before ? lineDiff(r.before, r.after) : null;
  const lines = ops ? ops : r.after.split("\n").map(s => ({ t: "plain", s }));
  const changed = ops ? ops.some(o => o.t !== "same") : true;
  // For a change, hide long stretches of unchanged lines so the edit itself stays easy to see.
  const shown = props.x.showAll || !ops ? lines
    : lines.filter((l, i) => l.t !== "same" || lines.slice(Math.max(0, i - 1), i + 2).some(n => n.t !== "same"));
  return { ops, lines: shown, hidden: shown.length < lines.length, changed, isChange: !!r.before, note: r.note };
});
const prefix = t => t === "add" ? "+ " : t === "del" ? "− " : t === "same" ? "  " : "";

async function accept() {
  const x = props.x;
  busy.value = true;
  try {
    if (x.path) {
      // An existing file on the laptop: choose overwrite or a new copy (unless the request said "replace").
      const settings = app.settings || await app.loadSettings().catch(() => ({ ask_overwrite: true }));
      const explicit = /\b(replace|overwrite)\b/i.test(x.instruction || "");
      const needMode = settings.ask_overwrite && !explicit;
      const office = /\.(docx|xlsx|pptx)$/i.test(x.name);
      const hasFormulas = ((x.result.formula_cells) || []).length > 0;
      let choice = { mode: "overwrite", mark: undefined, allow_formulas: false };
      // Ask when there is something to decide: where to save, whether to show the changes (Office files), formulas.
      if (needMode || office || hasFormulas) choice = await ui.askSave(x, needMode);
      if (!choice) return;
      const r = await api("/api/file/save", { path: x.path, plan: x.result.plan, sha: x.result.sha, mode: choice.mode, mark: choice.mark,
        allow_formulas: choice.allow_formulas, topic: props.topic, conv: x.conv, chat_instruction: x.instruction });
      x.state = "saved"; x.path = r.path; x.name = r.name;
      x.content = r.mode === "overwrite" ? "Changed “" + r.name + "”." : "Saved a changed copy: “" + r.name + "”.";
      x.note = (r.backup ? "Previous version kept at " + r.backup : "The original was not touched.")
        + (r.marked ? ({ word: " Changes are shown as tracked changes in Word.", excel: " Changed cells are highlighted with a was → now note.", ppt: " Changed slides have a was → now comment." }[r.engine] || "") : "");
    } else {
      const d = await api("/api/doc/save", { topic: props.topic, name: x.name, label: "local-only", body: x.result.after, chat_instruction: x.instruction, conv: x.conv });
      x.state = "saved"; x.name = d.name; x.content = "Saved “" + d.name + "” (" + d.label + ").";
    }
  } catch (e) { notify(e.message); } finally { busy.value = false; }
}

// A new or changed document opens on its own page (rendered, with Changes, Plain text and Refine), like the minutes review.
function fullPage() {
  const x = props.x;
  app.docMode = { kind: "review", topic: props.topic, name: x.name, label: "local-only", instruction: x.instruction || "", status: "done", result: x.result, error: "", slot: x, conv: x.conv, fromChat: true, via: x.via };
  app.docOpen = null; app.docBack = "chat"; app.tab = "docs";
}
const open = () => props.x.path ? app.openFile(props.x.path, "chat") : app.openDocFromChat(props.topic, props.x.name);
</script>

<template>
  <div v-if="x.state === 'error'" class="msg err">{{ x.content }}</div>
  <div v-else class="msg assistant doccard">
    <template v-if="x.state === 'saved'">
      <div>{{ x.content || "Saved “" + x.name + "”." }}</div>
      <div v-if="x.note" class="meta" style="word-break:break-all">{{ x.note }}</div>
      <img v-if="isDrawing && x.path" class="dgpic" :src="'/api/diagram/svg?path=' + encodeURIComponent(x.path)" :alt="x.name" loading="lazy" />
      <button v-if="isDrawing && x.path" class="mini" style="margin-top:8px" title="Edit it in draw.io (works on a working copy)" @click="app.openEditor(x.path, 'chat')">✎ Edit in draw.io</button>
      <button v-if="!isDrawing" class="mini" style="margin-top:8px" @click="open">📄 Open {{ x.name }}</button>
      <button v-if="x.path && OFFICE.test(x.name)" class="mini" style="margin-top:8px;margin-left:6px" :disabled="expBusy" title="Make a PDF of this file with Office, saved next to it as a new file" @click="exportPdf">{{ expBusy ? "Making the PDF…" : "📄 Export as PDF" }}</button>
      <button v-if="x.path && OFFICE.test(x.name)" class="mini" style="margin-top:8px;margin-left:6px" title="Open it in the full editor (real layout editing) on a working copy" @click="app.openEditor(x.path, 'chat')">✎ Edit in editor</button>
      <div v-if="exp" class="meta" style="margin-top:6px">✅ Saved <a href="#" style="color:var(--accent)" @click.prevent="app.openFile(exp.path, 'chat')">{{ exp.name }}</a> next to it (the Word file's changes are accepted in the PDF; nothing was overwritten).</div>
      <div v-if="expErr" class="err" style="margin-top:6px">{{ expErr }}</div>
    </template>

    <div v-else-if="x.state === 'rejected'" class="meta">Discarded the proposed “{{ x.name }}”. Nothing was saved.</div>

    <template v-else-if="review">
      <div style="font-weight:600">{{ x.path ? "📁 " : "📄 " }}{{ x.name }}<span class="meta">  {{ review.isChange ? "proposed change" : "new document" }}</span></div>
      <div class="diff" style="margin-top:8px">
        <div v-if="!review.changed" class="meta" style="padding:4px 12px">The assistant proposed no changes.</div>
        <div v-for="(l, i) in review.lines" :key="i" class="dl" :class="l.t">{{ prefix(l.t) + l.s }}</div>
      </div>
      <div v-if="review.note" class="meta" style="margin-top:6px">{{ review.note }}</div>
      <div v-if="pvErr" class="err" style="margin-top:6px">{{ pvErr }}</div>
      <div v-if="pv" class="pvbox">
        <div class="meta">Preview of the result (changes are marked). Your file has not been changed. Showing {{ pv.shown }} of {{ pv.total }} page{{ pv.total === 1 ? "" : "s" }}.</div>
        <img v-for="n in pv.shown" :key="pv.id + n" :src="'/api/preview/img?id=' + pv.id + '&n=' + n" :alt="'Page ' + n" loading="lazy" />
      </div>
      <button v-if="x.path && x.result.plan && x.result.plan.engine && OFFICE.test(x.name)" class="mini" style="margin-top:6px;margin-right:6px" :disabled="pvBusy" title="See how the document will look: Office applies the change to a temporary copy and the pages are shown here" @click="showPreview">{{ pvBusy ? "Preparing the preview…" : pv ? "👁 Refresh preview" : "👁 Preview result" }}</button>
      <button v-if="!x.path" class="mini" style="margin-top:6px;margin-right:6px" title="Read it as a formatted document, refine it, then accept" @click="fullPage">⤢ Open full page</button>
      <button v-if="review.hidden" class="mini" style="margin-top:6px" @click="x.showAll = true">Show the whole document</button>
      <div v-if="x.via !== 'cloud'" class="flex gap-2" style="margin-top:8px">
        <input v-model="refineText" :disabled="refining" placeholder="Refine it first, e.g. make it shorter…" style="flex:1;min-width:0" @keydown.enter.prevent="refine" />
        <button class="mini" :disabled="refining || !refineText.trim()" @click="refine">{{ refining ? "Refining…" : "Refine" }}</button>
      </div>
      <div class="flex gap-2 mt-2.5">
        <button class="ghost" :disabled="refining" @click="x.state = 'rejected'">Reject</button>
        <span class="flex-1"></span>
        <button class="pri" :disabled="busy || refining" @click="accept">Accept and save</button>
      </div>
    </template>
  </div>
</template>
