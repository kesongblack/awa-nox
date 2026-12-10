<script setup>
import { onBeforeUnmount, onMounted, ref } from "vue";
import { registerBack } from "../lib/backnav";

// A "⋯" button that opens a short list of actions (used on phones, where a row of small buttons is too crowded).
const props = defineProps({ items: { type: Array, required: true } });   // [{ label, run, danger, disabled, title }]
const open = ref(false), root = ref(null);
const away = e => { if (open.value && root.value && !root.value.contains(e.target)) open.value = false; };
const unBack = registerBack(6, () => { if (open.value) { open.value = false; return true; } return false; });
onMounted(() => document.addEventListener("pointerdown", away));
onBeforeUnmount(() => { unBack(); document.removeEventListener("pointerdown", away); });
function pick(it) { if (it.disabled) return; open.value = false; it.run(); }
</script>

<template>
  <span ref="root" class="rowmenu">
    <button class="mini" aria-haspopup="menu" :aria-expanded="open" title="More" @click="open = !open">⋯</button>
    <div v-if="open" class="rmlist" role="menu">
      <button v-for="it in props.items" :key="it.label" role="menuitem" :class="{ del: it.danger }" :disabled="it.disabled" :title="it.title || ''" @click="pick(it)">{{ it.label }}</button>
    </div>
  </span>
</template>

<style scoped>
.rowmenu { position: relative; display: inline-block; }
.rmlist { position: absolute; right: 0; top: 100%; margin-top: 4px; z-index: 40; min-width: 150px; background: var(--card); border: 1px solid var(--line); border-radius: 12px;
  box-shadow: 0 8px 24px rgba(0, 0, 0, .4); padding: 4px; display: flex; flex-direction: column; }
.rmlist button { text-align: left; background: none; border: 0; color: var(--ink); font: inherit; font-size: 0.9375rem; padding: 10px 12px; border-radius: 8px; }
.rmlist button:active { background: var(--bg); }
.rmlist button.del { color: var(--hi); }
.rmlist button:disabled { opacity: .4; }
</style>
