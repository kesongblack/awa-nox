<script setup>
import { computed, onMounted, ref } from "vue";
import { useApp } from "../stores/app";
import { useUi } from "../stores/ui";

// How to save a change to a file. Answers { mode, mark, allow_formulas } or null if cancelled.
//   needMode: ask overwrite vs copy (skipped when the request said "replace", or the setting is off)
const MARK_TEXT = {
  docx: ["Show my changes as tracked changes in Word", "Clean: just change the text"],
  xlsx: ["Highlight changed cells and add a note (was → now)", "Clean: just change the cells"],
  pptx: ["Add a comment on each changed slide (was → now)", "Clean: just change the text"],
};
const app = useApp();
const ui = useUi();
const dlg = ref(null);
const { x, needMode } = ui.save;
const ext = (x.name.match(/\.(\w+)$/) || [, ""])[1].toLowerCase();
const marks = MARK_TEXT[ext];
const fcells = (x.result && x.result.formula_cells) || [];

const mode = ref(needMode ? null : "overwrite");
const mark = ref(!!(app.settings && app.settings.track_changes));
const allow = ref(false);
const canSave = computed(() => !!mode.value);

onMounted(() => dlg.value.showModal());
let answered = false;
function finish(v) { if (answered) return; answered = true; dlg.value && dlg.value.close(); ui.answerSave(v); }
const save = () => finish({ mode: mode.value, mark: mark.value, allow_formulas: allow.value });
const sel = (cur, val) => cur === val ? { borderColor: "var(--accent)", background: "var(--bg)" } : {};
</script>

<template>
  <dialog ref="dlg" class="hist" @cancel.prevent="finish(null)" @close="finish(null)">
    <b>Save the change to “{{ x.name }}”</b>
    <div class="meta" style="margin:6px 0 12px">The previous version is always kept in a hidden .awa-versions folder next to the file.</div>

    <div v-if="needMode" style="margin-bottom:12px">
      <div class="lbl" style="margin-top:0">Where to save</div>
      <button class="ghost w-full mb-1.5 text-left" :style="sel(mode, 'overwrite')" @click="mode = 'overwrite'">Overwrite the original</button>
      <button class="ghost w-full mb-1.5 text-left" :style="sel(mode, 'copy')" @click="mode = 'copy'">Save as a new copy beside it</button>
    </div>

    <div v-if="marks" style="margin-bottom:12px">
      <div class="lbl" style="margin-top:0">Revision marks</div>
      <button class="ghost w-full mb-1.5 text-left" :style="sel(mark, true)" @click="mark = true">{{ marks[0] }}</button>
      <button class="ghost w-full mb-1.5 text-left" :style="sel(mark, false)" @click="mark = false">{{ marks[1] }}</button>
    </div>

    <label v-if="fcells.length" class="flex gap-2.5 items-start mb-3">
      <input v-model="allow" type="checkbox" style="width:22px;height:22px;flex:none" />
      <div class="meta">Also overwrite {{ fcells.length }} cell(s) that already contain a formula: {{ fcells.slice(0, 6).join(", ") }}{{ fcells.length > 6 ? "…" : "" }}</div>
    </label>

    <button class="pri w-full mb-1.5" :disabled="!canSave" @click="save">Save</button>
    <button class="ghost w-full" @click="finish(null)">Cancel</button>
  </dialog>
</template>
