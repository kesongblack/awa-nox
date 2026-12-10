<script setup>
import { computed, nextTick, ref, watch } from "vue";
import { answer, dlgState, toastState } from "../lib/dialogs";
import { registerBack } from "../lib/backnav";
import { onBeforeUnmount } from "vue";

// Shows the first waiting message, question or text prompt. (Native <dialog> so it always sits above any other open dialog.)
const dlg = ref(null), inp = ref(null), text = ref("");
const cur = computed(() => dlgState.items[0] || null);
watch(cur, async c => {
  await nextTick();
  if (c && dlg.value && !dlg.value.open) { text.value = c.value || ""; dlg.value.showModal(); await nextTick(); if (inp.value) { inp.value.focus(); inp.value.select(); } }
  if (!c && dlg.value && dlg.value.open) dlg.value.close();
  if (c && dlg.value && dlg.value.open) text.value = c.value || "";
}, { immediate: true });
const done = v => { if (cur.value) answer(cur.value, v); };
const onCancel = e => { e.preventDefault(); done(cur.value && cur.value.kind === "prompt" ? null : false); };
const unBack = registerBack(0, () => { if (!cur.value) return false; done(cur.value.kind === "prompt" ? null : false); return true; });
onBeforeUnmount(unBack);
const lines = computed(() => (cur.value ? cur.value.message.split("\n") : []));
</script>

<template>
  <dialog ref="dlg" class="hist dlghost" @cancel="onCancel">
    <template v-if="cur">
      <b v-if="cur.title">{{ cur.title }}</b>
      <div class="dmsg"><div v-for="(l, i) in lines" :key="i">{{ l || " " }}</div></div>
      <input v-if="cur.kind === 'prompt'" ref="inp" v-model="text" class="w-full" style="margin-top:10px" @keydown.enter.prevent="done(text)" />
      <div class="dbtns">
        <button v-if="cur.kind !== 'alert'" class="ghost" @click="done(cur.kind === 'prompt' ? null : false)">Cancel</button>
        <button class="pri" :class="{ danger: cur.danger }" @click="done(cur.kind === 'alert' ? true : cur.kind === 'prompt' ? text : true)">{{ cur.kind === "alert" ? "OK" : cur.ok }}</button>
      </div>
    </template>
  </dialog>
  <div v-if="toastState.text" class="toastpill" role="status">{{ toastState.text }}</div>
</template>

<style scoped>
.toastpill { position: fixed; left: 50%; bottom: calc(90px + env(safe-area-inset-bottom)); transform: translateX(-50%); z-index: 90; background: #222d; color: #fff;
  padding: 10px 18px; border-radius: 99px; font-size: 0.875rem; pointer-events: none; box-shadow: 0 4px 14px #0006; }
.dlghost { max-width: min(460px, 92vw); }
.dmsg { margin: 6px 0; line-height: 1.45; word-break: break-word; }
.dbtns { display: flex; justify-content: flex-end; gap: 10px; margin-top: 14px; }
.danger { background: #c0392b; border-color: #c0392b; color: #fff; }
</style>
